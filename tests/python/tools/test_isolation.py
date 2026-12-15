"""Tests for tools/ci/check_isolation.py."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from types import ModuleType

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT_PATH = REPO_ROOT / "tools" / "ci" / "check_isolation.py"


def _load_isolation_module() -> ModuleType:
    """Load check_isolation.py by file path with sys.modules registration."""
    module_name = "check_isolation_under_test"
    spec = importlib.util.spec_from_file_location(module_name, SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


ISO = _load_isolation_module()


def _write_tree(
    root: Path,
    kernel_files: dict[str, str] | None = None,
    runner_files: dict[str, str] | None = None,
) -> Path:
    """Create a temporary kernel/runner directory tree for isolation tests."""
    kernel_dir = root / "python" / "emengine"
    kernel_dir.mkdir(parents=True, exist_ok=True)
    for rel, content in (kernel_files or {}).items():
        target = kernel_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    runners_dir = root / "runners"
    runners_dir.mkdir(parents=True, exist_ok=True)
    for rel, content in (runner_files or {}).items():
        target = runners_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    return root


def _run_cli(
    repo_root: Path,
    *extra_args: str,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Invoke check_isolation.py as a real subprocess."""
    cmd = [sys.executable, str(SCRIPT_PATH), "--repo-root", str(repo_root), *extra_args]
    return subprocess.run(
        cmd,
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )


def _with_header(body: str) -> str:
    """Wrap code after a docstring and blank lines so offenses are not on line 1."""
    return f'"""Module docstring."""\n\n\n{body}\n'


@pytest.mark.parametrize(
    ("body", "expected_rule", "expected_line"),
    [
        ("import emerge", "import-statement", 4),
        ("import gmsh", "import-statement", 4),
        ("import openems", "import-statement", 4),
        ("import openEMS", "import-statement", 4),
        ("import CSXCAD", "import-statement", 4),
        ("import nec2c", "import-statement", 4),
        ("import PyNEC", "import-statement", 4),
        ("import palace", "import-statement", 4),
        ("import gmsh.model as m", "import-statement", 4),
        ("from openEMS.physical_types import C0", "import-statement", 4),
        ("def helper():\n    import gmsh", "import-statement", 5),
        ("try:\n    import emerge\nexcept ImportError:\n    pass", "import-statement", 5),
        (
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import palace",
            "import-statement",
            6,
        ),
        (
            'import importlib\nimportlib.import_module("gmsh")',
            "dynamic-import",
            5,
        ),
        (
            'from importlib import import_module\nimport_module("nec2c")',
            "dynamic-import",
            5,
        ),
        (
            'import importlib as il\nil.import_module("palace.x")',
            "dynamic-import",
            5,
        ),
        ('__import__("emerge")', "dynamic-import", 4),
        (
            'import builtins\nbuiltins.__import__("openEMS")',
            "dynamic-import",
            5,
        ),
        (
            'from importlib import import_module\nimport_module(name="gmsh")',
            "dynamic-import",
            5,
        ),
        ('import ctypes\nctypes.CDLL("libgmsh.so")', "native-load", 5),
        ('import ctypes\nctypes.WinDLL("x.dll")', "native-load", 5),
        ('from ctypes import CDLL\nCDLL("x.so")', "native-load", 5),
        ('import ctypes as ct\nct.CDLL("x.so")', "native-load", 5),
        ('import ctypes\nctypes.cdll.LoadLibrary("x")', "native-load", 5),
        ('from ctypes import cdll\ncdll.LoadLibrary("x")', "native-load", 5),
        ("import ctypes\n_ = ctypes.windll.kernel32", "native-load", 5),
        (
            'import ctypes.util\nctypes.util.find_library("gmsh")',
            "native-load",
            5,
        ),
        (
            'from ctypes.util import find_library\nfind_library("gmsh")',
            "native-load",
            5,
        ),
        ('import os\nos.add_dll_directory("C:/x")', "native-load", 5),
        ('from os import add_dll_directory\nadd_dll_directory("C:/x")', "native-load", 5),
        ('import ctypes\n_ = ctypes.cdll["libgmsh.so"]', "native-load", 5),
    ],
)
def test_kernel_violations(
    tmp_path: Path,
    body: str,
    expected_rule: str,
    expected_line: int,
) -> None:
    _write_tree(tmp_path, kernel_files={"bad_mod.py": _with_header(body)})
    proc = _run_cli(tmp_path, "--json", "--no-license-check")
    assert proc.returncode == 1
    data = json.loads(proc.stdout)
    assert data["result"] == "fail"
    assert len(data["violations"]) == 1
    violation = data["violations"][0]
    assert violation["rule"] == expected_rule
    assert violation["file"] == "python/emengine/bad_mod.py"
    assert violation["line"] == expected_line


@pytest.mark.parametrize(
    ("body", "expected_line"),
    [
        ("import emengine", 4),
        ("import emengine.schema.models", 4),
        ("from emengine import schema", 4),
        ("from emengine.schema.models import SolverConfig", 4),
        ('import importlib\nimportlib.import_module("emengine.rpc")', 5),
        ('__import__("emengine")', 4),
    ],
)
def test_runner_violations(
    tmp_path: Path,
    body: str,
    expected_line: int,
) -> None:
    rel = "emengine-runner-gmsh/src/emengine_runner_gmsh/main.py"
    _write_tree(tmp_path, runner_files={rel: _with_header(body)})
    proc = _run_cli(tmp_path, "--json", "--no-license-check")
    assert proc.returncode == 1
    data = json.loads(proc.stdout)
    assert data["result"] == "fail"
    assert len(data["violations"]) == 1
    violation = data["violations"][0]
    assert violation["rule"] == "runner-imports-kernel"
    assert violation["file"] == f"runners/{rel}"
    assert violation["line"] == expected_line


