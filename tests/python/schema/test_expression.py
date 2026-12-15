"""Tests for sandboxed parametric expression parsing and evaluation."""

from __future__ import annotations

import ast
import math
import time
from pathlib import Path
from uuid import UUID

import pytest

from emengine.schema import expression as expr_mod
from emengine.schema.expression import (
    CONSTANTS,
    FUNCTIONS,
    MAX_AST_DEPTH,
    MAX_AST_NODES,
    MAX_EXPRESSION_LENGTH,
    PARAM_CYCLE,
    PARAM_SYNTAX,
    RESERVED_NAMES,
    UNIT_FACTORS,
    ExpressionError,
    ParamCycleError,
    ParamSyntaxError,
    evaluate_expression,
    evaluate_parameter_table,
    evaluate_table,
    extract_references,
)
from emengine.schema.models import ParameterEntry, ParameterTable


def uuid7(n: int = 0) -> UUID:
    """Build a deterministic valid RFC 4122 version-7 UUID by bit manipulation."""
    unix_ts_ms = (0x0193A8B20000 + n) & ((1 << 48) - 1)
    rand_a = n & 0x0FFF
    rand_b = (0x123456789ABCDEF0 + n) & ((1 << 62) - 1)
    value = (
        (unix_ts_ms << 80)
        | (0x7 << 76)
        | (rand_a << 64)
        | (0b10 << 62)
        | rand_b
    )
    return UUID(int=value)


def test_public_constants_and_read_only_mappings() -> None:
    assert PARAM_SYNTAX == -32002
    assert PARAM_CYCLE == -32003
    assert MAX_EXPRESSION_LENGTH == 1024
    assert MAX_AST_DEPTH == 64
    assert MAX_AST_NODES == 2000

    assert set(UNIT_FACTORS.keys()) == {
        "mm",
        "um",
        "cm",
        "in",
        "mil",
        "kHz",
        "MHz",
        "GHz",
        "deg",
    }
    assert len(UNIT_FACTORS) == 9
    assert UNIT_FACTORS["mm"] == 1e-3
    assert UNIT_FACTORS["um"] == 1e-6
    assert UNIT_FACTORS["cm"] == 1e-2
    assert UNIT_FACTORS["in"] == 0.0254
    assert UNIT_FACTORS["mil"] == 2.54e-5
    assert UNIT_FACTORS["kHz"] == 1e3
    assert UNIT_FACTORS["MHz"] == 1e6
    assert UNIT_FACTORS["GHz"] == 1e9
    assert UNIT_FACTORS["deg"] == math.pi / 180.0

    assert dict(CONSTANTS) == {
        "pi": math.pi,
        "c0": 299792458.0,
        "mu0": 1.25663706212e-6,
        "eps0": 8.8541878128e-12,
    }
    assert set(FUNCTIONS.keys()) == {
        "sin",
        "cos",
        "tan",
        "asin",
        "acos",
        "sqrt",
        "exp",
        "log10",
        "atan2",
    }
    assert all(arity == 1 for name, (_, arity) in FUNCTIONS.items() if name != "atan2")
    assert FUNCTIONS["atan2"][1] == 2
    assert RESERVED_NAMES == (
        frozenset(UNIT_FACTORS) | frozenset(CONSTANTS) | frozenset(FUNCTIONS)
    )

    with pytest.raises(TypeError):
        UNIT_FACTORS["m"] = 1.0  # type: ignore[index]
    with pytest.raises(TypeError):
        CONSTANTS["e"] = math.e  # type: ignore[index]
    with pytest.raises(TypeError):
        FUNCTIONS["abs"] = (abs, 1)  # type: ignore[index]


