"""Sandboxed parametric expression parser and evaluator for EMEngine.

All expressions evaluate strictly in SI units using IEEE-754 ``float``
arithmetic. No ``eval``, ``exec``, ``compile``, or dynamic attribute/import
machinery is used.

Grammar and allowed constructs:
- Binary operators: ``+``, ``-``, ``*``, ``/``, ``**``
- Unary operators: ``+``, ``-``
- Grouping: parentheses ``( ... )``
- Decimal numeric literals (digits, optional fractional part, optional
  exponent; no hex/octal/binary prefixes, underscores, or complex suffixes)
  optionally followed (with optional spaces or tabs) by a single unit suffix
  from ``UNIT_FACTORS``: ``mm``, ``um``, ``cm``, ``in``, ``mil``, ``kHz``,
  ``MHz``, ``GHz``, ``deg``. A suffixed literal binds tighter than every
  operator.
- Constants from ``CONSTANTS``: ``pi``, ``c0``, ``mu0``, ``eps0``.
- Functions from ``FUNCTIONS``: ``sin``, ``cos``, ``tan``, ``asin``, ``acos``,
  ``sqrt``, ``exp``, ``log10`` (1 argument), and ``atan2`` (2 arguments), all
  in radians.
- Parameter references matching ``^[A-Za-z_][A-Za-z0-9_]*$``, not in
  ``RESERVED_NAMES``, not a Python keyword, and not starting with ``__``.

Resource limits:
- ``MAX_EXPRESSION_LENGTH = 1024`` characters
- ``MAX_AST_DEPTH = 64`` nesting depth
- ``MAX_AST_NODES = 2000`` AST nodes
- ``MAX_FLAT_CHAIN_TERMS = 256`` terms in one flat top-level chain of
  ``+ - * /`` (a chain is charged one nesting level per 4 operators, because
  the parser nests it to the left); the limit is lower inside brackets.

Spaces and tabs at either end of an expression are ignored.

Error codes are frozen in the EMEngine error taxonomy:
- ``PARAM_SYNTAX = -32002``
- ``PARAM_CYCLE = -32003``
"""

from __future__ import annotations

import ast
import heapq
import keyword
import math
import re
import warnings
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final

from emengine.schema import serialize
from emengine.schema.errors import EMEngineError, ErrorCode
from emengine.schema.models import UNIT_SUFFIXES, ParameterEntry, ParameterTable

# Aliases of the frozen codes in emengine.schema.errors (single source of truth).
PARAM_SYNTAX: Final[ErrorCode] = ErrorCode.PARAM_SYNTAX
PARAM_CYCLE: Final[ErrorCode] = ErrorCode.PARAM_CYCLE

MAX_EXPRESSION_LENGTH: Final[int] = 1024
MAX_AST_DEPTH: Final[int] = 64
MAX_AST_NODES: Final[int] = 2000

UNIT_FACTORS: Final[Mapping[str, float]] = MappingProxyType(
    {
        "mm": 1e-3,
        "um": 1e-6,
        "cm": 1e-2,
        "in": 0.0254,
        "mil": 2.54e-5,
        "kHz": 1e3,
        "MHz": 1e6,
        "GHz": 1e9,
        "deg": math.pi / 180.0,
    }
)

if set(UNIT_SUFFIXES) != set(UNIT_FACTORS):
    raise RuntimeError("models.UNIT_SUFFIXES does not match expression.UNIT_FACTORS")

# Suffixes whose factor is a power of ten. Their literals are scaled by moving
# the decimal exponent, so ``1.001GHz`` is the double nearest to 1.001e9; a
# binary multiplication ``float("1.001") * 1e9`` is one unit in the last place
# off for a share of ordinary inputs (CD-059). ``in``, ``mil`` and ``deg`` are
# not powers of ten and use one IEEE-754 multiplication by the factor.
_DECIMAL_EXPONENT_SHIFT: Final[Mapping[str, int]] = MappingProxyType(
    {"mm": -3, "um": -6, "cm": -2, "kHz": 3, "MHz": 6, "GHz": 9}
)

