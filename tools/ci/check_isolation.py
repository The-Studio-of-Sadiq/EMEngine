"""Static AST import-isolation and wheel-license audit for EMEngine CI.

Enforces three isolation rules defined in the EMEngine architecture. The audit
fails closed: where it cannot tell what a statement loads, that statement is a
violation, not a pass.

1. Rule (a) - Kernel import & native-load isolation:
   Python source files under the kernel directory (``python/emengine``) must
   never import GPL/external solver/mesher packages (``emerge``, ``gmsh``,
   ``openems``, ``openEMS``, ``CSXCAD``, ``nec2c``, ``PyNEC``, ``palace``)
   directly (``import`` / ``from ... import``), by name
   (``importlib.import_module``, ``__import__``, ``builtins.__import__``,
   ``importlib.util.find_spec``, ``pkgutil.resolve_name``, ``runpy.run_module``,
   ``sys.modules[...]``), or via native library loaders (``ctypes.CDLL``,
   ``ctypes.WinDLL``, ``ctypes.OleDLL``, ``ctypes.PyDLL``,
   ``ctypes.*.LoadLibrary``, ``ctypes.cdll.<name>``, ``ctypes.cdll[...]``,
   ``ctypes.util.find_library``, ``os.add_dll_directory``,
   ``nt._add_dll_directory``, and any import of ``_ctypes`` or ``cffi``).

2. Rule (b) - Runner shim isolation:
   Python source files under the runners directory (``runners``) must never
   import ``emengine`` or ``emengine.*`` directly or by name.

   Fail-closed rules shared by (a) and (b):

   * ``dynamic-import-unresolved``: a by-name import whose module name is not a
     string literal (a one-time string constant and a literal concatenation are
     resolved; a relative name is resolved against a literal ``package``), an
     import-machinery or native-loader module object used as a value
     (argument, container, ``getattr``) instead of as an attribute base, or
     ``sys.modules`` indexed with a non-literal key.
   * ``dynamic-loader``: loader machinery that builds a module from a path or a
     spec (``importlib.util.spec_from_file_location`` / ``module_from_spec`` /
     ``spec_from_loader``, ``importlib.machinery.*``, ``zipimport.*``,
     ``runpy.run_path``, ``builtins.__dict__``, ``__builtins__``).
   * ``dynamic-code``: ``exec``, ``eval`` and ``compile``.

   A one-time alias of a watched object (``L = ctypes``, ``f =
   importlib.import_module``) is followed. A reviewed line may carry the
   comment ``# isolation-audit: allow <rule>`` for these three rules only; it
   is reported as a reviewed exception. A resolved forbidden import or a
   native load can never be allowed that way.

   Every ``.py``, ``.pyw`` and ``.pyi`` file is scanned. Inside the two trees
   only ``__pycache__`` and directories that cannot be a package (name starting
   with ``.`` or ending in ``.egg-info`` / ``.dist-info``) are skipped; a
   missing kernel or runners directory is a violation.

3. Rule (c) - Wheel-license inventory:
   Inspects installed distributions via ``importlib.metadata``, computes the
   transitive runtime dependency closure of the root distribution
   (``emengine`` by default, excluding ``extra ==`` optional dependencies and
   the root distribution itself), and flags any GPL/AGPL dependency while
   permitting LGPL and permissive licenses. The gate also fails when the root
   distribution is not installed, when a closure member has no recognised
   licence (metadata, then the licence file it ships, then
   ``REVIEWED_LICENSES``), or when a requirement without an environment marker
   is not installed.
"""

from __future__ import annotations

import argparse
import ast
from collections import deque
from dataclasses import dataclass, field
import importlib.metadata
import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Iterable


FORBIDDEN_KERNEL_MODULES: frozenset[str] = frozenset(
    {
        "emerge",
        "gmsh",
        "openems",
        "openEMS",
        "CSXCAD",
        "nec2c",
        "PyNEC",
        "palace",
    }
)

FORBIDDEN_RUNNER_MODULES: frozenset[str] = frozenset({"emengine"})

DYNAMIC_IMPORT_CALLS: frozenset[str] = frozenset(
    {
        "importlib.import_module",
        "importlib.__import__",
        "__import__",
        "builtins.__import__",
    }
)

# APIs that take a module name as text. Value: (keyword of the name argument,
# keyword of the package argument for relative names, or None). The name is the
# first positional argument and the package the second.
NAME_IMPORT_CALLS: dict[str, tuple[str, str | None]] = {
    "importlib.import_module": ("name", "package"),
    "importlib.__import__": ("name", None),
    "__import__": ("name", None),
    "builtins.__import__": ("name", None),
    "importlib.util.find_spec": ("name", "package"),
    "pkgutil.resolve_name": ("name", None),
    "pkgutil.get_loader": ("module_or_name", None),
    "pkgutil.find_loader": ("fullname", None),
    "runpy.run_module": ("mod_name", None),
    "runpy._run_module_as_main": ("mod_name", None),
    "sys.modules.get": ("key", None),
    "sys.modules.pop": ("key", None),
    "sys.modules.__getitem__": ("key", None),
}

# Loader machinery that builds or runs a module from a path, a spec or a loader
# object. The audit cannot tell what such a call loads, so any reference fails.
DYNAMIC_LOADER_REFERENCES: frozenset[str] = frozenset(
    {
        "importlib.util.spec_from_file_location",
        "importlib.util.spec_from_loader",
        "importlib.util.module_from_spec",
        "importlib.util.LazyLoader",
        "runpy.run_path",
        "builtins.__dict__",
    }
)
DYNAMIC_LOADER_MODULE_PREFIXES: tuple[str, ...] = ("importlib.machinery.", "zipimport.")

DYNAMIC_CODE_CALLS: frozenset[str] = frozenset(
    {"builtins.exec", "builtins.eval", "builtins.compile"}
)

# Builtins reached by bare name (unless the file imports something under it).
_BUILTIN_NAMES: dict[str, str] = {
    "__import__": "__import__",
    "exec": "builtins.exec",
    "eval": "builtins.eval",
    "compile": "builtins.compile",
}

NATIVE_LOAD_CALLS: frozenset[str] = frozenset(
    {
        "ctypes.CDLL",
        "ctypes.WinDLL",
        "ctypes.OleDLL",
        "ctypes.PyDLL",
        "ctypes.cdll.LoadLibrary",
        "ctypes.windll.LoadLibrary",
        "ctypes.oledll.LoadLibrary",
        "ctypes.pydll.LoadLibrary",
        "ctypes.util.find_library",
        "os.add_dll_directory",
        "nt._add_dll_directory",
    }
)