def test_operators_precedence_and_associativity() -> None:
    assert evaluate_expression("1 + 2") == 3.0
    assert evaluate_expression("5 - 8") == -3.0
    assert evaluate_expression("3 * 4") == 12.0
    assert evaluate_expression("7 / 2") == 3.5
    assert evaluate_expression("2 ** 5") == 32.0
    assert evaluate_expression("+4.5") == 4.5
    assert evaluate_expression("-4.5") == -4.5
    assert evaluate_expression("--4.5") == 4.5
    assert evaluate_expression("2 + 3 * 4") == 14.0
    assert evaluate_expression("(2 + 3) * 4") == 20.0
    assert evaluate_expression("2 ** 3 ** 2") == 512.0
    assert evaluate_expression("-2 ** 2") == -4.0
    assert evaluate_expression("(-2) ** 2") == 4.0
    assert evaluate_expression("10 - 3 - 2") == 5.0

    neg_zero = evaluate_expression("-0.0")
    assert neg_zero == 0.0
    assert math.copysign(1.0, neg_zero) == 1.0

    neg_zero_mul = evaluate_expression("-1 * 0")
    assert neg_zero_mul == 0.0
    assert math.copysign(1.0, neg_zero_mul) == 1.0


def test_functions_and_arity() -> None:
    assert evaluate_expression("sin(pi / 6)") == pytest.approx(0.5)
    assert evaluate_expression("cos(pi)") == pytest.approx(-1.0)
    assert evaluate_expression("tan(pi / 4)") == pytest.approx(1.0)
    assert evaluate_expression("asin(0.5)") == pytest.approx(math.pi / 6.0)
    assert evaluate_expression("acos(0.5)") == pytest.approx(math.pi / 3.0)
    assert evaluate_expression("sqrt(9)") == 3.0
    assert evaluate_expression("exp(1)") == pytest.approx(math.e)
    assert evaluate_expression("log10(1000)") == pytest.approx(3.0)
    assert evaluate_expression("atan2(1, 1)") == pytest.approx(math.pi / 4.0)
    assert evaluate_expression("atan2(-1, 0)") == pytest.approx(-math.pi / 2.0)

    for bad_call in ("sin()", "sin(1, 2)", "atan2()", "atan2(1)", "atan2(1, 2, 3)"):
        with pytest.raises(ParamSyntaxError) as exc:
            evaluate_expression(bad_call)
        assert exc.value.code == PARAM_SYNTAX


def test_constants_exact() -> None:
    assert evaluate_expression("pi") == math.pi
    assert evaluate_expression("c0") == 299792458.0
    assert evaluate_expression("mu0") == 1.25663706212e-6
    assert evaluate_expression("eps0") == 8.8541878128e-12


@pytest.mark.parametrize(
    ("suffix", "factor"),
    [
        ("mm", 1e-3),
        ("um", 1e-6),
        ("cm", 1e-2),
        ("in", 0.0254),
        ("mil", 2.54e-5),
        ("kHz", 1e3),
        ("MHz", 1e6),
        ("GHz", 1e9),
        ("deg", math.pi / 180.0),
    ],
)
def test_all_unit_suffixes_tight_and_spaced(suffix: str, factor: float) -> None:
    assert evaluate_expression(f"5{suffix}") == pytest.approx(5.0 * factor, rel=1e-15, abs=0.0)
    assert evaluate_expression(f"5 {suffix}") == pytest.approx(5.0 * factor, rel=1e-15, abs=0.0)
    assert evaluate_expression(f"5\t{suffix}") == pytest.approx(5.0 * factor, rel=1e-15, abs=0.0)


def test_unit_suffix_precedence_literals_and_edge_cases() -> None:
    assert evaluate_expression("1/10mm") == pytest.approx(100.0)
    assert evaluate_expression("2**3mm") == pytest.approx(2.0**0.003)
    assert evaluate_expression("-5mm") == pytest.approx(-0.005)
    assert evaluate_expression("90deg") == pytest.approx(math.pi / 2.0, rel=1e-15, abs=0.0)
    assert evaluate_expression("90deg**2") == pytest.approx((math.pi / 2.0) ** 2)
    assert evaluate_expression("1e-3mm") == pytest.approx(1e-6)
    assert evaluate_expression("2e3mm") == pytest.approx(2.0)
    assert evaluate_expression("2.5E6 kHz") == pytest.approx(2.5e9)
    assert evaluate_expression(".5mm") == pytest.approx(5e-4)
    assert evaluate_expression("3.mm") == pytest.approx(3e-3)
    assert evaluate_expression("3.in") == pytest.approx(3.0 * 0.0254)
    assert evaluate_expression("c0 / 2.4GHz") == pytest.approx(299792458.0 / 2.4e9)

    assert evaluate_expression("2*inner", {"inner": 3.5}) == 7.0
    assert evaluate_expression("degrees + 1", {"degrees": 4.0}) == 5.0
    assert evaluate_expression("mmx / 2", {"mmx": 10.0}) == 5.0
    assert evaluate_expression("x2mm + 1", {"x2mm": 2.0}) == 3.0