CONSTANTS: Final[Mapping[str, float]] = MappingProxyType(
    {
        "pi": math.pi,
        "c0": 299792458.0,
        "mu0": 1.25663706212e-6,
        "eps0": 8.8541878128e-12,
    }
)

FUNCTIONS: Final[Mapping[str, tuple[Callable[..., float], int]]] = MappingProxyType(
    {
        "sin": (math.sin, 1),
        "cos": (math.cos, 1),
        "tan": (math.tan, 1),
        "asin": (math.asin, 1),
        "acos": (math.acos, 1),
        "sqrt": (math.sqrt, 1),
        "exp": (math.exp, 1),
        "log10": (math.log10, 1),
        "atan2": (math.atan2, 2),
    }
)

RESERVED_NAMES: Final[frozenset[str]] = frozenset(
    UNIT_FACTORS.keys() | CONSTANTS.keys() | FUNCTIONS.keys()
)

_IDENTIFIER_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\Z")
_FORBIDDEN_CHARS: Final[frozenset[str]] = frozenset("\x00\n\r\v\f;#\\'\"")
_LEFT_ASSOC_BINOPS: Final[tuple[type[ast.operator], ...]] = (
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
)
_CHAIN_DEPTH_DIVISOR: Final[int] = 4
# Largest flat top-level chain of + - * / terms: the leftmost term sits at
# depth 1 with chain length (terms - 1), and 1 + (terms - 1) // 4 must stay
# at or below MAX_AST_DEPTH, so terms <= 64 * 4 = 256.
MAX_FLAT_CHAIN_TERMS: Final[int] = MAX_AST_DEPTH * _CHAIN_DEPTH_DIVISOR


class ExpressionError(EMEngineError, ValueError):
    """Base exception for parametric expression syntax, evaluation, and cycle errors.

    Subclasses ``EMEngineError`` (frozen ``ErrorCode``) and ``ValueError``.
    """

    code: ErrorCode
    code_name: str
    message: str
    parameter: str | None

    def __init__(
        self,
        code: ErrorCode,
        code_name: str,
        message: str,
        parameter: str | None = None,
    ) -> None:
        super().__init__(ErrorCode(code), message)
        self.code_name = code_name
        self.parameter = parameter


class ParamSyntaxError(ExpressionError):
    """Raised for invalid expression syntax, disallowed constructs, or math failures."""

    def __init__(self, message: str, *, parameter: str | None = None) -> None:
        super().__init__(
            code=PARAM_SYNTAX,
            code_name="PARAM_SYNTAX",
            message=message,
            parameter=parameter,
        )


class ParamCycleError(ExpressionError):
    """Raised when parameter table references form a dependency cycle."""

    cycle: tuple[str, ...]

    def __init__(
        self,
        cycle: tuple[str, ...],
        *,
        parameter: str | None = None,
    ) -> None:
        self.cycle = cycle
        cycle_text = " -> ".join(cycle)
        owner = parameter if parameter is not None else (cycle[0] if cycle else None)
        super().__init__(
            code=PARAM_CYCLE,
            code_name="PARAM_CYCLE",
            message=f"Cyclic parameter dependency: {cycle_text}",
            parameter=owner,
        )


@dataclass(frozen=True, slots=True)
class _Instruction:
    """Single post-order instruction produced by AST validation."""

    opcode: str
    operand: Any


def _is_ident_start(ch: str) -> bool:
    return ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ch == "_"


def _is_ident_cont(ch: str) -> bool:
    return _is_ident_start(ch) or ("0" <= ch <= "9")


def _is_ascii_digit(ch: str) -> bool:
    return "0" <= ch <= "9"