def test_allowed_near_misses(tmp_path: Path) -> None:
    kernel_code = _with_header(
        "\n".join(
            [
                "import ctypes",
                "import importlib",
                "import emergency",
                "import gmsh_helpers",
                "from palaces import x",
                "import openems_notes",
                "from . import gmsh",
                "from .gmsh import x as rel_x",
                'NOTE = "we call gmsh and openEMS in a runner"',
                "# import gmsh; ctypes.CDLL('bad')",
                "gmsh = 1",
                "_c_size = ctypes.sizeof(ctypes.c_int)",
                'json_mod = importlib.import_module("json")',
                "variable = 'json'",
                "dyn_mod = importlib.import_module(variable)",
                "class RunnerProxy:",
                "    def run_it(self):",
                "        return self.palace.run()",
            ]
        )
    )
    runner_code = _with_header(
        "\n".join(
            [
                "import ctypes",
                "import gmsh",
                "import runner_harness",
                "import emengine_runner_gmsh",
                "import emengine_runner_openems.cli",
                "from emengine_runner_nec2c import main",
                'DOC_TEXT = "import emengine"',
                'lib = ctypes.CDLL("libgmsh.so")',
            ]
        )
    )
    _write_tree(
        tmp_path,
        kernel_files={
            "safe.py": kernel_code,
            "emengine_runner_gmsh.py": _with_header("VALUE = 42"),
            "gmsh.py": _with_header("VALUE = 99"),
        },
        runner_files={
            "emengine-runner-gmsh/src/emengine_runner_gmsh/main.py": runner_code,
        },
    )
    proc = _run_cli(tmp_path, "--json", "--no-license-check")
    assert proc.returncode == 0
    data = json.loads(proc.stdout)
    assert data["result"] == "pass"
    assert data["violations"] == []
    assert data["scanned"]["kernel_files"] == 3
    assert data["scanned"]["runner_files"] == 1


def test_syntax_error_is_unparseable_violation(tmp_path: Path) -> None:
    bad_source = _with_header("def broken(:\n    pass")
    _write_tree(tmp_path, kernel_files={"broken.py": bad_source})
    proc = _run_cli(tmp_path, "--json", "--no-license-check")
    assert proc.returncode == 1
    data = json.loads(proc.stdout)
    assert len(data["violations"]) == 1
    v = data["violations"][0]
    assert v["rule"] == "unparseable"
    assert v["file"] == "python/emengine/broken.py"
    assert v["line"] == 4


def test_nested_subpackages_scanned_and_excluded_dirs_skipped(tmp_path: Path) -> None:
    _write_tree(
        tmp_path,
        kernel_files={
            "a/b/c/deep_bad.py": _with_header("import gmsh"),
            "__pycache__/cached_bad.py": _with_header("import gmsh"),
            ".venv/lib/site.py": _with_header("import emerge"),
            "pkg.egg-info/ignored.py": _with_header("import palace"),
        },
        runner_files={
            "emengine-runner-nec2c/.venv/ignored.py": _with_header("import emengine"),
        },
    )
    proc = _run_cli(tmp_path, "--json", "--no-license-check")
    assert proc.returncode == 1
    data = json.loads(proc.stdout)
    assert data["scanned"]["kernel_files"] == 1
    assert data["scanned"]["runner_files"] == 0
    assert len(data["violations"]) == 1
    assert data["violations"][0]["file"] == "python/emengine/a/b/c/deep_bad.py"
    assert data["violations"][0]["line"] == 4


def test_human_report_multiple_sorted_violations_and_clean(tmp_path: Path) -> None:
    _write_tree(
        tmp_path,
        kernel_files={
            "z_mod.py": _with_header("import palace"),
            "a_mod.py": _with_header("import emerge\nimport gmsh"),
        },
    )
    fail_proc = _run_cli(tmp_path, "--no-license-check")
    assert fail_proc.returncode == 1
    out = fail_proc.stdout
    expected_lines = [
        "python/emengine/a_mod.py:4:0: [import-statement]",
        "python/emengine/a_mod.py:5:0: [import-statement]",
        "python/emengine/z_mod.py:4:0: [import-statement]",
    ]
    positions = [out.index(line) for line in expected_lines]
    assert positions == sorted(positions)
    assert "RESULT: FAIL (3 violation(s))" in out

    clean_root = tmp_path / "clean_repo"
    _write_tree(clean_root, kernel_files={"ok.py": _with_header("X = 1")})
    pass_proc = _run_cli(clean_root, "--no-license-check")
    assert pass_proc.returncode == 0
    assert "RESULT: PASS" in pass_proc.stdout


def test_missing_kernel_dir_and_missing_runners_dir(tmp_path: Path) -> None:
    # 1R interim review (2026-12-14): a missing runners directory is a violation
    # too (it was silently accepted before), so both trees are reported.
    proc = _run_cli(tmp_path, "--json", "--no-license-check")
    assert proc.returncode == 1
    data = json.loads(proc.stdout)
    assert [v["rule"] for v in data["violations"]] == ["kernel-missing", "runners-missing"]
    assert data["scanned"]["kernel_files"] == 0
    assert data["scanned"]["runner_files"] == 0

    only_kernel = tmp_path / "only_kernel"
    (only_kernel / "python" / "emengine").mkdir(parents=True)
    (only_kernel / "python" / "emengine" / "mod.py").write_text("X = 1\n", encoding="utf-8")
    proc_missing = _run_cli(only_kernel, "--json", "--no-license-check")
    assert proc_missing.returncode == 1
    data_missing = json.loads(proc_missing.stdout)
    assert [v["rule"] for v in data_missing["violations"]] == ["runners-missing"]

    (only_kernel / "runners").mkdir()
    proc_ok = _run_cli(only_kernel, "--json", "--no-license-check")
    assert proc_ok.returncode == 0
    data_ok = json.loads(proc_ok.stdout)
    assert data_ok["scanned"]["kernel_files"] == 1
    assert data_ok["scanned"]["runner_files"] == 0


@pytest.mark.parametrize(
    ("license_text", "expected"),
    [
        ("GPL-3.0-or-later", True),
        ("GPLv2", True),
        ("GNU General Public License v3 (GPLv3)", True),
        ("AGPL-3.0-only", True),
        ("GNU Affero General Public License v3", True),
        ("OSI Approved :: GNU General Public License v2 or later (GPLv2+)", True),
        ("GNU General Public License v2 or later", True),
        ("X AND GPL-3.0", True),
        ("GPL-2.0-only OR AGPL-3.0-only", True),
        ("LGPL-2.1-or-later", False),
        ("GNU Lesser General Public License v3", False),
        ("GNU Library or Lesser General Public License (LGPL)", False),
        ("LGPLv3+", False),
        ("MIT", False),
        ("BSD-3-Clause", False),
        ("Apache-2.0", False),
        ("MPL-2.0", False),
        ("PSF-2.0", False),
        ("UNKNOWN", False),
        ("MIT OR GPL-2.0-only", False),
    ],
)
def test_is_gpl_family_truth_table(license_text: str, expected: bool) -> None:
    assert ISO.is_gpl_family(license_text) is expected