@pytest.mark.parametrize(
    "bad_suffix_expr",
    [
        "x mm",
        "(2) mm",
        "mm",
        "in",
        "2 mm mm",
        "2 GHZ",
        "2 ghz",
        "2 m",
        "2 km",
        "2 Hz",
        "1.5.mm",
        "2mmm",
        "2mm3",
        "2x",
        "3 inner",
        "2mm_1",
        "1e-mm",
        "1e",
        "1e+",
    ],
)
def test_invalid_unit_suffix_expressions(bad_suffix_expr: str) -> None:
    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_expression(bad_suffix_expr, {"x": 2.0, "inner": 1.0})
    assert exc.value.code == PARAM_SYNTAX


def test_extract_references_and_external_names() -> None:
    refs = extract_references("c0 / (2 * f0) + sin(theta) + 5 in + pi * eps0 * mu0")
    assert refs == frozenset({"f0", "theta"})
    assert extract_references("sin(90deg) + sqrt(4)") == frozenset()

    assert evaluate_expression("w + 2 * h", {"w": 0.01, "h": 0.002}) == pytest.approx(0.014)

    with pytest.raises(ParamSyntaxError) as exc:
        extract_references("1 + ")
    assert exc.value.code == PARAM_SYNTAX

    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_expression("missing_var + 1", {"other": 1.0})
    assert exc.value.code == PARAM_SYNTAX


@pytest.mark.parametrize(
    "bad_name",
    [
        "1abc",
        "a-b",
        "a.b",
        "__secret",
        "__builtins__",
        "mm",
        "in",
        "pi",
        "c0",
        "sin",
        "atan2",
        "for",
        "class",
        "lambda",
        "def",
        "α",
        "",
    ],
)
def test_invalid_parameter_names_rejected(bad_name: str) -> None:
    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_expression("1", {bad_name: 1.0})
    assert exc.value.code == PARAM_SYNTAX

    with pytest.raises(ParamSyntaxError) as exc2:
        evaluate_table({bad_name: "1"})
    assert exc2.value.code == PARAM_SYNTAX


def test_invalid_name_values_rejected() -> None:
    for bad_val in (True, False, float("nan"), float("inf"), float("-inf"), "1"):
        with pytest.raises(ParamSyntaxError) as exc:
            evaluate_expression("a", {"a": bad_val})  # type: ignore[dict-item]
        assert exc.value.code == PARAM_SYNTAX


def test_evaluate_table_dependency_order_and_determinism() -> None:
    assert evaluate_table({}) == {}

    raw = {
        "area": "width * length",
        "length": "2 * width + 5mm",
        "width": "10mm",
        "indep": "42",
    }
    result_1 = evaluate_table(raw)
    result_2 = evaluate_table(raw)
    assert list(result_1.keys()) == list(result_2.keys())
    assert list(result_1.keys()) == ["width", "length", "area", "indep"]
    assert result_1["width"] == pytest.approx(0.01)
    assert result_1["length"] == pytest.approx(0.025)
    assert result_1["area"] == pytest.approx(0.00025)
    assert result_1["indep"] == 42.0

    # Verify dependency invariant explicitly for arbitrary ordering
    seen: set[str] = set()
    for key in result_1:
        assert extract_references(raw[key]) <= seen
        seen.add(key)