def _validate_param_name(name: object, *, parameter: str | None = None) -> str:
    """Validate that ``name`` is a legal, non-reserved parameter identifier."""
    if not isinstance(name, str):
        raise ParamSyntaxError(
            f"Parameter name must be str, got {type(name).__name__}",
            parameter=parameter,
        )
    owner = parameter if parameter is not None else name
    if _IDENTIFIER_RE.fullmatch(name) is None:
        raise ParamSyntaxError(
            f"Invalid parameter name {name!r}",
            parameter=owner,
        )
    if name.startswith("__"):
        raise ParamSyntaxError(
            f"Parameter name {name!r} must not start with '__'",
            parameter=owner,
        )
    if name in RESERVED_NAMES:
        raise ParamSyntaxError(
            f"Parameter name {name!r} is reserved",
            parameter=owner,
        )
    if keyword.iskeyword(name):
        raise ParamSyntaxError(
            f"Parameter name {name!r} cannot be a Python keyword",
            parameter=owner,
        )
    return name


def _validate_names_mapping(names: Mapping[str, float] | None) -> dict[str, float]:
    """Validate and convert an external ``names`` mapping to finite floats."""
    if names is None:
        return {}
    if not isinstance(names, Mapping):
        raise ParamSyntaxError(
            f"names must be a mapping, got {type(names).__name__}"
        )
    validated: dict[str, float] = {}
    for key, raw_val in names.items():
        clean_key = _validate_param_name(key)
        if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)):
            raise ParamSyntaxError(
                f"Value for parameter {clean_key!r} must be int or float, "
                f"got {type(raw_val).__name__}"
            )
        try:
            float_val = float(raw_val)
        except OverflowError as exc:
            raise ParamSyntaxError(
                f"Value for parameter {clean_key!r} overflows float"
            ) from exc
        if not math.isfinite(float_val):
            raise ParamSyntaxError(
                f"Value for parameter {clean_key!r} must be finite"
            )
        validated[clean_key] = 0.0 if float_val == 0.0 else float_val
    return validated


def _precheck_raw_expression(expression: object) -> str:
    """Validate expression type, length, characters, and bracket nesting."""
    if not isinstance(expression, str):
        raise ParamSyntaxError(
            f"Expression must be str, got {type(expression).__name__}"
        )
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ParamSyntaxError(
            f"Expression exceeds maximum length of {MAX_EXPRESSION_LENGTH} characters"
        )
    if expression.strip(" \t") == "":
        raise ParamSyntaxError("Expression must not be empty")

    depth = 0
    for ch in expression:
        if ch in _FORBIDDEN_CHARS or (ord(ch) < 32 and ch != "\t") or ord(ch) >= 127:
            # Non-ASCII is rejected too: the Python parser NFKC-normalizes
            # identifiers, so full-width "sin" would otherwise alias "sin".
            raise ParamSyntaxError("Expression contains disallowed characters")
        if ch in "([{":
            depth += 1
            if depth > MAX_AST_DEPTH:
                raise ParamSyntaxError(
                    f"Expression nesting depth exceeds maximum of {MAX_AST_DEPTH}"
                )
        elif ch in ")]}":
            depth -= 1
            if depth < 0:
                raise ParamSyntaxError("Unbalanced closing bracket or parenthesis")
    if depth != 0:
        raise ParamSyntaxError("Unclosed bracket or parenthesis")
    # Spaces and tabs at either end carry no meaning. They are removed here
    # because the Python parser reads leading whitespace as indentation and
    # would reject " 1" while accepting "1 " (CD-026).
    return expression.strip(" \t")


def _scale_literal(num_text: str, suffix: str) -> float:
    """Return the SI value of the decimal literal ``num_text`` with ``suffix`` (CD-059)."""
    shift = _DECIMAL_EXPONENT_SHIFT.get(suffix)
    if shift is None:
        return float(num_text) * UNIT_FACTORS[suffix]
    mantissa, _, exponent = num_text.replace("E", "e").partition("e")
    return float(f"{mantissa}e{int(exponent or '0') + shift}")