NATIVE_LOADER_OBJECTS: frozenset[str] = frozenset(
    {
        "ctypes.cdll",
        "ctypes.windll",
        "ctypes.oledll",
        "ctypes.pydll",
    }
)

# Low-level native-loading modules the kernel must not import at all: every
# use of them is a library load the audit cannot name.
KERNEL_FORBIDDEN_NATIVE_MODULES: frozenset[str] = frozenset(
    {"_ctypes", "cffi", "_cffi_backend"}
)

# Module objects whose attributes load native code (kernel rule) or import
# modules (both rules). A reference to one of them is accepted only as the base
# of an attribute access or as the value of a one-time alias assignment; any
# other use (argument, container, return value, getattr) hides what is loaded.
NATIVE_WATCHED_MODULES: frozenset[str] = frozenset({"ctypes", "ctypes.util", "nt"})
IMPORT_WATCHED_MODULES: frozenset[str] = frozenset(
    {
        "importlib",
        "importlib.util",
        "importlib.machinery",
        "builtins",
        "runpy",
        "pkgutil",
        "zipimport",
    }
)
# ``getattr(module, ...)`` on these is also refused (the attribute is not visible).
GETATTR_WATCHED_MODULES: frozenset[str] = (
    NATIVE_WATCHED_MODULES | IMPORT_WATCHED_MODULES | NATIVE_LOADER_OBJECTS | {"os", "sys"}
)

# Attribute names that reach a module's contents by text (``ctypes.__dict__["CDLL"]``).
REFLECTION_ATTRIBUTES: frozenset[str] = frozenset(
    {"__dict__", "__getattribute__", "__getattr__"}
)

STAR_IMPORT_NAMES: frozenset[str] = (
    DYNAMIC_IMPORT_CALLS
    | frozenset(NAME_IMPORT_CALLS)
    | DYNAMIC_LOADER_REFERENCES
    | NATIVE_LOAD_CALLS
    | NATIVE_LOADER_OBJECTS
    | DYNAMIC_CODE_CALLS
)

# Rules that report "the audit cannot see what this loads". A reviewed line may
# carry ``# isolation-audit: allow <rule>``; it is then listed as a reviewed
# exception instead of failing. Resolved forbidden imports and native loads can
# never be allowed this way.
SUPPRESSIBLE_RULES: frozenset[str] = frozenset(
    {"dynamic-import-unresolved", "dynamic-loader", "dynamic-code"}
)
ALLOW_MARKER_RE = re.compile(r"#\s*isolation-audit:\s*allow\s+([a-z-]+(?:\s*,\s*[a-z-]+)*)")

_EXTRA_MARKER_RE = re.compile(r"""extra\s*==\s*['"]([^'"]+)['"]""")

# Directories never scanned inside the kernel and runner trees. Only names that
# cannot be an importable package are skipped: ``__pycache__`` holds bytecode,
# and a name starting with "." or ending in ".egg-info"/".dist-info" is not a
# valid package name. ``build``, ``dist`` and ``venv`` ARE valid package names
# and are scanned.
SKIP_DIR_NAMES: frozenset[str] = frozenset({"__pycache__"})
SKIP_DIR_SUFFIXES: tuple[str, ...] = (".egg-info", ".dist-info")
PYTHON_SOURCE_SUFFIXES: tuple[str, ...] = (".py", ".pyw", ".pyi")


@dataclass(frozen=True)
class Violation:
    """Single isolation or license violation."""

    rule: str
    file: str
    line: int
    col: int
    detail: str


@dataclass
class DistInfo:
    """Metadata summary for an installed Python distribution."""

    name: str
    version: str
    license: str
    requires: list[str] = field(default_factory=list)


@dataclass
class LicenseResult:
    """Result of checking the transitive runtime dependency closure."""

    violations: list[Violation]
    closure: list[str]
    missing: list[str]
    root_installed: bool
    unknown: list[str] = field(default_factory=list)
    missing_unconditional: list[str] = field(default_factory=list)


@dataclass
class ScanResult:
    """Violations, reviewed exceptions, warnings and file counts of a tree scan."""

    violations: list[Violation]
    counts: dict[str, int]
    reviewed: list[Violation] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _ascii_safe(text: str) -> str:
    """Encode text as ASCII, replacing unrepresentable characters with '?'."""
    return text.encode("ascii", "replace").decode("ascii")


def _should_skip_dir(name: str) -> bool:
    """Return True if a directory should be pruned during tree traversal."""
    return (
        name in SKIP_DIR_NAMES
        or name.startswith(".")
        or name.endswith(SKIP_DIR_SUFFIXES)
    )


def _iter_python_files(root: Path) -> list[Path]:
    """Recursively collect Python source files under ``root``, skipping excluded dirs."""
    if not root.is_dir():
        return []
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not _should_skip_dir(d))
        for filename in sorted(filenames):
            if filename.lower().endswith(PYTHON_SOURCE_SUFFIXES):
                found.append(Path(dirpath) / filename)
    return found


def _collect_import_table(tree: ast.AST) -> dict[str, str]:
    """Map local imported names to qualified dotted names across ``tree``."""
    table: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    table[alias.asname] = alias.name
                else:
                    top = alias.name.split(".", 1)[0]
                    table[top] = top
        elif isinstance(node, ast.ImportFrom):
            if node.level != 0 or node.module is None:
                continue
            for alias in node.names:
                if alias.name == "*":
                    # A star import can bring loader names into scope.
                    for qualified in STAR_IMPORT_NAMES:
                        owner, _, leaf = qualified.rpartition(".")
                        if owner == node.module:
                            table[leaf] = qualified
                    continue
                local_name = alias.asname or alias.name
                table[local_name] = f"{node.module}.{alias.name}"
    return table


def _extract_dotted_name(node: ast.AST) -> list[str] | None:
    """Extract a chain of Name/Attribute identifiers, or None if complex."""
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.Attribute):
        prefix = _extract_dotted_name(node.value)
        if prefix is None:
            return None
        return [*prefix, node.attr]
    return None


def _resolve_dotted_name(
    node: ast.AST, import_table: dict[str, str]
) -> str | None:
    """Resolve an expression's dotted name using ``import_table``."""
    parts = _extract_dotted_name(node)
    if not parts:
        return None
    head = parts[0]
    tail = parts[1:]
    if head in import_table:
        resolved_head = import_table[head]
        return ".".join([resolved_head, *tail]) if tail else resolved_head
    if head in _BUILTIN_NAMES and not tail:
        return _BUILTIN_NAMES[head]
    return None