def test_evaluate_table_5000_chain_iterative() -> None:
    # Reverse input order so dependency order flips every single entry
    chain = {f"p{i}": f"p{i - 1} + 1" for i in range(4999, 0, -1)}
    chain["p0"] = "0"
    result = evaluate_table(chain)
    assert len(result) == 5000
    assert result["p0"] == 0.0
    assert result["p4999"] == 4999.0
    assert list(result.keys())[0] == "p0"
    assert list(result.keys())[-1] == "p4999"


def test_evaluate_table_error_attribution_and_cycles() -> None:
    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_table({"ok": "1", "bad_one": "1 + ", "bad_two": "2 + "})
    assert exc.value.code == PARAM_SYNTAX
    assert exc.value.parameter == "bad_one"

    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_table({"ok": "1", "ref_err": "unknown_sym + 1"})
    assert exc.value.code == PARAM_SYNTAX
    assert exc.value.parameter == "ref_err"

    # Self-reference
    with pytest.raises(ParamCycleError) as exc_self:
        evaluate_table({"a": "a + 1"})
    assert exc_self.value.code == PARAM_CYCLE
    assert exc_self.value.code_name == "PARAM_CYCLE"
    assert exc_self.value.cycle == ("a", "a")
    assert "a -> a" in exc_self.value.message

    # 2-cycle
    with pytest.raises(ParamCycleError) as exc_two:
        evaluate_table({"a": "b + 1", "b": "a + 1"})
    assert exc_two.value.code == PARAM_CYCLE
    assert exc_two.value.cycle == ("a", "b", "a")
    assert "a -> b -> a" in exc_two.value.message

    # 3-cycle with unrelated valid entries
    with pytest.raises(ParamCycleError) as exc_three:
        evaluate_table(
            {
                "valid1": "10mm",
                "x": "y + 1",
                "y": "z + 1",
                "z": "x + 1",
                "valid2": "valid1 * 2",
            }
        )
    assert exc_three.value.code == PARAM_CYCLE
    assert exc_three.value.cycle == ("x", "y", "z", "x")
    assert "x -> y -> z -> x" in exc_three.value.message
    assert isinstance(exc_three.value, ExpressionError)


def test_evaluate_parameter_table_immutability_and_duplicates() -> None:
    e_area = ParameterEntry(
        id=uuid7(1),
        name="area",
        expression="w * h",
        evaluated_si=0.0,
        display_unit="m",
        description="cross section",
    )
    e_w = ParameterEntry(
        id=uuid7(2),
        name="w",
        expression="10mm",
        evaluated_si=999.0,
        display_unit="mm",
    )
    e_h = ParameterEntry(
        id=uuid7(3),
        name="h",
        expression="20mm",
        evaluated_si=999.0,
        display_unit="mm",
    )
    table = ParameterTable(parameters=[e_area, e_w, e_h])

    updated = evaluate_parameter_table(table)
    assert updated is not table
    assert [p.name for p in updated.parameters] == ["area", "w", "h"]
    assert updated.parameters[0].evaluated_si == pytest.approx(0.0002)
    assert updated.parameters[1].evaluated_si == pytest.approx(0.01)
    assert updated.parameters[2].evaluated_si == pytest.approx(0.02)

    # Original table and entries untouched
    assert table.parameters[0].evaluated_si == 0.0
    assert table.parameters[1].evaluated_si == 999.0
    assert table.parameters[2].evaluated_si == 999.0

    dup_table = ParameterTable(
        parameters=[
            ParameterEntry(
                id=uuid7(4),
                name="dup",
                expression="1",
                evaluated_si=0.0,
                display_unit="m",
            ),
            ParameterEntry(
                id=uuid7(5),
                name="dup",
                expression="2",
                evaluated_si=0.0,
                display_unit="m",
            ),
        ]
    )
    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_parameter_table(dup_table)
    assert exc.value.code == PARAM_SYNTAX
    assert exc.value.parameter == "dup"