def _rewrite_unit_suffixes(text: str) -> str:
    """Validate numeric literals and expand ``NUMBER [ \\t]* SUFFIX`` atoms."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if _is_ident_start(ch):
            j = i + 1
            while j < n and _is_ident_cont(text[j]):
                j += 1
            out.append(text[i:j])
            i = j
            continue

        if _is_ascii_digit(ch) or (
            ch == "." and i + 1 < n and _is_ascii_digit(text[i + 1])
        ):
            start = i
            if text[i] == ".":
                i += 1
                while i < n and _is_ascii_digit(text[i]):
                    i += 1
            else:
                while i < n and _is_ascii_digit(text[i]):
                    i += 1
                if i < n and text[i] == ".":
                    i += 1
                    while i < n and _is_ascii_digit(text[i]):
                        i += 1

            if i < n and text[i] in "eE":
                exp_pos = i + 1
                if exp_pos < n and text[exp_pos] in "+-":
                    exp_pos += 1
                if exp_pos < n and _is_ascii_digit(text[exp_pos]):
                    i = exp_pos
                    while i < n and _is_ascii_digit(text[i]):
                        i += 1
                else:
                    raise ParamSyntaxError(
                        f"Malformed numeric exponent near {text[start:exp_pos]!r}"
                    )

            num_text = text[start:i]
            if i < n and text[i] == ".":
                raise ParamSyntaxError(
                    f"Invalid numeric literal near {text[start:i + 1]!r}"
                )
            if (
                len(num_text) > 1
                and num_text[0] == "0"
                and _is_ascii_digit(num_text[1])
            ):
                # One rule for every literal, with or without a fraction,
                # exponent or unit suffix (CD-059).
                raise ParamSyntaxError(
                    f"Numeric literal {num_text!r} must not have a leading zero"
                )

            ws_end = i
            while ws_end < n and text[ws_end] in " \t":
                ws_end += 1

            if ws_end < n and _is_ident_start(text[ws_end]):
                ident_end = ws_end + 1
                while ident_end < n and _is_ident_cont(text[ident_end]):
                    ident_end += 1
                ident = text[ws_end:ident_end]
                if ident in UNIT_FACTORS:
                    # Emit ONE plain float literal (never a parenthesized
                    # group, which would turn "sin 2mm" into a call).
                    try:
                        scaled = _scale_literal(num_text, ident)
                    except (ValueError, OverflowError) as exc:
                        raise ParamSyntaxError(
                            f"Invalid numeric literal {num_text!r}"
                        ) from exc
                    if not math.isfinite(scaled):
                        raise ParamSyntaxError(
                            f"Numeric literal {num_text!r} {ident} is not finite"
                        )
                    out.append(repr(scaled))
                    i = ident_end
                    continue
                raise ParamSyntaxError(
                    f"Invalid unit suffix or unexpected identifier {ident!r} "
                    f"after numeric literal {num_text!r}"
                )

            out.append(num_text)
            if ws_end > i:
                out.append(text[i:ws_end])
                i = ws_end
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def _validate_ast_name(node: ast.Name) -> str:
    """Validate an ``ast.Name`` appearing in value position."""
    if not isinstance(node.ctx, ast.Load):
        raise ParamSyntaxError("Invalid identifier context")
    name = node.id
    if name in CONSTANTS:
        return name
    if name in FUNCTIONS:
        raise ParamSyntaxError(
            f"Function {name!r} must be called, not used as a value"
        )
    if name in UNIT_FACTORS:
        raise ParamSyntaxError(
            f"Unit suffix {name!r} cannot be used as a standalone name"
        )
    return _validate_param_name(name)


def _compile_expression(
    expression: object,
) -> tuple[tuple[_Instruction, ...], frozenset[str]]:
    """Parse, validate, and compile an expression iteratively into RPN ops."""
    raw = _precheck_raw_expression(expression)
    rewritten = _rewrite_unit_suffixes(raw)

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(rewritten, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        raise ParamSyntaxError(f"Invalid expression syntax: {exc}") from exc

    if not isinstance(tree, ast.Expression):
        raise ParamSyntaxError("Expected a single expression")

    instructions: list[_Instruction] = []
    references: set[str] = set()
    node_count = 0

    # Stack entries: (ast_node, depth, chain_len, visited)
    stack: list[tuple[ast.AST, int, int, bool]] = [(tree.body, 1, 0, False)]

    while stack:
        node, depth, chain_len, visited = stack.pop()

        if visited:
            if isinstance(node, ast.UnaryOp):
                instructions.append(_Instruction("UNARY", type(node.op)))
            elif isinstance(node, ast.BinOp):
                instructions.append(_Instruction("BINOP", type(node.op)))
            elif isinstance(node, ast.Call):
                assert isinstance(node.func, ast.Name)
                instructions.append(_Instruction("CALL", node.func.id))
            continue

        node_count += 1
        if node_count > MAX_AST_NODES:
            raise ParamSyntaxError(
                f"Expression exceeds maximum AST node count of {MAX_AST_NODES}"
            )
        if depth > MAX_AST_DEPTH:
            raise ParamSyntaxError(
                f"Expression AST depth exceeds maximum of {MAX_AST_DEPTH}"
            )
        effective_depth = depth + (chain_len // _CHAIN_DEPTH_DIVISOR)
        if effective_depth > MAX_AST_DEPTH:
            # The Python parser builds a left-nested tree for "a + b + c + ...",
            # so a flat chain is charged one nesting level per
            # _CHAIN_DEPTH_DIVISOR operators (CD-026 g): at the top level that
            # allows MAX_FLAT_CHAIN_TERMS terms.
            raise ParamSyntaxError(
                "Expression operator chain is too long: a flat chain of + - * / "
                f"may hold at most {MAX_FLAT_CHAIN_TERMS} terms at the top level "
                f"(one nesting level per {_CHAIN_DEPTH_DIVISOR} operators, "
                f"depth limit {MAX_AST_DEPTH})"
            )

        if isinstance(node, ast.Constant):
            val = node.value
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                raise ParamSyntaxError(
                    f"Disallowed literal type {type(val).__name__}"
                )
            try:
                fval = float(val)
            except OverflowError as exc:
                raise ParamSyntaxError("Numeric literal overflows float") from exc
            if not math.isfinite(fval):
                raise ParamSyntaxError("Numeric literal must be finite")
            instructions.append(_Instruction("PUSH_CONST", fval))

        elif isinstance(node, ast.Name):
            name = _validate_ast_name(node)
            if name in CONSTANTS:
                instructions.append(_Instruction("PUSH_CONST", CONSTANTS[name]))
            else:
                references.add(name)
                instructions.append(_Instruction("PUSH_VAR", name))

        elif isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, (ast.UAdd, ast.USub)):
                raise ParamSyntaxError(
                    f"Disallowed unary operator {type(node.op).__name__}"
                )
            stack.append((node, depth, chain_len, True))
            stack.append((node.operand, depth + 1, 0, False))

        elif isinstance(node, ast.BinOp):
            if not isinstance(
                node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)
            ):
                raise ParamSyntaxError(
                    f"Disallowed binary operator {type(node.op).__name__}"
                )
            stack.append((node, depth, chain_len, True))
            stack.append((node.right, depth + 1, 0, False))
            if isinstance(node.op, _LEFT_ASSOC_BINOPS):
                stack.append((node.left, depth, chain_len + 1, False))
            else:
                stack.append((node.left, depth + 1, 0, False))

        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise ParamSyntaxError("Only direct named function calls are allowed")
            if node.keywords:
                raise ParamSyntaxError("Keyword arguments are not allowed")
            for arg in node.args:
                if isinstance(arg, ast.Starred):
                    raise ParamSyntaxError("Starred arguments are not allowed")
            func_name = node.func.id
            if func_name not in FUNCTIONS:
                raise ParamSyntaxError(f"Unknown or disallowed function {func_name!r}")
            _, expected_arity = FUNCTIONS[func_name]
            if len(node.args) != expected_arity:
                raise ParamSyntaxError(
                    f"Function {func_name!r} expects {expected_arity} argument(s), "
                    f"got {len(node.args)}"
                )
            stack.append((node, depth, chain_len, True))
            for arg in reversed(node.args):
                stack.append((arg, depth + 1, 0, False))

        else:
            raise ParamSyntaxError(
                f"Disallowed expression construct: {type(node).__name__}"
            )

    return tuple(instructions), frozenset(references)


def _check_finite_real(value: object) -> float:
    """Verify an intermediate arithmetic result is a finite real float."""
    if isinstance(value, complex):
        raise ParamSyntaxError("Expression produced a complex result")
    if not isinstance(value, float):
        raise ParamSyntaxError(
            f"Expression produced non-float result {type(value).__name__}"
        )
    if not math.isfinite(value):
        raise ParamSyntaxError("Expression produced a non-finite result")
    # Negative zero never leaves an operation (CD-059), so a result does not
    # depend on whether a sub-expression is inline or its own parameter.
    return 0.0 if value == 0.0 else value


def _evaluate_instructions(
    instructions: tuple[_Instruction, ...],
    names: Mapping[str, float],
) -> float:
    """Evaluate validated RPN instructions iteratively in float arithmetic."""
    stack: list[float] = []

    for instr in instructions:
        opcode = instr.opcode
        operand = instr.operand

        if opcode == "PUSH_CONST":
            stack.append(operand)
        elif opcode == "PUSH_VAR":
            if operand not in names:
                raise ParamSyntaxError(f"Unknown parameter {operand!r}")
            stack.append(names[operand])
        elif opcode == "UNARY":
            val = stack.pop()
            result = -val if operand is ast.USub else val
            stack.append(_check_finite_real(result))
        elif opcode == "BINOP":
            rhs = stack.pop()
            lhs = stack.pop()
            try:
                if operand is ast.Add:
                    raw = lhs + rhs
                elif operand is ast.Sub:
                    raw = lhs - rhs
                elif operand is ast.Mult:
                    raw = lhs * rhs
                elif operand is ast.Div:
                    raw = lhs / rhs
                else:
                    raw = lhs**rhs
            except (ZeroDivisionError, OverflowError, ValueError) as exc:
                raise ParamSyntaxError(f"Arithmetic error: {exc}") from exc
            stack.append(_check_finite_real(raw))
        elif opcode == "CALL":
            fn, arity = FUNCTIONS[operand]
            args = stack[-arity:]
            del stack[-arity:]
            try:
                raw = fn(*args)
            except (ValueError, OverflowError, ZeroDivisionError, TypeError) as exc:
                raise ParamSyntaxError(
                    f"Math error in {operand}(): {exc}"
                ) from exc
            stack.append(_check_finite_real(raw))

    if len(stack) != 1:
        raise ParamSyntaxError("Malformed expression stack state")
    final = stack[0]
    return 0.0 if final == 0.0 else final


def extract_references(expression: str) -> frozenset[str]:
    """Validate ``expression`` and return referenced non-constant parameter names."""
    _, refs = _compile_expression(expression)
    return refs


def evaluate_expression(
    expression: str,
    names: Mapping[str, float] | None = None,
) -> float:
    """Evaluate a single parametric expression in SI units."""
    validated_names = _validate_names_mapping(names)
    instructions, _ = _compile_expression(expression)
    return _evaluate_instructions(instructions, validated_names)


def _find_cycle_iterative(
    order: list[str],
    refs_map: dict[str, frozenset[str]],
    remaining: set[str],
    index_of: dict[str, int],
) -> tuple[str, ...]:
    """Find a deterministic simple cycle among remaining non-zero-indegree nodes."""
    current = next(name for name in order if name in remaining)
    path: list[str] = []
    pos_in_path: dict[str, int] = {}

    while current not in pos_in_path:
        pos_in_path[current] = len(path)
        path.append(current)
        next_candidates = [ref for ref in refs_map[current] if ref in remaining]
        current = min(next_candidates, key=index_of.__getitem__)

    start = pos_in_path[current]
    return tuple(path[start:] + [current])


def evaluate_table(expressions: Mapping[str, str]) -> dict[str, float]:
    """Evaluate a mapping of parameter expressions in topological dependency order."""
    if not isinstance(expressions, Mapping):
        raise ParamSyntaxError(
            f"expressions must be a mapping, got {type(expressions).__name__}"
        )

    order: list[str] = list(expressions.keys())
    index_of: dict[str, int] = {}
    compiled: dict[str, tuple[_Instruction, ...]] = {}
    refs_map: dict[str, frozenset[str]] = {}

    for idx, (raw_name, raw_expr) in enumerate(expressions.items()):
        clean_name = _validate_param_name(raw_name)
        index_of[clean_name] = idx
        try:
            instructions, refs = _compile_expression(raw_expr)
        except ParamSyntaxError as exc:
            raise ParamSyntaxError(exc.message, parameter=clean_name) from exc
        compiled[clean_name] = instructions
        refs_map[clean_name] = refs

    known_names = set(order)
    for name in order:
        unknown = sorted(ref for ref in refs_map[name] if ref not in known_names)
        if unknown:
            raise ParamSyntaxError(
                f"Unknown parameter reference {unknown[0]!r} in parameter {name!r}",
                parameter=name,
            )

    in_degree: dict[str, int] = {name: len(refs_map[name]) for name in order}
    dependents: dict[str, list[str]] = {name: [] for name in order}
    for name in order:
        for dep in refs_map[name]:
            dependents[dep].append(name)

    ready_heap: list[tuple[int, str]] = [
        (index_of[name], name) for name in order if in_degree[name] == 0
    ]
    heapq.heapify(ready_heap)

    topo_order: list[str] = []
    while ready_heap:
        _, current = heapq.heappop(ready_heap)
        topo_order.append(current)
        for dep_name in dependents[current]:
            in_degree[dep_name] -= 1
            if in_degree[dep_name] == 0:
                heapq.heappush(ready_heap, (index_of[dep_name], dep_name))

    if len(topo_order) != len(order):
        remaining = {name for name in order if in_degree[name] > 0}
        cycle = _find_cycle_iterative(order, refs_map, remaining, index_of)
        raise ParamCycleError(cycle)

    values: dict[str, float] = {}
    for name in topo_order:
        try:
            values[name] = _evaluate_instructions(compiled[name], values)
        except ParamSyntaxError as exc:
            raise ParamSyntaxError(exc.message, parameter=name) from exc

    return values


def stored_value(value: float) -> float:
    """Return ``value`` as it is stored in ``evaluated_si``: 12 decimals, no ``-0.0``."""
    rounded = round(value, serialize.FLOAT_DECIMALS)
    return 0.0 if rounded == 0.0 else rounded


def evaluate_parameter_table(table: ParameterTable) -> ParameterTable:
    """Return a new ``ParameterTable`` with updated ``evaluated_si`` values.

    Entries are evaluated at full double precision (a dependent entry sees the
    unrounded value of the entries it references); each ``evaluated_si`` is
    then stored with the canonical 12-decimal rounding, so the returned table
    equals the same table after a save and reload. ``evaluated_si`` on disk is
    fresh exactly when it equals ``stored_value(evaluate(expression))`` (CD-059).
    """
    if not isinstance(table, ParameterTable):
        raise ParamSyntaxError(
            f"table must be a ParameterTable, got {type(table).__name__}"
        )

    seen: set[str] = set()
    raw_expressions: dict[str, str] = {}
    for entry in table.parameters:
        if entry.name in seen:
            raise ParamSyntaxError(
                f"Duplicate parameter name {entry.name!r}",
                parameter=entry.name,
            )
        seen.add(entry.name)
        raw_expressions[entry.name] = entry.expression

    evaluated = evaluate_table(raw_expressions)
    new_entries: list[ParameterEntry] = [
        entry.model_copy(update={"evaluated_si": stored_value(evaluated[entry.name])})
        for entry in table.parameters
    ]
    return table.model_copy(update={"parameters": new_entries})


__all__ = [
    "PARAM_SYNTAX",
    "PARAM_CYCLE",
    "ExpressionError",
    "ParamSyntaxError",
    "ParamCycleError",
    "UNIT_FACTORS",
    "CONSTANTS",
    "FUNCTIONS",
    "RESERVED_NAMES",
    "MAX_EXPRESSION_LENGTH",
    "MAX_AST_DEPTH",
    "MAX_AST_NODES",
    "MAX_FLAT_CHAIN_TERMS",
    "evaluate_expression",
    "extract_references",
    "evaluate_table",
    "stored_value",
    "evaluate_parameter_table",
]
