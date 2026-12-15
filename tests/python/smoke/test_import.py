"""Smoke tests for the emengine package installation and import hygiene."""

from __future__ import annotations

import importlib.metadata
import json
import re
import subprocess
import sys
from collections.abc import Iterable

FORBIDDEN_SOLVER_MODULES: tuple[str, ...] = (
    "emerge",
    "gmsh",
    "openems",
    "CSXCAD",
    "nec2c",
    "palace",
)

EXPECTED_PINNED_RUNTIME_DEPS: tuple[str, ...] = (
    "pydantic",
    "pygls",
    "build123d",
    "cryptography",
    "pygltflib",
    "jsonschema",
)

_PIN_PATTERN: re.Pattern[str] = re.compile(r"^([A-Za-z0-9_.-]+)\s*==\s*([^;\s]+)")


def _assert_no_solver_modules(module_names: Iterable[str]) -> None:
    """Assert that none of the loaded module names belong to forbidden solvers."""
    lowered_modules: list[str] = [name.lower() for name in module_names]
    for solver in FORBIDDEN_SOLVER_MODULES:
        solver_lower = solver.lower()
        prefix = f"{solver_lower}."
        for loaded in lowered_modules:
            assert loaded != solver_lower and not loaded.startswith(prefix), (
                f"Forbidden solver module {solver!r} imported as {loaded!r}"
            )


def _parse_pinned_runtime_dependencies(requires: Iterable[str] | None) -> dict[str, str]:
    """Return a mapping of normalized package name to exact '==' version."""
    assert requires is not None, "Distribution metadata has no Requires-Dist entries"
    pinned: dict[str, str] = {}
    for requirement in requires:
        stripped = requirement.strip()
        if ";" in stripped and "extra" in stripped.split(";", 1)[1]:
            continue
        match = _PIN_PATTERN.match(stripped)
        if match is not None:
            pkg_name = match.group(1).lower()
            pkg_version = match.group(2)
            pinned[pkg_name] = pkg_version
    return pinned


def test_import_and_version() -> None:
    """Verify emengine imports and exposes a valid version matching metadata."""
    import emengine

    assert isinstance(emengine.__version__, str)
    assert emengine.__version__ != ""
    assert re.match(r"^\d+\.\d+\.\d+", emengine.__version__) is not None
    assert emengine.__version__ == importlib.metadata.version("emengine")


def test_schema_version() -> None:
    """Verify the frozen wire/schema version constant."""
    import emengine

    assert emengine.SCHEMA_VERSION == "1.0.1"


def test_no_solver_imports() -> None:
    """Verify importing emengine does not load any solver module."""
    import emengine  # noqa: F401

    _assert_no_solver_modules(sys.modules.keys())

    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import emengine, json, sys; print(json.dumps(sorted(sys.modules)))",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess_modules: list[str] = json.loads(proc.stdout)
    _assert_no_solver_modules(subprocess_modules)


def test_metadata_scripts_and_python_version() -> None:
    """Verify console_scripts entry points and Requires-Python metadata."""
    console_scripts = {
        ep.name: ep.value
        for ep in importlib.metadata.entry_points(group="console_scripts")
    }
    assert console_scripts.get("emengine") == "emengine.cli.main:main"
    assert console_scripts.get("emengine-mcp") == "emengine.mcp.server:main"

    requires_python = importlib.metadata.metadata("emengine")["Requires-Python"]
    assert requires_python is not None
    specifiers = {part.strip() for part in requires_python.split(",") if part.strip()}
    assert specifiers == {">=3.12", "<3.13"}
    assert sys.version_info[:2] == (3, 12)


def test_pinned_runtime_dependencies() -> None:
    """Verify all required runtime dependencies are declared with exact == pins."""
    pinned = _parse_pinned_runtime_dependencies(importlib.metadata.requires("emengine"))
    for dep in EXPECTED_PINNED_RUNTIME_DEPS:
        assert dep in pinned, f"Expected exact '==' pin for runtime dependency {dep!r}"
        assert pinned[dep] != ""
    assert pinned["pydantic"].startswith("2.")