def test_limits_empty_non_str_and_flat_chains() -> None:
    assert evaluate_expression("1" + "+1" * 100) == 101.0

    for bad_input in ("", "   ", "\t\t", None, 123, 1.5, b"1+1"):
        with pytest.raises(ParamSyntaxError) as exc:
            evaluate_expression(bad_input)  # type: ignore[arg-type]
        assert exc.value.code == PARAM_SYNTAX

    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_expression("1" * (MAX_EXPRESSION_LENGTH + 1))
    assert exc.value.code == PARAM_SYNTAX

    for deep_expr in (
        "(" * 500 + "1" + ")" * 500,
        "-" * 500 + "1",
        "1" + "+1" * 400,
        "(" * (MAX_AST_DEPTH + 1) + "1" + ")" * (MAX_AST_DEPTH + 1),
    ):
        with pytest.raises(ParamSyntaxError) as exc:
            evaluate_expression(deep_expr)
        assert exc.value.code == PARAM_SYNTAX

    for bad_char_expr in ("1\x00+2", "1\n+2", "1\r+2", "1; 2", "1 # c", "1 \\ + 2"):
        with pytest.raises(ParamSyntaxError) as exc:
            evaluate_expression(bad_char_expr)
        assert exc.value.code == PARAM_SYNTAX


@pytest.mark.parametrize(
    "bad_math_expr",
    [
        "1/0",
        "1/(2-2)",
        "sqrt(-1)",
        "asin(2)",
        "acos(-2)",
        "log10(0)",
        "log10(-1)",
        "exp(1000)",
        "1e308*10",
        "(-8)**0.5",
        "0**-1",
        "1e500",
    ],
)
def test_numeric_failures_map_to_param_syntax(bad_math_expr: str) -> None:
    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_expression(bad_math_expr)
    assert exc.value.code == PARAM_SYNTAX


@pytest.mark.parametrize("abuse_expr", ["9**9**9**9", "2**2**2**2**2**2"])
def test_power_tower_fails_fast(abuse_expr: str) -> None:
    t0 = time.perf_counter()
    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_expression(abuse_expr)
    elapsed = time.perf_counter() - t0
    assert exc.value.code == PARAM_SYNTAX
    assert elapsed < 2.0


@pytest.mark.parametrize(
    "escape_expr",
    [
        "__import__('os').system('echo hi')",
        "().__class__.__bases__[0].__subclasses__()",
        "open('x','w')",
        "eval('1')",
        "exec('1')",
        "(lambda: 1)()",
        "[x for x in (1,2)]",
        "getattr(pi, '__class__')",
        "pi.__class__",
        "sin.__globals__",
        "x[0]",
        "'a'*3",
        "f'{1}'",
        "sqrt(x=4)",
        "sqrt(*[4])",
        "1 if 1 else 2",
        "1; 2",
        "1\nimport os",
        "(a := 1)",
        "__builtins__",
        "compile('1','','eval')",
        "globals()",
        "1 .real",
        "True",
        "None",
        "1j",
        "0x10",
        "0o7",
        "0b1",
        "1_000",
        "sin",
        "sin + 1",
        "pi(1)",
        "sin(1)(2)",
        "1 < 2",
        "5 // 2",
        "5 % 2",
        "~1",
        "1 @ 2",
        "not 1",
    ],
)
def test_sandbox_escapes_and_disallowed_constructs(escape_expr: str) -> None:
    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_expression(escape_expr, {"x": 1.0})
    assert exc.value.code == PARAM_SYNTAX


def test_sandbox_no_side_effect_file_creation(tmp_path: Path) -> None:
    target = tmp_path / "pwned.txt"
    payload = f"open({str(target)!r}, 'w').write('owned')"
    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_expression(payload)
    assert exc.value.code == PARAM_SYNTAX
    assert not target.exists()


def test_source_audit_no_dangerous_calls_or_imports() -> None:
    source_path = Path(expr_mod.__file__)
    source_text = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source_text)

    forbidden_calls = {"eval", "exec", "compile", "__import__", "getattr"}
    forbidden_imports = {
        "importlib",
        "ctypes",
        "os",
        "subprocess",
        "sys",
        "emerge",
        "gmsh",
        "openems",
        "nec2c",
        "palace",
        "CSXCAD",
    }

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in forbidden_calls
        elif isinstance(node, ast.Import):
            for alias in node.names:
                top_pkg = alias.name.split(".")[0]
                assert top_pkg not in forbidden_imports
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            top_pkg = node.module.split(".")[0]
            assert top_pkg not in forbidden_imports