def _count_name_stores(tree: ast.AST) -> dict[str, int]:
    """Count every binding of each name in the file (any scope)."""
    counts: dict[str, int] = {}

    def bump(name: str | None) -> None:
        if name:
            counts[name] = counts.get(name, 0) + 1

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bump(node.id)
        elif isinstance(node, ast.arg):
            bump(node.arg)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bump(alias.asname or alias.name.split(".", 1)[0])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bump(node.name)
        elif isinstance(node, ast.ExceptHandler):
            bump(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)):
            bump(node.name)
        elif isinstance(node, ast.MatchMapping):
            bump(node.rest)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            for name in node.names:
                bump(name)
    return counts


def _single_assignments(tree: ast.AST, stores: dict[str, int]) -> list[tuple[str, ast.expr]]:
    """Return ``(name, value)`` for names bound exactly once, by a plain assignment."""
    found: list[tuple[str, ast.expr]] = []
    for node in ast.walk(tree):
        target: ast.expr | None = None
        value: ast.expr | None = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        if isinstance(target, ast.Name) and value is not None and stores.get(target.id) == 1:
            found.append((target.id, value))
    return found


def _fold_str(node: ast.AST | None, consts: dict[str, str]) -> str | None:
    """Fold a string literal, a literal concatenation or a one-time string constant."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        return consts.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _fold_str(node.left, consts)
        right = _fold_str(node.right, consts)
        if left is not None and right is not None:
            return left + right
    return None


def _collect_string_constants(
    assignments: list[tuple[str, ast.expr]], import_table: dict[str, str]
) -> dict[str, str]:
    """Resolve names bound once to a string literal (or a concatenation of them)."""
    consts: dict[str, str] = {}
    changed = True
    while changed:
        changed = False
        for name, value in assignments:
            if name in consts or name in import_table:
                continue
            folded = _fold_str(value, consts)
            if folded is not None:
                consts[name] = folded
                changed = True
    return consts


def _is_propagated_alias_target(resolved: str) -> bool:
    """True for objects whose one-time alias the audit follows (``L = ctypes``)."""
    return (
        resolved in NATIVE_WATCHED_MODULES
        or resolved in IMPORT_WATCHED_MODULES
        or resolved in NATIVE_LOADER_OBJECTS
        or resolved in NAME_IMPORT_CALLS
        or resolved in ("sys", "sys.modules", "os")
    )


def _propagate_aliases(
    assignments: list[tuple[str, ast.expr]], import_table: dict[str, str]
) -> set[int]:
    """Add one-time aliases of watched objects to ``import_table``.

    Returns the ids of the assignment value nodes that were followed; those
    references are tracked, so they are not reported as escaping.
    """
    followed: set[int] = set()
    changed = True
    while changed:
        changed = False
        for name, value in assignments:
            if name in import_table:
                continue
            resolved = _resolve_dotted_name(value, import_table)
            if resolved is not None and _is_propagated_alias_target(resolved):
                import_table[name] = resolved
                followed.add(id(value))
                changed = True
    return followed


def _parse_file(path: Path, rel: str) -> tuple[ast.AST | None, Violation | None]:
    """Read ``path`` as bytes and parse via ``ast.parse``."""
    try:
        source_bytes = path.read_bytes()
        tree = ast.parse(source_bytes, filename=str(path))
    except SyntaxError as exc:
        line = exc.lineno if exc.lineno is not None else 1
        col = exc.offset if exc.offset is not None else 0
        return None, Violation(
            rule="unparseable",
            file=rel,
            line=line,
            col=col,
            detail=f"failed to parse Python syntax: {exc.msg}",
        )
    except (ValueError, OSError, RecursionError) as exc:
        return None, Violation(
            rule="unparseable",
            file=rel,
            line=1,
            col=0,
            detail=f"failed to parse source bytes: {exc}",
        )
    return tree, None


def _sort_violations(violations: list[Violation]) -> list[Violation]:
    """Return violations in deterministic report order."""
    return sorted(violations, key=lambda v: (v.file, v.line, v.col, v.rule, v.detail))


_OWN_PACKAGE = "<own package>"


def _resolve_relative_name(name: str, package: str) -> str | None:
    """Resolve a relative module name against a literal package (importlib rules)."""
    level = len(name) - len(name.lstrip("."))
    bits = package.rsplit(".", level - 1)
    if len(bits) < level or not bits[0]:
        return None
    remainder = name[level:]
    return f"{bits[0]}.{remainder}" if remainder else bits[0]


def _call_argument(call: ast.Call, index: int, keyword: str | None) -> ast.expr | None:
    """Return the argument at ``index`` or passed as ``keyword``; None if not visible."""
    if any(isinstance(arg, ast.Starred) for arg in call.args[: index + 1]):
        return None
    if len(call.args) > index:
        return call.args[index]
    if keyword is not None:
        for kw in call.keywords:
            if kw.arg == keyword:
                return kw.value
    return None


def _import_call_target(
    call: ast.Call, resolved: str, consts: dict[str, str]
) -> str | None:
    """Return the absolute module name a name-taking import call loads, or None.

    ``None`` means the audit cannot tell (a non-literal name, a relative name
    without a literal package, starred arguments).
    """
    name_kw, package_kw = NAME_IMPORT_CALLS[resolved]
    name_node = _call_argument(call, 0, name_kw)
    if name_node is None and name_kw != "name":
        name_node = _call_argument(call, 0, "name")
    if isinstance(name_node, ast.Name) and name_node.id == "__name__":
        return _OWN_PACKAGE
    name = _fold_str(name_node, consts)
    if name is None or name == "":
        return None
    if resolved == "pkgutil.resolve_name":
        name = name.split(":", 1)[0]
    if not name.startswith("."):
        return name
    if package_kw is None:
        return None
    package_node = _call_argument(call, 1, package_kw)
    if isinstance(package_node, ast.Name) and package_node.id in ("__package__", "__name__"):
        return _OWN_PACKAGE
    package = _fold_str(package_node, consts)
    if package is None:
        return None
    return _resolve_relative_name(name, package)


@dataclass(frozen=True)
class _ScanMode:
    """What one tree forbids."""

    forbidden: frozenset[str]
    import_rule: str
    dynamic_rule: str
    import_detail: str
    native_rules: bool


_KERNEL_MODE = _ScanMode(
    forbidden=FORBIDDEN_KERNEL_MODULES,
    import_rule="import-statement",
    dynamic_rule="dynamic-import",
    import_detail="forbidden kernel import",
    native_rules=True,
)
_RUNNER_MODE = _ScanMode(
    forbidden=FORBIDDEN_RUNNER_MODULES,
    import_rule="runner-imports-kernel",
    dynamic_rule="runner-imports-kernel",
    import_detail="runner must not import kernel module",
    native_rules=False,
)


def _allowed_rules_by_line(path: Path) -> dict[int, set[str]]:
    """Map 1-based line numbers to the rules allowed by an audit marker comment."""
    try:
        text = path.read_bytes().decode("utf-8", "replace")
    except OSError:
        return {}
    allowed: dict[int, set[str]] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        match = ALLOW_MARKER_RE.search(line)
        if match is not None:
            allowed[number] = {rule.strip() for rule in match.group(1).split(",")}
    return allowed


def scan_file(
    path: Path, rel: str, mode: _ScanMode
) -> tuple[list[Violation], list[Violation]]:
    """Audit one file; return (violations, reviewed exceptions)."""
    tree, parse_error = _parse_file(path, rel)
    if parse_error is not None or tree is None:
        return ([parse_error] if parse_error is not None else []), []

    import_table = _collect_import_table(tree)
    stores = _count_name_stores(tree)
    assignments = _single_assignments(tree, stores)
    consts = _collect_string_constants(assignments, import_table)
    followed_alias_values = _propagate_aliases(assignments, import_table)

    parents: dict[int, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[id(child)] = parent

    found: list[Violation] = []
    getattr_bases: set[int] = set()

    def add(rule: str, node: ast.AST, detail: str) -> None:
        found.append(
            Violation(
                rule=rule,
                file=rel,
                line=getattr(node, "lineno", 0),
                col=getattr(node, "col_offset", 0),
                detail=detail,
            )
        )

    def is_forbidden(module: str) -> bool:
        return module.split(".", 1)[0] in mode.forbidden

    def check_static_import(node: ast.AST, module: str, spelled: str) -> None:
        top = module.split(".", 1)[0]
        if top in mode.forbidden:
            add(mode.import_rule, node, f"{mode.import_detail} {spelled}")
        elif mode.native_rules and top in KERNEL_FORBIDDEN_NATIVE_MODULES:
            add(
                "native-load",
                node,
                f"forbidden native loader module {spelled}: the audit cannot name what it loads",
            )

    def check_dynamic_target(node: ast.AST, target: str | None, via: str) -> None:
        if target is None:
            add(
                "dynamic-import-unresolved",
                node,
                f"cannot resolve the module loaded by {via}: the name is not a string "
                "literal (or a relative name has no literal package)",
            )
            return
        if target == _OWN_PACKAGE:
            return
        top = target.split(".", 1)[0]
        if is_forbidden(target):
            if mode.native_rules:
                add(mode.dynamic_rule, node, f"forbidden dynamic import '{target}' via {via}")
            else:
                add(
                    mode.dynamic_rule,
                    node,
                    f"runner must not dynamically import kernel module '{target}'",
                )
        elif mode.native_rules and (
            top in KERNEL_FORBIDDEN_NATIVE_MODULES or top in ("ctypes", "nt")
        ):
            add(
                "native-load",
                node,
                f"native loader module '{target}' obtained via {via} cannot be audited",
            )
        elif top in ("importlib", "builtins", "runpy", "pkgutil", "zipimport"):
            add(
                "dynamic-import-unresolved",
                node,
                f"import machinery module '{target}' obtained via {via} cannot be audited",
            )

    def is_tracked_use(node: ast.AST) -> bool:
        """True when a watched object is used in a way the audit follows."""
        parent = parents.get(id(node))
        if isinstance(parent, ast.Attribute) and parent.value is node:
            return True
        if isinstance(parent, ast.Subscript) and parent.value is node:
            return True
        if id(node) in followed_alias_values or id(node) in getattr_bases:
            return True
        return False

    def check_reference(node: ast.AST, resolved: str) -> None:
        """Rules for a resolved Name or Attribute reference."""
        parts = resolved.split(".")
        if mode.native_rules and resolved in NATIVE_LOAD_CALLS:
            add("native-load", node, f"forbidden native library loader '{resolved}'")
            return
        if (
            mode.native_rules
            and len(parts) == 3
            and f"{parts[0]}.{parts[1]}" in NATIVE_LOADER_OBJECTS
            and parts[2] != "LoadLibrary"
        ):
            add("native-load", node, f"forbidden native library attribute load '{resolved}'")
            return
        if resolved in DYNAMIC_LOADER_REFERENCES or resolved.startswith(
            DYNAMIC_LOADER_MODULE_PREFIXES
        ):
            add(
                "dynamic-loader",
                node,
                f"loader machinery '{resolved}' can load a module the audit cannot name",
            )
            return
        if len(parts) >= 2 and parts[-1] in REFLECTION_ATTRIBUTES:
            owner = ".".join(parts[:-1])
            native_owner = (
                owner in NATIVE_WATCHED_MODULES or owner in NATIVE_LOADER_OBJECTS or owner == "os"
            )
            if mode.native_rules and native_owner:
                add("native-load", node, f"'{resolved}' hides the attribute from the audit")
                return
            if owner in IMPORT_WATCHED_MODULES or owner == "sys":
                add(
                    "dynamic-import-unresolved",
                    node,
                    f"'{resolved}' hides the attribute from the audit",
                )
                return
        if resolved in NAME_IMPORT_CALLS:
            parent = parents.get(id(node))
            called = isinstance(parent, ast.Call) and parent.func is node
            if not called and id(node) not in followed_alias_values:
                add(
                    "dynamic-import-unresolved",
                    node,
                    f"import function '{resolved}' is used as a value: "
                    "the audit cannot follow what it imports",
                )
            return
        if is_tracked_use(node):
            return
        if mode.native_rules and (
            resolved in NATIVE_WATCHED_MODULES or resolved in NATIVE_LOADER_OBJECTS
        ):
            add(
                "native-load",
                node,
                f"'{resolved}' is used as a value (not as an attribute base): "
                "the audit cannot follow what it loads",
            )
        elif resolved in IMPORT_WATCHED_MODULES:
            add(
                "dynamic-import-unresolved",
                node,
                f"'{resolved}' is used as a value (not as an attribute base): "
                "the audit cannot follow what it imports",
            )

    # getattr() on a watched object: found first, so the base is not reported twice.
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and "getattr" not in import_table
            and node.args
        ):
            base = _resolve_dotted_name(node.args[0], import_table)
            if base is None or base not in GETATTR_WATCHED_MODULES:
                continue
            native = base in NATIVE_WATCHED_MODULES or base in NATIVE_LOADER_OBJECTS or base == "os"
            if native and not mode.native_rules:
                continue
            getattr_bases.add(id(node.args[0]))
            attr = _fold_str(node.args[1], consts) if len(node.args) > 1 else None
            if base in ("os", "sys") and attr is not None:
                # A literal attribute of os/sys is as visible as ``os.<attr>``.
                qualified = f"{base}.{attr}"
                if qualified == "sys.modules":
                    add(
                        "dynamic-import-unresolved",
                        node,
                        "getattr(sys, 'modules') hides module lookups from the audit",
                    )
                else:
                    check_reference(node, qualified)
                continue
            add(
                "native-load" if native else "dynamic-import-unresolved",
                node,
                f"getattr() on '{base}' hides the attribute from the audit",
            )

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                check_static_import(node, alias.name, f"'{alias.name}'")
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module is not None:
                check_static_import(node, node.module, f"from '{node.module}'")
        elif isinstance(node, ast.Call):
            resolved = _resolve_dotted_name(node.func, import_table)
            if resolved is None:
                continue
            if resolved in NAME_IMPORT_CALLS:
                check_dynamic_target(
                    node, _import_call_target(node, resolved, consts), resolved
                )
            elif resolved in DYNAMIC_CODE_CALLS:
                add(
                    "dynamic-code",
                    node,
                    f"{resolved.rsplit('.', 1)[1]}() runs code the audit cannot read",
                )
        elif isinstance(node, ast.Attribute):
            resolved = _resolve_dotted_name(node, import_table)
            if resolved is not None:
                check_reference(node, resolved)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id == "__builtins__" and "__builtins__" not in import_table:
                add(
                    "dynamic-loader",
                    node,
                    "'__builtins__' gives access to __import__ outside the audit",
                )
                continue
            resolved = import_table.get(node.id)
            if resolved is not None:
                check_reference(node, resolved)
        elif isinstance(node, ast.Subscript):
            resolved = _resolve_dotted_name(node.value, import_table)
            if resolved is None:
                continue
            if mode.native_rules and resolved in NATIVE_LOADER_OBJECTS:
                add(
                    "native-load",
                    node,
                    f"forbidden native library subscript load '{resolved}[...]'",
                )
            elif resolved == "sys.modules" and isinstance(node.ctx, ast.Load):
                key = node.slice
                if isinstance(key, ast.Name) and key.id == "__name__":
                    continue
                check_dynamic_target(node, _fold_str(key, consts), "sys.modules[...]")

    allowed = _allowed_rules_by_line(path) if found else {}
    violations: list[Violation] = []
    reviewed: list[Violation] = []
    for violation in found:
        if violation.rule in SUPPRESSIBLE_RULES and violation.rule in allowed.get(
            violation.line, ()
        ):
            reviewed.append(violation)
        else:
            violations.append(violation)
    return _sort_violations(violations), _sort_violations(reviewed)


def scan_kernel_file(path: Path, rel: str) -> list[Violation]:
    """Audit a single kernel source file for rule (a) violations."""
    return scan_file(path, rel, _KERNEL_MODE)[0]


def scan_runner_file(path: Path, rel: str) -> list[Violation]:
    """Audit a single runner source file for rule (b) violations."""
    return scan_file(path, rel, _RUNNER_MODE)[0]


def _resolve_subpath(repo_root: Path, rel_or_abs: str) -> Path:
    """Resolve a configured subdirectory against ``repo_root``."""
    candidate = Path(rel_or_abs)
    return candidate if candidate.is_absolute() else repo_root / candidate


def _to_repo_rel(path: Path, repo_root: Path) -> str:
    """Format ``path`` relative to ``repo_root`` with forward slashes."""
    try:
        return path.relative_to(repo_root).as_posix()
    except ValueError:
        return Path(os.path.relpath(path, repo_root)).as_posix()


def scan_tree_detailed(
    repo_root: Path,
    kernel_dir: str = "python/emengine",
    runners_dir: str = "runners",
) -> ScanResult:
    """Scan kernel and runner source trees; a missing tree is a violation."""
    repo_root = repo_root.resolve()
    violations: list[Violation] = []
    reviewed: list[Violation] = []
    warnings: list[str] = []
    counts = {"kernel_files": 0, "runner_files": 0}

    for key, subdir, mode, missing_rule, label in (
        ("kernel_files", kernel_dir, _KERNEL_MODE, "kernel-missing", "kernel"),
        ("runner_files", runners_dir, _RUNNER_MODE, "runners-missing", "runners"),
    ):
        tree_path = _resolve_subpath(repo_root, subdir)
        tree_rel = _to_repo_rel(tree_path, repo_root)
        if not tree_path.is_dir():
            violations.append(
                Violation(
                    rule=missing_rule,
                    file=tree_rel,
                    line=0,
                    col=0,
                    detail=f"{label} directory not found: {tree_rel}",
                )
            )
            continue
        files = _iter_python_files(tree_path)
        counts[key] = len(files)
        if not files:
            warnings.append(
                f"no Python source files under {tree_rel}: the {label} import rule "
                "checked nothing"
            )
        for source_file in files:
            file_violations, file_reviewed = scan_file(
                source_file, _to_repo_rel(source_file, repo_root), mode
            )
            violations.extend(file_violations)
            reviewed.extend(file_reviewed)

    return ScanResult(
        violations=_sort_violations(violations),
        counts=counts,
        reviewed=_sort_violations(reviewed),
        warnings=warnings,
    )


def scan_tree(
    repo_root: Path,
    kernel_dir: str = "python/emengine",
    runners_dir: str = "runners",
) -> tuple[list[Violation], dict[str, int]]:
    """Scan kernel and runner source trees and return violations and file counts."""
    result = scan_tree_detailed(repo_root, kernel_dir, runners_dir)
    return result.violations, result.counts


def normalize_name(name: str) -> str:
    """Normalize a Python distribution name per PEP 503."""
    out: list[str] = []
    prev_dash = False
    for ch in name.strip().lower():
        if ch in "-_.":
            if not prev_dash:
                out.append("-")
                prev_dash = True
        else:
            out.append(ch)
            prev_dash = False
    return "".join(out)


# Licences confirmed by a person for distributions whose metadata and shipped
# licence file do not identify one. Key: PEP 503 normalized name. Keep each
# entry with the evidence that was read; an entry here is a reviewed exception.
REVIEWED_LICENSES: dict[str, str] = {}

LICENSE_FILE_SUFFIX = " (from the shipped licence file)"

# Opening words of well-known licence texts, checked in this order.
_LICENSE_TEXT_SIGNATURES: tuple[tuple[str, str], ...] = (
    ("gnu affero general public license", "AGPL"),
    ("gnu lesser general public license", "LGPL"),
    ("gnu library general public license", "LGPL"),
    ("gnu general public license", "GPL"),
    ("apache license", "Apache-2.0"),
    ("mozilla public license", "MPL-2.0"),
    ("mit license", "MIT"),
    ("permission is hereby granted, free of charge", "MIT"),
    ("redistribution and use in source and binary forms", "BSD"),
    ("isc license", "ISC"),
    ("this is free and unencumbered software released into the public domain", "Unlicense"),
)


def _license_from_text(text: str) -> str | None:
    """Identify a licence from the first part of a licence file, or None."""
    head = " ".join(text[:3000].lower().split())
    for signature, name in _LICENSE_TEXT_SIGNATURES:
        if signature in head:
            return name
    return None


def _license_from_files(dist: Any) -> str | None:
    """Read the licence files a distribution ships and identify the licence."""
    try:
        files = list(getattr(dist, "files", None) or [])
    except Exception:  # noqa: BLE001 - broken metadata must not crash the audit
        return None
    candidates = []
    for entry in files:
        parts = [part.lower() for part in Path(str(entry)).parts]
        if not parts or not parts[0].endswith(".dist-info"):
            continue
        leaf = parts[-1]
        if leaf.startswith(("license", "licence", "copying")):
            candidates.append(entry)
    for entry in sorted(candidates, key=str):
        try:
            text = entry.read_text(encoding="utf-8")
        except (OSError, UnicodeError, AttributeError):
            continue
        found = _license_from_text(text or "")
        if found is not None:
            return found + LICENSE_FILE_SUFFIX
    return None


def _extract_license(meta: Any, dist: Any = None) -> str:
    """Extract a concise license string from distribution metadata."""
    expr = meta.get("License-Expression")
    if isinstance(expr, str) and expr.strip():
        return expr.strip()

    classifiers = meta.get_all("Classifier") if hasattr(meta, "get_all") else None
    if classifiers:
        lic_classifiers = [
            c[len("License :: ") :].strip()
            for c in classifiers
            if isinstance(c, str) and c.startswith("License :: ")
        ]
        lic_classifiers = [c for c in lic_classifiers if c]
        if lic_classifiers:
            return "; ".join(lic_classifiers)

    lic_header = meta.get("License")
    if isinstance(lic_header, str):
        for line in lic_header.splitlines():
            stripped = line.strip()
            if stripped:
                return stripped[:120]

    if dist is not None:
        from_files = _license_from_files(dist)
        if from_files is not None:
            return from_files

    return "UNKNOWN"


def collect_inventory(
    distributions: Iterable[Any] | None = None,
) -> list[DistInfo]:
    """Collect and sort installed distribution metadata."""
    if distributions is None:
        distributions = importlib.metadata.distributions()

    inventory: list[DistInfo] = []
    for dist in distributions:
        meta = dist.metadata
        name = meta.get("Name") if meta is not None else None
        if not name:
            name = getattr(dist, "name", None)
        if not name:
            continue

        version = getattr(dist, "version", None)
        if version is None and meta is not None:
            version = meta.get("Version", "")
        version_str = str(version or "")

        license_str = _extract_license(meta, dist) if meta is not None else "UNKNOWN"

        raw_requires = getattr(dist, "requires", None)
        if raw_requires is None and meta is not None and hasattr(meta, "get_all"):
            raw_requires = meta.get_all("Requires-Dist")
        requires = [str(r) for r in (raw_requires or [])]

        inventory.append(
            DistInfo(
                name=str(name),
                version=version_str,
                license=license_str,
                requires=requires,
            )
        )

    inventory.sort(key=lambda d: (normalize_name(d.name), d.version))
    return inventory


def _parse_requirement(
    req_line: str, active_extras: frozenset[str] = frozenset()
) -> tuple[str, frozenset[str]] | None:
    """Parse one ``Requires-Dist`` line into (name, requested extras).

    Returns None when the requirement is gated on an extra that is not in
    ``active_extras`` (optional extras are not runtime dependencies unless a
    dependant asks for them, e.g. ``pkg[extra]``). Other markers are ignored,
    i.e. the requirement is treated as required.
    """
    spec_part, _, marker_part = req_line.partition(";")
    marker = marker_part.lower()
    if "extra" in marker:
        gates = {normalize_name(m) for m in _EXTRA_MARKER_RE.findall(marker)}
        if not gates & active_extras:
            return None

    text = spec_part.lstrip()
    end = 0
    while end < len(text) and (text[end].isalnum() or text[end] in "._-"):
        end += 1
    name = text[:end]
    if not name:
        return None

    extras: set[str] = set()
    rest = text[end:].lstrip()
    if rest.startswith("[") and "]" in rest:
        for item in rest[1 : rest.index("]")].split(","):
            if item.strip():
                extras.add(normalize_name(item))
    return name, frozenset(extras)


def _has_environment_marker(req_line: str) -> bool:
    """True when a requirement carries a marker other than ``extra == ...``.

    Such a requirement may be excluded on this platform or Python version, so
    its absence does not show that the install is incomplete.
    """
    _, _, marker_part = req_line.partition(";")
    remainder = _EXTRA_MARKER_RE.sub(" ", marker_part)
    return any(ch.isalnum() for ch in remainder.replace(" and ", " ").replace(" or ", " "))


def _parse_requirement_name(req_line: str) -> str | None:
    """Extract requirement package name, returning None for extra-gated deps."""
    parsed = _parse_requirement(req_line)
    return parsed[0] if parsed is not None else None


def _split_spdx_or_alternatives(license_text: str) -> list[str]:
    """Split an SPDX expression on the upper-case ``OR`` operator.

    Only the SPDX operator (upper case, surrounded by white space) separates
    alternatives. A lower-case "or" is English prose ("GPLv2 or (at your
    option) any later version", "GNU Library or Lesser General Public
    License") and never offers a choice of licence here: reading it as a choice
    would let a GPL licence pass as "GPL or something else".
    """
    parts: list[str] = []
    current: list[str] = []
    i = 0
    n = len(license_text)

    while i < n:
        if (
            i > 0
            and i + 3 <= n - 1
            and license_text[i - 1].isspace()
            and license_text[i : i + 2] == "OR"
            and license_text[i + 2].isspace()
        ):
            parts.append("".join(current))
            current = []
            i += 3
            continue

        current.append(license_text[i])
        i += 1

    parts.append("".join(current))
    cleaned = [p.replace("(", "").replace(")", "").strip() for p in parts]
    return [p for p in cleaned if p]


def _clause_is_gpl_family(clause: str) -> bool:
    """Return True if a single non-OR license clause is GPL/AGPL (not LGPL)."""
    lowered = clause.lower()
    for token in (
        "library or lesser general public license",
        "lesser general public license",
        "library general public license",
        "lgpl",
    ):
        lowered = lowered.replace(token, " ")
    return "gpl" in lowered or "general public license" in lowered or "affero" in lowered


def is_gpl_family(license_text: str) -> bool:
    """Return True when ``license_text`` obligates GPL or AGPL (excluding LGPL)."""
    alternatives = _split_spdx_or_alternatives(license_text)
    if not alternatives:
        return False
    return all(_clause_is_gpl_family(alt) for alt in alternatives)


# Words that identify a licence this audit accepts for a kernel dependency
# (permissive or weak copyleft). A licence text with none of them, and that is
# not GPL-family, is "unknown" and fails the gate until a person reviews it.
_RECOGNISED_LICENSE_TOKENS: tuple[str, ...] = (
    "mit",
    "bsd",
    "apache",
    "isc",
    "psf",
    "python software foundation",
    "mpl",
    "mozilla public",
    "zlib",
    "unlicense",
    "public domain",
    "cc0",
    "lgpl",
    "lesser general public",
    "library general public",
    "hpnd",
    "historical permission",
    "boost software",
    "bsl-1.0",
    "zpl",
    "zope public",
    "artistic",
    "eclipse public",
    "epl-",
    "wtfpl",
    "openssl",
    "curl",
    "unicode",
)
_LICENSE_WORD_RE = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")


def _clause_is_recognised(clause: str) -> bool:
    lowered = clause.lower()
    words = set(_LICENSE_WORD_RE.findall(lowered))
    pieces = {piece for word in words for piece in re.split(r"[-.]", word)}
    for token in _RECOGNISED_LICENSE_TOKENS:
        if " " in token or token.endswith("-"):
            if token in lowered:
                return True
        elif token in words or token in pieces:
            return True
    return False


def classify_license(license_text: str) -> str:
    """Classify a licence string as ``"gpl"``, ``"ok"`` or ``"unknown"``.

    ``"gpl"``: every alternative is GPL/AGPL. ``"ok"``: at least one alternative
    is a recognised non-GPL licence. ``"unknown"``: empty, ``UNKNOWN``, or text
    the audit does not recognise (for example "see LICENSE file").
    """
    alternatives = _split_spdx_or_alternatives(license_text)
    if not alternatives or license_text.strip().upper() == "UNKNOWN":
        return "unknown"
    if all(_clause_is_gpl_family(alt) for alt in alternatives):
        return "gpl"
    for alt in alternatives:
        if not _clause_is_gpl_family(alt) and _clause_is_recognised(alt):
            return "ok"
    return "unknown"


def check_licenses(
    inventory: list[DistInfo],
    root: str = "emengine",
) -> LicenseResult:
    """Compute runtime closure of ``root`` and flag GPL/AGPL dependencies.

    The result also lists closure members whose licence is unknown and
    unconditional requirements that are not installed; ``license_gate_violations``
    turns those (and a missing root) into violations.
    """
    by_norm: dict[str, DistInfo] = {}
    for dist in inventory:
        by_norm.setdefault(normalize_name(dist.name), dist)

    root_norm = normalize_name(root)
    root_dist = by_norm.get(root_norm)
    if root_dist is None:
        return LicenseResult(
            violations=[],
            closure=[],
            missing=[],
            root_installed=False,
        )

    closure_dists: list[DistInfo] = [root_dist]
    chains: dict[str, list[str]] = {root_norm: [root_dist.name]}
    extras_seen: dict[str, frozenset[str]] = {root_norm: frozenset()}
    missing_set: set[str] = set()
    missing_unconditional: dict[str, str] = {}
    queue: deque[str] = deque([root_norm])

    while queue:
        curr_norm = queue.popleft()
        curr_dist = by_norm[curr_norm]
        for req_line in curr_dist.requires:
            parsed = _parse_requirement(req_line, extras_seen[curr_norm])
            if parsed is None:
                continue
            req_name, req_extras = parsed
            req_norm = normalize_name(req_name)
            dep_dist = by_norm.get(req_norm)
            if dep_dist is None:
                missing_set.add(req_name)
                if not _has_environment_marker(req_line):
                    missing_unconditional.setdefault(
                        req_name, " -> ".join([*chains[curr_norm], req_name])
                    )
                continue
            if req_norm not in extras_seen:
                extras_seen[req_norm] = req_extras
                chains[req_norm] = [*chains[curr_norm], dep_dist.name]
                closure_dists.append(dep_dist)
                queue.append(req_norm)
            elif not req_extras <= extras_seen[req_norm]:
                # Newly requested extras can pull in more requirements.
                extras_seen[req_norm] = extras_seen[req_norm] | req_extras
                queue.append(req_norm)

    violations: list[Violation] = []
    unknown: list[str] = []
    for dist in closure_dists:
        dist_norm = normalize_name(dist.name)
        if dist_norm == root_norm:
            continue
        effective = REVIEWED_LICENSES.get(dist_norm, dist.license)
        verdict = classify_license(effective)
        if verdict == "gpl" or is_gpl_family(effective):
            chain_str = " -> ".join(chains[dist_norm])
            violations.append(
                Violation(
                    rule="gpl-dependency",
                    file="",
                    line=0,
                    col=0,
                    detail=(
                        f"{dist.name} ({dist.version}, {dist.license}) "
                        f"via {chain_str}"
                    ),
                )
            )
        elif verdict == "unknown":
            unknown.append(
                f"{dist.name} ({dist.version}, {dist.license or 'no licence text'}) "
                f"via {' -> '.join(chains[dist_norm])}"
            )

    closure_names = [
        d.name for d in sorted(closure_dists, key=lambda d: normalize_name(d.name))
    ]
    missing_names = sorted(missing_set, key=normalize_name)
    return LicenseResult(
        violations=_sort_violations(violations),
        closure=closure_names,
        missing=missing_names,
        root_installed=True,
        unknown=sorted(unknown, key=str.lower),
        missing_unconditional=[
            missing_unconditional[name]
            for name in sorted(missing_unconditional, key=normalize_name)
        ],
    )


def license_gate_violations(result: LicenseResult, root: str) -> list[Violation]:
    """Fail-closed checks on top of ``check_licenses``.

    A licence gate that could not look at the closure must not pass: the root
    distribution has to be installed, every closure member needs a recognised
    (or reviewed) licence, and every unconditional requirement has to be
    installed so that its licence was read.
    """
    violations: list[Violation] = []
    if not result.root_installed:
        violations.append(
            Violation(
                rule="license-root-missing",
                file="",
                line=0,
                col=0,
                detail=(
                    f"distribution '{root}' is not installed; the dependency license "
                    "closure was not checked (install it, or pass --no-license-check)"
                ),
            )
        )
        return violations
    for entry in result.unknown:
        violations.append(
            Violation(
                rule="license-unknown",
                file="",
                line=0,
                col=0,
                detail=(
                    f"{entry}: licence not recognised; review it and record it in "
                    "REVIEWED_LICENSES"
                ),
            )
        )
    for chain in result.missing_unconditional:
        violations.append(
            Violation(
                rule="license-missing-requirement",
                file="",
                line=0,
                col=0,
                detail=f"required distribution is not installed, licence unchecked: {chain}",
            )
        )
    return _sort_violations(violations)


def _format_violation_line(v: Violation) -> str:
    """Format one violation in standard compiler-diagnostic style."""
    return _ascii_safe(f"{v.file}:{v.line}:{v.col}: [{v.rule}] {v.detail}")


def _violation_dict(v: Violation) -> dict[str, Any]:
    return {"col": v.col, "detail": v.detail, "file": v.file, "line": v.line, "rule": v.rule}


def _build_json_payload(
    violations: list[Violation],
    counts: dict[str, int],
    root: str,
    license_checked: bool,
    inventory: list[DistInfo],
    license_result: LicenseResult,
    reviewed: list[Violation] | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    """Assemble the deterministic JSON report object."""
    closure_norms = {normalize_name(name) for name in license_result.closure}
    return {
        "license": {
            "checked": license_checked,
            "closure": license_result.closure,
            "inventory": [
                {
                    "in_closure": normalize_name(d.name) in closure_norms,
                    "license": d.license,
                    "name": d.name,
                    "version": d.version,
                }
                for d in inventory
            ],
            "missing": license_result.missing,
            "missing_unconditional": license_result.missing_unconditional,
            "root": root,
            "root_installed": license_result.root_installed,
            "unknown": license_result.unknown,
        },
        "result": "fail" if violations else "pass",
        "reviewed_exceptions": [_violation_dict(v) for v in (reviewed or [])],
        "scanned": {
            "kernel_files": counts["kernel_files"],
            "runner_files": counts["runner_files"],
        },
        "violations": [_violation_dict(v) for v in violations],
        "warnings": list(warnings or []),
    }


def _print_human_report(
    import_violations: list[Violation],
    counts: dict[str, int],
    root: str,
    license_checked: bool,
    inventory: list[DistInfo],
    license_result: LicenseResult,
    all_violations: list[Violation],
    reviewed: list[Violation] | None = None,
    warnings: list[str] | None = None,
    license_violations: list[Violation] | None = None,
) -> None:
    """Print the ASCII-safe human-readable isolation and license report."""
    print("EMEngine Isolation & License Audit")
    print("=" * 34)
    print("Import isolation")
    print(
        f"  Scanned: {counts['kernel_files']} kernel file(s), "
        f"{counts['runner_files']} runner file(s)"
    )
    for warning in warnings or []:
        print(_ascii_safe(f"  WARNING: {warning}"))
    if import_violations:
        for v in import_violations:
            print(_format_violation_line(v))
    else:
        print("  No import isolation violations.")
    if reviewed:
        print(f"  Reviewed exceptions (isolation-audit: allow): {len(reviewed)}")
        for v in reviewed:
            print("    " + _format_violation_line(v))

    print()
    print("Wheel-license inventory")
    if not license_checked:
        print("  Skipped (--no-license-check)")
    else:
        closure_norms = {normalize_name(name) for name in license_result.closure}
        if inventory:
            max_name = max(len(d.name) for d in inventory)
            max_ver = max(len(d.version) for d in inventory)
            for d in inventory:
                marker = "*" if normalize_name(d.name) in closure_norms else " "
                line = (
                    f"  {marker} {_ascii_safe(d.name):<{max_name}}  "
                    f"{_ascii_safe(d.version):<{max_ver}}  "
                    f"{_ascii_safe(d.license)}"
                )
                print(line)
        else:
            print("  No installed distributions found.")
        if license_result.missing:
            print(
                "  Requirements not installed (excluded by an environment marker "
                "unless reported below): "
                + _ascii_safe(", ".join(license_result.missing))
            )
        for v in license_violations if license_violations is not None else license_result.violations:
            print(_format_violation_line(v))

    print()
    if all_violations:
        print(f"RESULT: FAIL ({len(all_violations)} violation(s))")
    else:
        print("RESULT: PASS")


def _build_arg_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    default_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(
        description="Audit EMEngine import isolation and dependency licenses."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=default_root,
        help="Repository root directory (default: derived from script path).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print a single sorted JSON document to stdout.",
    )
    parser.add_argument(
        "--kernel-dir",
        default="python/emengine",
        help="Kernel package directory relative to --repo-root.",
    )
    parser.add_argument(
        "--runners-dir",
        default="runners",
        help="Runners directory relative to --repo-root.",
    )
    parser.add_argument(
        "--distribution",
        default="emengine",
        help="Root distribution name for license closure check.",
    )
    parser.add_argument(
        "--no-license-check",
        action="store_true",
        help="Skip wheel-license inventory and dependency closure check.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point; returns 0 when clean, 1 on violations."""
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    scan = scan_tree_detailed(
        repo_root=args.repo_root,
        kernel_dir=args.kernel_dir,
        runners_dir=args.runners_dir,
    )
    import_violations, counts = scan.violations, scan.counts

    if args.no_license_check:
        inventory: list[DistInfo] = []
        license_result = LicenseResult(
            violations=[],
            closure=[],
            missing=[],
            root_installed=False,
        )
        license_checked = False
        license_violations: list[Violation] = []
    else:
        inventory = collect_inventory()
        license_result = check_licenses(inventory, root=args.distribution)
        license_checked = True
        license_violations = _sort_violations(
            [
                *license_result.violations,
                *license_gate_violations(license_result, args.distribution),
            ]
        )

    all_violations = _sort_violations([*import_violations, *license_violations])

    if args.json:
        payload = _build_json_payload(
            violations=all_violations,
            counts=counts,
            root=args.distribution,
            license_checked=license_checked,
            inventory=inventory,
            license_result=license_result,
            reviewed=scan.reviewed,
            warnings=scan.warnings,
        )
        print(json.dumps(payload, sort_keys=True, indent=2))
    else:
        _print_human_report(
            import_violations=import_violations,
            counts=counts,
            root=args.distribution,
            license_checked=license_checked,
            inventory=inventory,
            license_result=license_result,
            all_violations=all_violations,
            reviewed=scan.reviewed,
            warnings=scan.warnings,
            license_violations=license_violations,
        )

    return 1 if all_violations else 0


if __name__ == "__main__":
    sys.exit(main())