def test_check_licenses_direct_and_transitive_gpl() -> None:
    DistInfo = ISO.DistInfo
    inv = [
        DistInfo("emengine", "0.1.0", "AGPL-3.0-or-later", ["a>=1.0"]),
        DistInfo("a", "1.0.0", "MIT", ["b>=2.0"]),
        DistInfo("b", "2.0.0", "GPL-3.0-or-later", []),
    ]
    res = ISO.check_licenses(inv, root="emengine")
    assert res.root_installed is True
    assert len(res.violations) == 1
    v = res.violations[0]
    assert v.rule == "gpl-dependency"
    assert "b" in v.detail
    assert "2.0.0" in v.detail
    assert "GPL-3.0-or-later" in v.detail
    assert "emengine -> a -> b" in v.detail

    direct_inv = [
        DistInfo("emengine", "0.1.0", "AGPL-3.0-or-later", ["directgpl>=1"]),
        DistInfo("directgpl", "0.5.0", "GPL-2.0-only", []),
    ]
    direct_res = ISO.check_licenses(direct_inv, root="emengine")
    assert len(direct_res.violations) == 1
    assert direct_res.violations[0].rule == "gpl-dependency"
    assert "directgpl" in direct_res.violations[0].detail
    assert "emengine -> directgpl" in direct_res.violations[0].detail


def test_check_licenses_lgpl_unrelated_extra_normalization_and_missing_root() -> None:
    DistInfo = ISO.DistInfo
    inv = [
        DistInfo(
            "emengine",
            "0.1.0",
            "AGPL-3.0-or-later",
            [
                "lgpl-helper>=1.0",
                "Foo_Bar>=1",
                'gpl-dev-tool>=1.0 ; extra == "dev"',
            ],
        ),
        DistInfo("lgpl-helper", "1.2.0", "LGPL-2.1-or-later", []),
        DistInfo("foo-bar", "1.0.0", "MIT", []),
        DistInfo("gpl-dev-tool", "3.0.0", "GPL-3.0-only", []),
        DistInfo("unrelated-gpl", "9.9.9", "GPL-3.0-or-later", []),
    ]
    res = ISO.check_licenses(inv, root="emengine")
    assert res.root_installed is True
    assert res.violations == []
    assert "foo-bar" in res.closure
    assert "lgpl-helper" in res.closure
    assert "gpl-dev-tool" not in res.closure
    assert "unrelated-gpl" not in res.closure

    missing_root_res = ISO.check_licenses(inv, root="nonexistent-pkg")
    assert missing_root_res.root_installed is False
    assert missing_root_res.violations == []
    assert missing_root_res.closure == []
    # The closure was not checked, so the gate must not pass (1R interim review).
    assert [v.rule for v in ISO.license_gate_violations(missing_root_res, "nonexistent-pkg")] == [
        "license-root-missing"
    ]


def test_collect_inventory_on_real_interpreter() -> None:
    inventory = ISO.collect_inventory()
    by_name = {d.name.lower(): d for d in inventory}
    assert "pytest" in by_name
    pytest_dist = by_name["pytest"]
    assert pytest_dist.version != ""
    assert pytest_dist.license != ""