@pytest.mark.parametrize(
    "juxtaposed",
    ["sin 2mm", "sqrt 4 mm", "sqrt 4", "x 2mm", "pi 2mm", "2 (3)", "2mm (3)", "2mm 3mm"],
)
def test_suffixed_literal_never_forms_an_implicit_call(juxtaposed: str) -> None:
    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_expression(juxtaposed, {"x": 1.0})
    assert exc.value.code == PARAM_SYNTAX


@pytest.mark.parametrize(
    "non_ascii",
    [
        "ｓｉｎ(1)",  # full-width "sin": NFKC-normalizes to sin
        "ｐｉ",  # full-width "pi"
        "2 ｍｍ",  # full-width "mm"
        "١ + 1",  # Arabic-Indic digit
        "1 − 2",  # Unicode minus
        "1 + 2",  # no-break space
        "α + 1",
    ],
)
def test_non_ascii_input_rejected(non_ascii: str) -> None:
    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_expression(non_ascii, {"x": 1.0})
    assert exc.value.code == PARAM_SYNTAX


def test_suffixed_literal_overflow_is_typed() -> None:
    with pytest.raises(ParamSyntaxError) as exc:
        evaluate_expression("1e308GHz")
    assert exc.value.code == PARAM_SYNTAX
    assert evaluate_expression("0mm") == 0.0


def test_errors_use_the_frozen_error_code_enum() -> None:
    from emengine.schema.errors import EMEngineError, ErrorCode

    assert PARAM_SYNTAX is ErrorCode.PARAM_SYNTAX
    assert PARAM_CYCLE is ErrorCode.PARAM_CYCLE
    with pytest.raises(EMEngineError) as exc:
        evaluate_expression("1 +")
    assert exc.value.code is ErrorCode.PARAM_SYNTAX
    assert isinstance(exc.value, ValueError)
    assert exc.value.diagnostics == ()
    with pytest.raises(EMEngineError) as cyc:
        evaluate_table({"a": "a"})
    assert cyc.value.code is ErrorCode.PARAM_CYCLE
    assert cyc.value.code_name == "PARAM_CYCLE"


def test_no_warning_or_raw_exception_for_odd_inputs() -> None:
    import warnings

    odd = ["1(2)", "1[0]", "(1,2)", "{1}", "[1]", "1 is 1", "..", ".", "e", "1e5e5", "()", "**2", "2**", "1 2"]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        for text in odd:
            with pytest.raises(ParamSyntaxError) as exc:
                evaluate_expression(text)
            assert exc.value.code == PARAM_SYNTAX


# --- 1R interim review (2026-12-14) regression tests ------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (" 1", 1.0),
        ("\t2mm", 0.002),
        (" 2mm + 1", 1.002),
        (" (1)", 1.0),
        ("2mm ", 0.002),
        ("(1) ", 1.0),
        (" \t 3 * 2 \t ", 6.0),
    ],
)
def test_spaces_and_tabs_at_either_end_are_ignored(text: str, expected: float) -> None:
    assert evaluate_expression(text) == pytest.approx(expected, rel=0, abs=1e-15)
    assert extract_references(text) == frozenset()


@pytest.mark.parametrize("text", ["\n1", "1\n", " \n 1", "\r1", "\x0b1", "\x0c1"])
def test_other_edge_whitespace_is_still_rejected(text: str) -> None:
    with pytest.raises(ParamSyntaxError) as exc_info:
        evaluate_expression(text)
    assert exc_info.value.code == PARAM_SYNTAX
    assert "unexpected indent" not in str(exc_info.value)


def test_flat_chain_limit_is_documented_and_reported_with_its_own_message() -> None:
    """CD-026 (g): a flat top-level chain of + - * / holds at most 256 terms."""
    limit = expr_mod.MAX_FLAT_CHAIN_TERMS
    assert limit == 256 == MAX_AST_DEPTH * 4
    for operator in ("+", "*", "-", "/"):
        at_limit = operator.join(["1"] * limit)
        assert len(at_limit) <= MAX_EXPRESSION_LENGTH
        evaluate_expression(at_limit)
        with pytest.raises(ParamSyntaxError) as exc_info:
            evaluate_expression(operator.join(["1"] * (limit + 1)))
        message = str(exc_info.value)
        assert exc_info.value.code == PARAM_SYNTAX
        assert "operator chain is too long" in message
        assert "256 terms" in message
        assert "AST depth exceeds" not in message
    assert evaluate_expression("+".join(["1"] * limit)) == float(limit)

    # Real bracket nesting keeps the depth message.
    with pytest.raises(ParamSyntaxError) as exc_depth:
        evaluate_expression("(" * (MAX_AST_DEPTH + 1) + "1" + ")" * (MAX_AST_DEPTH + 1))
    assert "nesting depth exceeds" in str(exc_depth.value)


# --- CD-059 (1R-13 reopen review): exact decimal scaling, leading zeros, -0.0, stored value ---


CD059_DECIMAL_SUFFIXES = {"mm": -3, "um": -6, "cm": -2, "kHz": 3, "MHz": 6, "GHz": 9}


def test_cd059_power_of_ten_suffix_is_the_nearest_double_of_the_typed_decimal() -> None:
    """``1.001GHz`` is ``1.001e9`` exactly, for a grid of ordinary literals."""
    assert set(CD059_DECIMAL_SUFFIXES) == {s for s, f in UNIT_FACTORS.items() if s not in ("in", "mil", "deg")}
    for suffix, shift in CD059_DECIMAL_SUFFIXES.items():
        assert UNIT_FACTORS[suffix] == float(f"1e{shift}")
    mantissas = [f"{whole}.{frac:03d}" for whole in (0, 1, 2, 7, 22, 300) for frac in range(0, 1000, 37)]
    mantissas += ["0.07", "0.067", "1.001", "2.4", "22.86", "4.86", "1.524", "5", "73", "0.1", ".5", "1.", "10.16"]
    differs_from_multiplication = 0
    for suffix, shift in CD059_DECIMAL_SUFFIXES.items():
        for mantissa in mantissas:
            for exponent in ("", "e2", "E-3", "e+1"):
                literal = mantissa + exponent
                base, _, exp = literal.lower().partition("e")
                expected = float(f"{base}e{int(exp or 0) + shift}")
                got = evaluate_expression(f"{literal}{suffix}", {})
                assert got == expected, (literal, suffix)
                assert evaluate_expression(f"{literal} {suffix}", {}) == expected
                differs_from_multiplication += expected != float(literal) * UNIT_FACTORS[suffix]
    # The old rule (binary multiplication) was off by one unit in the last place for some of these.
    assert differs_from_multiplication > 0
    assert evaluate_expression("1.001GHz", {}) == 1001000000.0
    assert evaluate_expression("0.067GHz", {}) == 67000000.0
    assert evaluate_expression("0.07mm", {}) == 7e-05


def test_cd059_in_mil_deg_keep_one_multiplication_by_the_factor() -> None:
    for literal in ("1", "2.5", "10", "0.3", "90", "33.3"):
        for suffix in ("in", "mil", "deg"):
            assert evaluate_expression(f"{literal}{suffix}", {}) == float(literal) * UNIT_FACTORS[suffix]
    assert evaluate_expression("2.5in", {}) == 0.0635
    assert evaluate_expression("180deg", {}) == math.pi


def test_cd059_suffix_scaling_overflow_and_underflow() -> None:
    with pytest.raises(ParamSyntaxError):
        evaluate_expression("1e400mm", {})
    with pytest.raises(ParamSyntaxError):
        evaluate_expression("1e305GHz", {})
    assert evaluate_expression("1e-400mm", {}) == 0.0
    assert evaluate_expression("1e308mm", {}) == 1e305