def test_real_repository_subprocess_json_and_human() -> None:
    proc_json = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--json"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_json.returncode == 0, proc_json.stdout + proc_json.stderr
    data = json.loads(proc_json.stdout)
    assert data["result"] == "pass"
    assert data["scanned"]["kernel_files"] >= 1
    assert data["license"]["checked"] is True
    assert data["license"]["root_installed"] is True
    assert "pydantic" in data["license"]["closure"]

    proc_human = subprocess.run(
        [sys.executable, str(SCRIPT_PATH)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_human.returncode == 0
    assert "Wheel-license inventory" in proc_human.stdout
    assert "RESULT: PASS" in proc_human.stdout


@pytest.mark.parametrize(
    ("body", "expected_rule", "expected_line"),
    [
        # Loader referenced without being called on the same expression.
        ("import ctypes\nloader = ctypes.CDLL\nloader('x')", "native-load", 5),
        ("from ctypes import WinDLL as W\nf = W", "native-load", 5),
        ("import os\nadd = os.add_dll_directory", "native-load", 5),
        # Star imports bring loader names into scope.
        ("from ctypes import *\nCDLL('libgmsh.so')", "native-load", 5),
        ("from ctypes import *\ncdll.LoadLibrary('x')", "native-load", 5),
        ("from os import *\nadd_dll_directory('C:/x')", "native-load", 5),
        ("from importlib import *\nimport_module('gmsh')", "dynamic-import", 5),
        ("import importlib\nimportlib.__import__('CSXCAD')", "dynamic-import", 5),
        ("import ctypes.util as cu\ncu.find_library('gmsh')", "native-load", 5),
        ("from ctypes import util\nutil.find_library('gmsh')", "native-load", 5),
        ("from ctypes import cdll as c\nc.gmsh", "native-load", 5),
        ("import ctypes\nctypes.oledll.LoadLibrary('x')", "native-load", 5),
        ("import ctypes\nctypes.PyDLL('x')", "native-load", 5),
    ],
)
def test_kernel_violations_aliases_and_references(
    tmp_path: Path,
    body: str,
    expected_rule: str,
    expected_line: int,
) -> None:
    path = tmp_path / "mod.py"
    path.write_text(_with_header(body), encoding="utf-8")
    violations = ISO.scan_kernel_file(path, "python/emengine/mod.py")
    assert [(v.rule, v.file, v.line) for v in violations] == [
        (expected_rule, "python/emengine/mod.py", expected_line)
    ]


def test_kernel_reports_every_violation_in_one_file(tmp_path: Path) -> None:
    body = "\n".join(
        [
            "import ctypes",  # line 4: allowed on its own
            "import gmsh, json, palace",  # line 5: two violations
            "from CSXCAD import ContinuousStructure",  # line 6
            "ctypes.CDLL('a')",  # line 7
            "ctypes.util.find_library('b')",  # line 8
        ]
    )
    path = tmp_path / "many.py"
    path.write_text(_with_header(body), encoding="utf-8")
    violations = ISO.scan_kernel_file(path, "python/emengine/many.py")
    assert [(v.rule, v.line) for v in violations] == [
        ("import-statement", 5),
        ("import-statement", 5),
        ("import-statement", 6),
        ("native-load", 7),
        ("native-load", 8),
    ]
    details = " | ".join(v.detail for v in violations)
    assert "'gmsh'" in details and "'palace'" in details and "'CSXCAD'" in details
    assert "json" not in details


def test_runner_rule_does_not_apply_kernel_rule_and_vice_versa(tmp_path: Path) -> None:
    path = tmp_path / "x.py"
    path.write_text("import emengine\nimport gmsh\n", encoding="utf-8")
    runner = ISO.scan_runner_file(path, "runners/r/x.py")
    assert [(v.rule, v.line) for v in runner] == [("runner-imports-kernel", 1)]
    kernel = ISO.scan_kernel_file(path, "python/emengine/x.py")
    assert [(v.rule, v.line) for v in kernel] == [("import-statement", 2)]


def test_runner_near_miss_names_are_not_emengine(tmp_path: Path) -> None:
    path = tmp_path / "x.py"
    path.write_text(
        "import emengineX\n"
        "import emengine_runner_gmsh as emengine\n"
        "from . import emengine as rel\n"
        "import importlib\n"
        "importlib.import_module('emengine_runner_palace.cli')\n"
        "importlib.import_module('.emengine', package='pkg')\n",
        encoding="utf-8",
    )
    assert ISO.scan_runner_file(path, "runners/r/x.py") == []


def test_check_licenses_follows_requested_extras() -> None:
    DistInfo = ISO.DistInfo
    inv = [
        DistInfo("emengine", "0.1.0", "AGPL-3.0-or-later", ["a[fast]>=1", "c"]),
        DistInfo(
            "a",
            "1.0.0",
            "MIT",
            ['gplfast ; extra == "fast"', "gplslow ; extra == 'slow'"],
        ),
        DistInfo("c", "1.0.0", "BSD-3-Clause", ["a[slow_x]"]),
        DistInfo("gplfast", "2.0.0", "GPL-3.0-only", []),
        DistInfo("gplslow", "2.0.0", "GPL-3.0-only", []),
    ]
    res = ISO.check_licenses(inv, root="emengine")
    assert [v.rule for v in res.violations] == ["gpl-dependency"]
    assert "gplfast" in res.violations[0].detail
    assert "emengine -> a -> gplfast" in res.violations[0].detail
    assert "gplslow" not in res.closure

    # An extra requested later by another dependant is still followed.
    inv[2] = DistInfo("c", "1.0.0", "BSD-3-Clause", ["a[slow]"])
    res_late = ISO.check_licenses(inv, root="emengine")
    assert sorted(v.detail.split(" ")[0] for v in res_late.violations) == [
        "gplfast",
        "gplslow",
    ]


def test_check_licenses_records_missing_and_survives_cycles() -> None:
    DistInfo = ISO.DistInfo
    inv = [
        DistInfo("emengine", "0.1.0", "AGPL-3.0-or-later", ["a", "not-installed>=2"]),
        DistInfo("a", "1.0.0", "MIT", ["b ; python_version >= '3.8'"]),
        DistInfo("b", "1.0.0", "Apache-2.0", ["a", "emengine"]),
    ]
    res = ISO.check_licenses(inv, root="emengine")
    assert res.violations == []
    assert res.closure == ["a", "b", "emengine"]
    assert res.missing == ["not-installed"]


def test_main_fails_on_gpl_dependency_and_reports_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    DistInfo = ISO.DistInfo
    fake = [
        DistInfo("emengine", "0.1.0", "AGPL-3.0-or-later", ["gplthing"]),
        DistInfo("gplthing", "4.2.0", "GNU General Public License v3 (GPLv3)", []),
        DistInfo("zlib-ish", "1.0", "Zlib", []),
    ]
    monkeypatch.setattr(ISO, "collect_inventory", lambda: fake)
    _write_tree(tmp_path, kernel_files={"ok.py": "X = 1\n"})

    assert ISO.main(["--repo-root", str(tmp_path), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["result"] == "fail"
    assert [v["rule"] for v in data["violations"]] == ["gpl-dependency"]
    assert "gplthing" in data["violations"][0]["detail"]
    by_name = {d["name"]: d for d in data["license"]["inventory"]}
    assert by_name["gplthing"]["in_closure"] is True
    assert by_name["gplthing"]["version"] == "4.2.0"
    assert by_name["zlib-ish"]["in_closure"] is False

    assert ISO.main(["--repo-root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "[gpl-dependency] gplthing (4.2.0" in out
    assert "RESULT: FAIL (1 violation(s))" in out

    # Same tree, GPL distribution installed but not a dependency: clean.
    fake[0] = DistInfo("emengine", "0.1.0", "AGPL-3.0-or-later", [])
    assert ISO.main(["--repo-root", str(tmp_path)]) == 0
    out_ok = capsys.readouterr().out
    assert "gplthing" in out_ok and "RESULT: PASS" in out_ok


def test_script_uses_only_the_standard_library() -> None:
    import ast as _ast

    tree = _ast.parse(SCRIPT_PATH.read_bytes())
    imported: set[str] = set()
    for node in _ast.walk(tree):
        if isinstance(node, _ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, _ast.ImportFrom):
            assert node.level == 0
            imported.add((node.module or "").split(".")[0])
    assert imported <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names)


# ---------------------------------------------------------------------------
# 1R interim review (2026-12-14): the audit fails closed.
# ---------------------------------------------------------------------------

KERNEL_FAIL_CLOSED_CASES = [
    # A name the audit can resolve to a forbidden module.
    ('import importlib\nname = "gm" + "sh"\nimportlib.import_module(name)', "dynamic-import"),
    ("import importlib\nimportlib.import_module('gm' + 'sh')", "dynamic-import"),
    ("import importlib\nN = 'gmsh'\nimportlib.import_module(N)", "dynamic-import"),
    ("N = 'gmsh'\nm = __import__(N)", "dynamic-import"),
    ('import importlib\nimportlib.import_module(".fem", "gmsh")', "dynamic-import"),
    ('import importlib\nimportlib.import_module(name=".fem", package="gmsh")', "dynamic-import"),
    ('import importlib\nimportlib.import_module(package="gmsh", name=".fem")', "dynamic-import"),
    ("import importlib as il\nf = il.import_module\nf('gmsh')", "dynamic-import"),
    ("import importlib.util\nimportlib.util.find_spec('gmsh')", "dynamic-import"),
    ("from importlib.util import find_spec\nfind_spec('palace.x')", "dynamic-import"),
    ("import runpy\nrunpy.run_module('gmsh')", "dynamic-import"),
    ("import pkgutil\npkgutil.resolve_name('gmsh:fem')", "dynamic-import"),
    ("import sys\nm = sys.modules['gmsh']", "dynamic-import"),
    ("import sys\nm = sys.modules.get('openEMS')", "dynamic-import"),
    # A name the audit cannot resolve.
    (
        "import importlib\ndef load(name):\n    return importlib.import_module(name)",
        "dynamic-import-unresolved",
    ),
    ("def load(name):\n    return __import__(name)", "dynamic-import-unresolved"),
    (
        "import importlib\nname = 'json'\nname = 'gmsh'\nimportlib.import_module(name)",
        "dynamic-import-unresolved",
    ),
    (
        "import importlib\ndef load(pkg):\n    return importlib.import_module('.fem', pkg)",
        "dynamic-import-unresolved",
    ),
    ("import importlib\nimportlib.import_module('.fem')", "dynamic-import-unresolved"),
    (
        "from importlib import import_module\nhelper = [import_module]",
        "dynamic-import-unresolved",
    ),
    ("import importlib\nuse(importlib)", "dynamic-import-unresolved"),
    ("import importlib\ngetattr(importlib, 'import_module')('gmsh')", "dynamic-import-unresolved"),
    ("import sys\ndef find(key):\n    return sys.modules[key]", "dynamic-import-unresolved"),
    ("import importlib\nimportlib.import_module('importlib.util')", "dynamic-import-unresolved"),
    # Loader machinery and code the audit cannot read.
    (
        "import importlib.util\nspec = importlib.util.spec_from_file_location('m', 'x.py')",
        "dynamic-loader",
    ),
    ("import importlib.util\nmod = importlib.util.module_from_spec(None)", "dynamic-loader"),
    (
        "import importlib.machinery\n"
        "importlib.machinery.ExtensionFileLoader('gmsh', 'x.pyd').load_module()",
        "dynamic-loader",
    ),
    ("from importlib.machinery import SourceFileLoader\nSourceFileLoader", "dynamic-loader"),
    ("import runpy\nrunpy.run_path('x.py')", "dynamic-loader"),
    ("import builtins\nbuiltins.__dict__['__import__']('gmsh')", "dynamic-loader"),
    ("__builtins__.__import__('gmsh')", "dynamic-loader"),
    ("import zipimport\nzipimport.zipimporter('x.zip')", "dynamic-loader"),
    ("exec('import gmsh')", "dynamic-code"),
    ("eval('1')", "dynamic-code"),
    ("code = compile('import gmsh', 'x', 'exec')", "dynamic-code"),
    ("import builtins\nbuiltins.exec('import gmsh')", "dynamic-code"),
    # Native loads through a rebound or hidden ctypes object.
    ('import ctypes\nL = ctypes\nL.CDLL("libopenEMS.so")', "native-load"),
    ("import ctypes\nL = ctypes.cdll\nL.LoadLibrary('libgmsh.so')", "native-load"),
    ('import ctypes\ngetattr(ctypes, "CDLL")("libpalace.so")', "native-load"),
    ("import ctypes\nuse(ctypes)", "native-load"),
    ("import ctypes\nmods = [ctypes]", "native-load"),
    ("import ctypes\ndef give():\n    return ctypes", "native-load"),
    ("import ctypes\nuse(ctypes.cdll)", "native-load"),
    ("import os\ngetattr(os, 'add_dll_directory')('C:/x')", "native-load"),
    ("import _ctypes\n_ctypes.dlopen('libnec2c.so')", "native-load"),
    ("from _ctypes import dlopen", "native-load"),
    ("import cffi\nffi = cffi.FFI()\nffi.dlopen('libnec2c.so')", "native-load"),
    ("import nt\nnt._add_dll_directory('C:/x')", "native-load"),
    ("import importlib\nimportlib.import_module('ctypes')", "native-load"),
    ("m = __import__('cffi')", "native-load"),
    # Module contents reached by text.
    ("import ctypes\nctypes.__dict__['CDLL']('libgmsh.so')", "native-load"),
    ("import ctypes\nctypes.__getattribute__('CDLL')('x')", "native-load"),
    ("import os\nos.__dict__['add_dll_directory']('C:/x')", "native-load"),
    ("import ctypes\nvars(ctypes)['CDLL']('x')", "native-load"),
    ("import importlib\nimportlib.__dict__['import_module']('gmsh')", "dynamic-import-unresolved"),
    ("import sys\nsys.__dict__['modules']['gmsh']", "dynamic-import-unresolved"),
]


@pytest.mark.parametrize(("body", "expected_rule"), KERNEL_FAIL_CLOSED_CASES)
def test_kernel_scan_fails_closed(tmp_path: Path, body: str, expected_rule: str) -> None:
    path = tmp_path / "mod.py"
    path.write_text(_with_header(body), encoding="utf-8")
    violations = ISO.scan_kernel_file(path, "python/emengine/mod.py")
    assert violations, body
    assert expected_rule in {v.rule for v in violations}, [(v.rule, v.detail) for v in violations]

    _write_tree(tmp_path / "tree", kernel_files={"mod.py": _with_header(body)})
    proc = _run_cli(tmp_path / "tree", "--json", "--no-license-check")
    assert proc.returncode == 1
    assert json.loads(proc.stdout)["result"] == "fail"


RUNNER_FAIL_CLOSED_CASES = [
    ("import importlib\nP = 'emengine'\nimportlib.import_module(P)", "runner-imports-kernel"),
    ("import importlib\nn = 'emengine.rpc'\nimportlib.import_module(n)", "runner-imports-kernel"),
    ("import importlib\nimportlib.import_module('emen' + 'gine.schema')", "runner-imports-kernel"),
    ('import importlib\nimportlib.import_module(".schema", "emengine")', "runner-imports-kernel"),
    (
        'import importlib\nimportlib.import_module(package="emengine", name=".schema")',
        "runner-imports-kernel",
    ),
    ("import importlib\nf = importlib.import_module\nf('emengine')", "runner-imports-kernel"),
    ("import importlib.util\nimportlib.util.find_spec('emengine')", "runner-imports-kernel"),
    ("import sys\nk = sys.modules['emengine']", "runner-imports-kernel"),
    ("import runpy\nrunpy.run_module('emengine.schema.export')", "runner-imports-kernel"),
    ("import pkgutil\npkgutil.resolve_name('emengine.schema:models')", "runner-imports-kernel"),
    (
        "import importlib\ndef load(n):\n    return importlib.import_module(n)",
        "dynamic-import-unresolved",
    ),
    ("def load(n):\n    return __import__(n)", "dynamic-import-unresolved"),
    ("import sys\ndef find(key):\n    return sys.modules[key]", "dynamic-import-unresolved"),
    ("exec('import emengine')", "dynamic-code"),
    (
        "import importlib.util\nimportlib.util.spec_from_file_location('k', 'x.py')",
        "dynamic-loader",
    ),
]


@pytest.mark.parametrize(("body", "expected_rule"), RUNNER_FAIL_CLOSED_CASES)
def test_runner_scan_fails_closed(tmp_path: Path, body: str, expected_rule: str) -> None:
    path = tmp_path / "x.py"
    path.write_text(_with_header(body), encoding="utf-8")
    violations = ISO.scan_runner_file(path, "runners/r/x.py")
    assert violations, body
    assert expected_rule in {v.rule for v in violations}, [(v.rule, v.detail) for v in violations]

    _write_tree(tmp_path / "tree", kernel_files={"ok.py": "X = 1\n"}, runner_files={"r/x.py": body})
    proc = _run_cli(tmp_path / "tree", "--json", "--no-license-check")
    assert proc.returncode == 1


def test_resolvable_and_ordinary_uses_still_pass(tmp_path: Path) -> None:
    kernel_body = "\n".join(
        [
            "import ctypes",
            "import importlib",
            "import os",
            "import re",
            "import sys",
            "from importlib import metadata",
            "NAME = 'js' + 'on'",
            "json_mod = importlib.import_module(NAME)",
            "rel = importlib.import_module('.models', __package__)",
            "rel2 = importlib.import_module('.models', package='emengine.schema')",
            "me = sys.modules[__name__]",
            "size = ctypes.sizeof(ctypes.c_double)",
            "buf = ctypes.create_string_buffer(8)",
            "pattern = re.compile('x')",
            "sep = getattr(os, 'sep')",
            "version = metadata.version('pydantic')",
            "class Thing:",
            "    def exec(self):",
            "        return self.eval()",
            "thing = Thing()",
            "thing.exec()",
        ]
    )
    path = tmp_path / "ok.py"
    path.write_text(_with_header(kernel_body), encoding="utf-8")
    assert ISO.scan_kernel_file(path, "python/emengine/ok.py") == []

    runner_body = "\n".join(
        [
            "import ctypes",
            "import importlib",
            "import gmsh",
            "lib = ctypes.CDLL('libgmsh.so')",
            "L = ctypes",
            "use(ctypes)",
            "plugin = importlib.import_module('emengine_runner_gmsh.plugin')",
            "rel = importlib.import_module('.cli', __package__)",
        ]
    )
    path.write_text(_with_header(runner_body), encoding="utf-8")
    assert ISO.scan_runner_file(path, "runners/r/ok.py") == []


def test_reviewed_allow_marker_covers_only_unresolvable_rules(tmp_path: Path) -> None:
    body = "\n".join(
        [
            "import importlib",
            "import ctypes",
            "def load(name):",
            "    return importlib.import_module(name)  # isolation-audit: allow dynamic-import-unresolved",
            "def bad(name):",
            "    return importlib.import_module(name)  # isolation-audit: allow dynamic-code",
            "importlib.import_module('gmsh')  # isolation-audit: allow dynamic-import",
            "ctypes.CDLL('x')  # isolation-audit: allow native-load",
            "import palace  # isolation-audit: allow import-statement",
        ]
    )
    path = tmp_path / "mod.py"
    path.write_text(_with_header(body), encoding="utf-8")
    violations, reviewed = ISO.scan_file(path, "python/emengine/mod.py", ISO._KERNEL_MODE)
    assert [(v.rule, v.line) for v in reviewed] == [("dynamic-import-unresolved", 7)]
    assert [(v.rule, v.line) for v in violations] == [
        ("dynamic-import-unresolved", 9),
        ("dynamic-import", 10),
        ("native-load", 11),
        ("import-statement", 12),
    ]

    _write_tree(
        tmp_path / "tree",
        kernel_files={
            "mod.py": "import importlib\n"
            "def load(name):\n"
            "    return importlib.import_module(name)  # isolation-audit: allow dynamic-import-unresolved\n"
        },
    )
    proc = _run_cli(tmp_path / "tree", "--json", "--no-license-check")
    assert proc.returncode == 0
    data = json.loads(proc.stdout)
    assert data["violations"] == []
    assert [v["rule"] for v in data["reviewed_exceptions"]] == ["dynamic-import-unresolved"]
    human = _run_cli(tmp_path / "tree", "--no-license-check")
    assert "Reviewed exceptions (isolation-audit: allow): 1" in human.stdout


def test_package_like_directories_and_every_source_suffix_are_scanned(tmp_path: Path) -> None:
    _write_tree(
        tmp_path,
        kernel_files={
            "build/k40.py": "import gmsh\n",
            "cad/build/k41.py": "import gmsh\n",
            "dist/k42.py": "import openEMS\n",
            "venv/k43.py": "import emerge\n",
            "node_modules/k45.py": "import palace\n",
            "k44.pyw": "import gmsh\n",
            "k46.pyi": "import CSXCAD\n",
            "K47.PY": "import nec2c\n",
            "__pycache__/cached.py": "import gmsh\n",
            ".hidden/h.py": "import gmsh\n",
            "pkg.egg-info/e.py": "import gmsh\n",
        },
        runner_files={
            "r1/build/r20.py": "import emengine\n",
            "r1/r21.pyw": "import emengine\n",
            "r1/dist/r22.py": "from emengine import schema\n",
        },
    )
    proc = _run_cli(tmp_path, "--json", "--no-license-check")
    assert proc.returncode == 1
    data = json.loads(proc.stdout)
    assert sorted(v["file"] for v in data["violations"]) == sorted(
        [
            "python/emengine/K47.PY",
            "python/emengine/build/k40.py",
            "python/emengine/cad/build/k41.py",
            "python/emengine/dist/k42.py",
            "python/emengine/k44.pyw",
            "python/emengine/k46.pyi",
            "python/emengine/node_modules/k45.py",
            "python/emengine/venv/k43.py",
            "runners/r1/build/r20.py",
            "runners/r1/dist/r22.py",
            "runners/r1/r21.pyw",
        ]
    )
    assert data["scanned"] == {"kernel_files": 8, "runner_files": 3}


def test_missing_runners_dir_fails_and_empty_runners_dir_warns(tmp_path: Path) -> None:
    kernel = tmp_path / "python" / "emengine"
    kernel.mkdir(parents=True)
    (kernel / "mod.py").write_text("X = 1\n", encoding="utf-8")

    proc = _run_cli(tmp_path, "--json", "--no-license-check")
    assert proc.returncode == 1
    data = json.loads(proc.stdout)
    assert [v["rule"] for v in data["violations"]] == ["runners-missing"]

    named = _run_cli(tmp_path, "--json", "--no-license-check", "--runners-dir", "nope")
    assert named.returncode == 1
    assert json.loads(named.stdout)["violations"][0]["file"] == "nope"

    (tmp_path / "runners").mkdir()
    empty = _run_cli(tmp_path, "--json", "--no-license-check")
    assert empty.returncode == 0
    empty_data = json.loads(empty.stdout)
    assert empty_data["violations"] == []
    assert len(empty_data["warnings"]) == 1
    assert "runners" in empty_data["warnings"][0]
    human = _run_cli(tmp_path, "--no-license-check")
    assert "WARNING: no Python source files under runners" in human.stdout


@pytest.mark.parametrize(
    ("license_text", "expected"),
    [
        ("GPLv2 or (at your option) any later version", "gpl"),
        ("GNU General Public License v2 or (at your option) any later version", "gpl"),
        ("Dual licensed: GPL or commercial", "gpl"),
        ("GNU Affero", "gpl"),
        ("GNU Affero General Public License v3", "gpl"),
        ("AGPL-3.0-only", "gpl"),
        ("GPL-3.0-or-later", "gpl"),
        ("GPL-2.0-only OR AGPL-3.0-only", "gpl"),
        ("UNKNOWN", "unknown"),
        ("unknown", "unknown"),
        ("", "unknown"),
        ("   ", "unknown"),
        ("see LICENSE file", "unknown"),
        ("Proprietary", "unknown"),
        ("Other/Proprietary License", "unknown"),
        ("MIT", "ok"),
        ("MIT License", "ok"),
        ("BSD-3-Clause", "ok"),
        ("Apache-2.0", "ok"),
        ("Apache Software License", "ok"),
        ("Apache-2.0 (from the shipped licence file)", "ok"),
        ("LGPL-2.1-or-later", "ok"),
        ("GNU Lesser General Public License v3 (LGPLv3)", "ok"),
        ("GNU Library or Lesser General Public License (LGPL)", "ok"),
        ("MIT OR GPL-3.0-only", "ok"),
        ("GPL-2.0-or-later OR MIT", "ok"),
        ("MPL-2.0", "ok"),
        ("Mozilla Public License 2.0 (MPL 2.0)", "ok"),
        ("PSF-2.0", "ok"),
        ("Python Software Foundation License", "ok"),
        ("ISC License (ISCL)", "ok"),
        ("Zlib", "ok"),
        ("The Unlicense (Unlicense)", "ok"),
    ],
)
def test_classify_license_fails_closed(license_text: str, expected: str) -> None:
    assert ISO.classify_license(license_text) == expected
    if expected == "gpl":
        assert ISO.is_gpl_family(license_text) is True
    else:
        assert ISO.is_gpl_family(license_text) is False


@pytest.mark.parametrize(
    "license_text",
    [
        "GPLv2 or (at your option) any later version",
        "Dual licensed: GPL or commercial",
        "GNU Affero",
    ],
)
def test_check_licenses_flags_gpl_written_as_prose(license_text: str) -> None:
    DistInfo = ISO.DistInfo
    inv = [
        DistInfo("emengine", "1", "AGPL-3.0", ["dep>=1"]),
        DistInfo("dep", "1", license_text, []),
    ]
    res = ISO.check_licenses(inv, root="emengine")
    assert [v.rule for v in res.violations] == ["gpl-dependency"]


def test_license_gate_fails_on_unknown_missing_root_and_missing_requirement() -> None:
    DistInfo = ISO.DistInfo
    inv = [
        DistInfo(
            "emengine",
            "1",
            "AGPL-3.0-or-later",
            [
                "nolicense",
                "prose",
                "fine",
                "absent>=2",
                'absent-on-this-python ; python_version < "3.7"',
                'absent-extra ; extra == "dev"',
            ],
        ),
        DistInfo("nolicense", "1.0", "UNKNOWN", []),
        DistInfo("prose", "2.0", "see LICENSE file", []),
        DistInfo("fine", "3.0", "MIT", ["absent-deep"]),
    ]
    res = ISO.check_licenses(inv, root="emengine")
    assert res.violations == []
    assert [entry.split(" ")[0] for entry in res.unknown] == ["nolicense", "prose"]
    assert res.missing == ["absent", "absent-deep", "absent-on-this-python"]
    assert res.missing_unconditional == [
        "emengine -> absent",
        "emengine -> fine -> absent-deep",
    ]
    gate = ISO.license_gate_violations(res, "emengine")
    assert sorted(v.rule for v in gate) == [
        "license-missing-requirement",
        "license-missing-requirement",
        "license-unknown",
        "license-unknown",
    ]

    missing_root = ISO.check_licenses(inv, root="nonexistent-pkg")
    gate_root = ISO.license_gate_violations(missing_root, "nonexistent-pkg")
    assert [v.rule for v in gate_root] == ["license-root-missing"]
    assert "nonexistent-pkg" in gate_root[0].detail

    clean = ISO.check_licenses(
        [DistInfo("emengine", "1", "AGPL-3.0-or-later", ["fine"]), DistInfo("fine", "3.0", "MIT", [])],
        root="emengine",
    )
    assert ISO.license_gate_violations(clean, "emengine") == []


def test_reviewed_license_table_overrides_unknown_but_not_gpl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    DistInfo = ISO.DistInfo
    inv = [
        DistInfo("emengine", "1", "AGPL-3.0-or-later", ["No_License", "gplthing"]),
        DistInfo("No_License", "1.0", "UNKNOWN", []),
        DistInfo("gplthing", "1.0", "GPL-3.0-only", []),
    ]
    monkeypatch.setattr(ISO, "REVIEWED_LICENSES", {"no-license": "MIT", "gplthing": "MIT"})
    res = ISO.check_licenses(inv, root="emengine")
    assert res.unknown == []
    # A reviewed entry replaces the metadata text, so it is the reviewer's statement
    # that decides; an entry that says GPL still fails.
    monkeypatch.setattr(ISO, "REVIEWED_LICENSES", {"no-license": "GPL-3.0-only"})
    res_gpl = ISO.check_licenses(inv, root="emengine")
    assert sorted(v.detail.split(" ")[0] for v in res_gpl.violations) == ["No_License", "gplthing"]


def test_cli_exits_1_when_the_root_distribution_is_not_installed(tmp_path: Path) -> None:
    _write_tree(tmp_path, kernel_files={"ok.py": "X = 1\n"})
    proc = _run_cli(tmp_path, "--json", "--distribution", "definitely-not-installed")
    assert proc.returncode == 1
    data = json.loads(proc.stdout)
    assert data["result"] == "fail"
    assert [v["rule"] for v in data["violations"]] == ["license-root-missing"]
    assert data["license"]["root_installed"] is False

    human = _run_cli(tmp_path, "--distribution", "definitely-not-installed")
    assert human.returncode == 1
    assert "[license-root-missing]" in human.stdout
    assert "RESULT: FAIL (1 violation(s))" in human.stdout

    skipped = _run_cli(tmp_path, "--distribution", "definitely-not-installed", "--no-license-check")
    assert skipped.returncode == 0
    assert "Skipped (--no-license-check)" in skipped.stdout


def test_main_fails_on_unknown_license_in_the_closure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    DistInfo = ISO.DistInfo
    fake = [
        DistInfo("emengine", "0.1.0", "AGPL-3.0-or-later", ["mystery"]),
        DistInfo("mystery", "1.0", "UNKNOWN", []),
        DistInfo("outside", "1.0", "UNKNOWN", []),
    ]
    monkeypatch.setattr(ISO, "collect_inventory", lambda: fake)
    _write_tree(tmp_path, kernel_files={"ok.py": "X = 1\n"})
    assert ISO.main(["--repo-root", str(tmp_path), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert [v["rule"] for v in data["violations"]] == ["license-unknown"]
    assert "mystery" in data["violations"][0]["detail"]
    assert "outside" not in data["violations"][0]["detail"]
    assert ISO.main(["--repo-root", str(tmp_path)]) == 1
    assert "[license-unknown] mystery" in capsys.readouterr().out


def test_license_is_read_from_the_shipped_licence_file_when_metadata_is_silent() -> None:
    class FakeFile:
        def __init__(self, name: str, text: str) -> None:
            self._name = name
            self._text = text

        def __str__(self) -> str:
            return self._name

        def read_text(self, encoding: str = "utf-8") -> str:
            return self._text

    class FakeMeta(dict):  # type: ignore[type-arg]
        def get_all(self, key: str) -> list[str] | None:
            return None

    class FakeDist:
        def __init__(self, name: str, files: list[FakeFile]) -> None:
            self.metadata = FakeMeta(Name=name)
            self.version = "1.0"
            self.requires: list[str] = []
            self.files = files

    apache = FakeFile(
        "pkg-1.0.dist-info/licenses/LICENSE",
        "                                 Apache License\n   Version 2.0, January 2004\n",
    )
    gpl = FakeFile(
        "g-1.0.dist-info/COPYING",
        "GNU GENERAL PUBLIC LICENSE\nVersion 3, 29 June 2007\n",
    )
    lgpl = FakeFile(
        "l-1.0.dist-info/LICENSE.txt",
        "GNU LESSER GENERAL PUBLIC LICENSE\nVersion 3\n... GNU General Public License ...\n",
    )
    odd = FakeFile("o-1.0.dist-info/LICENSE", "All rights reserved.\n")
    not_a_license = FakeFile("n/data/LICENSE", "Apache License\n")

    inventory = ISO.collect_inventory(
        [
            FakeDist("pkg", [apache]),
            FakeDist("g", [gpl]),
            FakeDist("l", [lgpl]),
            FakeDist("o", [odd]),
            FakeDist("n", [not_a_license]),
        ]
    )
    by_name = {d.name: d.license for d in inventory}
    assert ISO.classify_license(by_name["pkg"]) == "ok" and by_name["pkg"].startswith("Apache-2.0")
    assert ISO.classify_license(by_name["g"]) == "gpl"
    assert ISO.classify_license(by_name["l"]) == "ok"
    assert by_name["o"] == "UNKNOWN"
    assert by_name["n"] == "UNKNOWN"


def test_real_repository_has_no_unknown_license_and_no_reviewed_exception() -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--json"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = json.loads(proc.stdout)
    assert data["license"]["unknown"] == []
    assert data["license"]["missing_unconditional"] == []
    assert data["reviewed_exceptions"] == []
    closure = {name.lower() for name in data["license"]["closure"]}
    for entry in data["license"]["inventory"]:
        if entry["name"].lower() in closure and entry["name"].lower() != "emengine":
            assert ISO.classify_license(entry["license"]) == "ok", entry