@pytest.mark.parametrize("literal", ["007", "08", "00", "007.0", "00.5", "007mm", "08 mm", "01e3", "1 + 02", "00.0GHz"])
def test_cd059_leading_zero_is_rejected_for_every_literal_form(literal: str) -> None:
    with pytest.raises(ParamSyntaxError) as exc_info:
        evaluate_expression(literal, {})
    message = str(exc_info.value)
    assert "must not have a leading zero" in message
    assert "0o" not in message, "the message must not advise octal syntax, which the grammar forbids"


@pytest.mark.parametrize(("literal", "value"), [("0", 0.0), ("0.5", 0.5), ("0e0", 0.0), ("0.0", 0.0),
                                                 ("10", 10.0), ("100.010", 100.01), ("1e007", 1e7),
                                                 ("0.5mm", 0.0005), ("0mm", 0.0), (".05", 0.05)])
def test_cd059_ordinary_zero_forms_are_accepted(literal: str, value: float) -> None:
    assert evaluate_expression(literal, {}) == value


def test_cd059_negative_zero_never_leaves_an_operation() -> None:
    def is_positive_zero(x: float) -> bool:
        return x == 0.0 and math.copysign(1.0, x) == 1.0

    for text in ("-0.0", "0*-1", "-0", "0.0*-5", "-(0)", "0/-3", "sin(-0.0)", "sqrt(0)*-1", "-0.0mm"):
        assert is_positive_zero(evaluate_expression(text, {})), text
    # The same expression inline and split into its own parameter gives the same result.
    inline = evaluate_expression("atan2(0*-1, -1)", {})
    split = evaluate_table({"a": "0*-1", "b": "atan2(a, -1)"})["b"]
    assert inline == split == math.pi
    assert evaluate_expression("atan2(0, -0.0)", {}) == 0.0
    assert is_positive_zero(evaluate_table({"a": "-0.0", "b": "atan2(0, a)"})["b"])
    # A negative zero handed in from outside is the caller's value and is normalised on first use.
    assert is_positive_zero(evaluate_expression("a*1", {"a": -0.0}))
    # Checks that no operation can hide: the bare name and a function that keeps the sign of zero.
    assert is_positive_zero(evaluate_expression("a", {"a": -0.0}))
    assert evaluate_expression("atan2(0, a)", {"a": -0.0}) == 0.0


def test_cd059_evaluated_si_is_the_stored_12_decimal_value() -> None:
    from emengine.schema.expression import stored_value
    from emengine.schema.serialize import canonical_bytes, loads

    assert stored_value(1.0 / 3.0) == 0.333333333333
    assert stored_value(-4e-13) == 0.0 and math.copysign(1.0, stored_value(-4e-13)) == 1.0
    assert stored_value(2.5e9) == 2.5e9
    table = ParameterTable(parameters=[
        ParameterEntry(id=uuid7(900), name="third", expression="1/3", evaluated_si=0.0, display_unit="m"),
        ParameterEntry(id=uuid7(901), name="lam", expression="c0/2.4GHz", evaluated_si=0.0, display_unit="m"),
        ParameterEntry(id=uuid7(902), name="scaled", expression="third*3", evaluated_si=0.0, display_unit=""),
    ])
    evaluated = evaluate_parameter_table(table)
    exact = evaluate_table({e.name: e.expression for e in table.parameters})
    by_name = {e.name: e.evaluated_si for e in evaluated.parameters}
    assert by_name == {name: stored_value(value) for name, value in exact.items()}
    assert by_name["third"] == 0.333333333333 != exact["third"]
    # A dependent entry sees the unrounded value: 3 * (1/3) is exactly 1, not 0.999999999999.
    assert by_name["scaled"] == 1.0
    # The in-memory table equals the table after a save and a reload, and re-evaluation is a no-op.
    reloaded = ParameterTable.model_validate(loads(canonical_bytes(evaluated)))
    assert reloaded == evaluated == evaluate_parameter_table(reloaded)
