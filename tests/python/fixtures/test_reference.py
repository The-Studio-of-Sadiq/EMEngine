"""Reference-tier fixture tests (task 1R-08).

Every test reads the files on disk under ``fixtures/reference/`` and checks them
against the frozen 1.0.1 contract, the benchmark decks under ``benchmarks/decks/``,
and the reference generator rules. The fixture tree is read-only here: no solver
is launched, no subprocess is started, and nothing is written into the repository.
"""

from __future__ import annotations

import ast
import base64
import datetime
import functools
import getpass
import hashlib
import importlib.util
import math
import operator
import os
import platform
import re
import shlex
import shutil
import socket
import struct
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from pygltflib import GLTF2

from emengine.schema import run_contract, serialize, wire

ROOT = Path(__file__).resolve().parents[3]
REFERENCE = ROOT / "fixtures" / "reference"
CONTRACT = ROOT / "fixtures" / "contract"
DECKS_DIR = ROOT / "benchmarks" / "decks"
GENERATOR_PATH = ROOT / "tools" / "reference" / "generate.py"
DIPOLE_CASE_PATH = ROOT / "tools" / "reference" / "cases" / "wire_dipole_halfwave.py"
CONTRACT_GENERATOR_PATH = ROOT / "tools" / "fixtures" / "generate_contract.py"

EXPECTED_UNITS: dict[str, tuple[str, str]] = {
    "wire_dipole_halfwave": ("nec2c", "01_dipole.json"),
    "rf3d_wr90_waveguide": ("emerge", "02_wr90.json"),
    "rf3d_patch_2g4/runs/openems": ("openems", "03_patch.json"),
    "rf3d_patch_2g4/runs/emerge": ("emerge", "03_patch.json"),
}
UNIT_IDS: tuple[str, ...] = tuple(EXPECTED_UNITS)

# Units that could not be generated at all and are therefore absent on disk
# (unit -> reason). Empty: all four units exist. An entry here must also be absent
# in the manifest ``units`` table; a unit that exists must not be listed.
KNOWN_MISSING_UNITS: dict[str, str] = {}

# Units whose recorded run did not reach the deck's reporting mesh level
# ``finer_2`` (recording host: Windows 11, 4 cores, 16 GB RAM, shared with other
# programs). The run record of such a unit reports its finest completed level,
# lists the other levels under ``mesh_levels_not_completed`` with a reason, and
# cannot evaluate the deck's convergence rule (finer_1 against finer_2); its pass
# criteria are not deck verdicts. ``not_completed`` maps each level to phrases its
# recorded reason must contain. A unit that is not listed here must report
# ``finer_2`` with both convergence levels run. When a regeneration completes a
# level, the test fails until this table is updated. ``why`` says what was
# measured and what was only estimated; an estimate is not called a proven limit.
KNOWN_INCOMPLETE_UNITS: dict[str, dict[str, Any]] = {
    "rf3d_patch_2g4/runs/emerge": {
        "reported_level": "finer_1",
        "not_completed": {"finer_2": ("not solved: the solver memory estimated for this level",
                                      "above the installed RAM", "the level was not run",
                                      "its memory was not measured")},
        "why": "Not shown by a run to be a host limit; estimated to be one. EMerge FEM direct solve (MKL "
               "PARDISO): finer_1 (520 146 unknowns) completed with 9737 MB of private bytes, measured; during "
               "that solve the machine's available memory fell to 15 MB of the installed 16 205 MB. "
               "finer_2 has 1 717 172 unknowns; scaled in proportion to the unknowns that is "
               "32 145 MB, about twice the installed 16 205 MB, and proportional scaling is a low estimate "
               "for a sparse direct solver. The case module therefore does not start the finer_2 solve. In "
               "an earlier run of the same day that did start it, the memory guard stopped it after 26.7 s "
               "on the machine-wide condition with the solver process at 9.2 GB. finer_2 was not run to "
               "completion on any machine, so its real memory need is not measured.",
    },
}

# Limit of the kept solver input/output per case directory (tools/reference/README.md).
CASE_SIZE_LIMIT_BYTES = 20 * 1024 * 1024

PINNED_SOLVER_VERSIONS: dict[str, str] = {
    "nec2c": "1.3.1",
    "emerge": "3.0.10",
    "openems": "0.37.0",
}

SOLVER_VERSION_REGEXES: dict[str, re.Pattern[str]] = {
    "nec2c": re.compile(rf"^nec2c\s+{re.escape(PINNED_SOLVER_VERSIONS['nec2c'])}\b"),
    "emerge": re.compile(rf"^EMerge\s+{re.escape(PINNED_SOLVER_VERSIONS['emerge'])}\b"),
    "openems": re.compile(rf"^openEMS\s+v?{re.escape(PINNED_SOLVER_VERSIONS['openems'])}\b"),
}

RUN_RECORD_FORMAT = "emengine.reference_run/1"
CASE_RECORD_FORMAT = "emengine.reference_case/1"
SCHEMA_VERSION = "1.0.1"
PROVENANCE = "reference"
GENERATOR_ID = "tools/reference/generate.py"

REQUIRED_UNIT_RUN_KEYS = frozenset({
    "case_id",
    "command_lines",
    "convergence",
    "date",
    "deck_file",
    "deck_hash",
    "deck_run_id",
    "details",
    "dropped_raw",
    "generator",
    "host",
    "measured_quantities",
    "mesh_level",
    "mesh_levels",
    "mesh_levels_not_completed",
    "mesh_settings",
    "notes",
    "outputs",
    "pass_criteria",
    "peak_rss_completed_levels_mb",
    "peak_rss_mb",
    "platform",
    "provenance",
    "record_format",
    "references",
    "reported_level_is_deck_reported_level",
    "runtime",
    "schema_version",
    "solver",
    "solver_version",
    "solver_version_source",
    "started",
    "status",
    "timestamp",
    "verdict",
    "wall_time_completed_levels_s",
    "wall_time_s",
})

REQUIRED_LEVEL_KEYS = frozenset({
    "command_line",
    "exit_code",
    "measured_quantities",
    "mesh",
    "mesh_settings",
    "mesh_settings_hash",
    "peak_rss_mb",
    "raw_files",
    "wall_time_s",
})

COMPARATORS: dict[str, Callable[[float, float], bool]] = {
    "<=": operator.le,
    ">=": operator.ge,
    "<": operator.lt,
    ">": operator.gt,
}

GLTF_COMPONENT_BYTES: dict[int, int] = {
    5120: 1,  # BYTE
    5121: 1,  # UNSIGNED_BYTE
    5122: 2,  # SHORT
    5123: 2,  # UNSIGNED_SHORT
    5125: 4,  # UNSIGNED_INT
    5126: 4,  # FLOAT
}

GLTF_STRUCT_CODES: dict[int, str] = {
    5120: "b",
    5121: "B",
    5122: "h",
    5123: "H",
    5125: "I",
    5126: "f",
}

GLTF_TYPE_WIDTHS: dict[str, int] = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT2": 4,
    "MAT3": 9,
    "MAT4": 16,
}

_SENSITIVE_GENERIC_WORDS = frozenset({"admin", "build", "host", "node", "root", "runner", "user"})
_DRIVE_LETTER_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]")


def _load_module_by_path(name: str, path: Path) -> ModuleType:
    """Load a Python module from ``path`` without modifying sys.path."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"cannot load module from {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


GEN = _load_module_by_path("emengine_reference_fixture_generator", GENERATOR_PATH)
DIPOLE_CASE = _load_module_by_path("emengine_reference_case_wire_dipole_halfwave", DIPOLE_CASE_PATH)


# --------------------------------------------------------------------------- helpers


def read_json(path: Path) -> Any:
    """Parse a JSON file with the strict loader (duplicate keys and NaN are rejected)."""
    return serialize.loads(path.read_bytes())


def sha256_file(path: Path) -> str:
    """Return lowercase SHA-256 hex digest of ``path``."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def walk_strings(value: Any, path: str = "$") -> Iterator[tuple[str, str]]:
    """Yield ``(json_path, string_value)`` for every string in a nested JSON value."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from walk_strings(item, f"{path}.{key}")
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            yield from walk_strings(item, f"{path}[{idx}]")


@functools.lru_cache(maxsize=None)
def load_deck(deck_filename: str) -> dict[str, Any]:
    """Load a benchmark deck and verify its ``deck_hash`` using the canonical rule."""
    path = DECKS_DIR / deck_filename
    assert path.is_file(), f"missing benchmark deck {path}"
    deck = read_json(path)
    assert isinstance(deck, dict)
    payload = {key: val for key, val in deck.items() if key != "deck_hash"}
    recomputed = hashlib.sha256(serialize.canonical_bytes(payload)).hexdigest()
    assert deck.get("deck_hash") == recomputed, f"{deck_filename}: deck_hash does not match canonical bytes"
    return deck


def discover_units() -> dict[str, Path]:
    """Return ``{rel_posix_path: unit_dir}`` for every reference_run/1 directory on disk."""
    units: dict[str, Path] = {}
    for run_json in sorted(REFERENCE.rglob("run.json")):
        if any(part.startswith(".") for part in run_json.relative_to(REFERENCE).parts):
            continue
        data = read_json(run_json)
        if isinstance(data, dict) and data.get("record_format") == RUN_RECORD_FORMAT:
            unit_dir = run_json.parent
            rel = unit_dir.relative_to(REFERENCE).as_posix()
            units[rel] = unit_dir
    return units


def require_unit(unit_rel: str) -> Path:
    """Return the unit directory on disk, or skip/fail according to ``KNOWN_MISSING_UNITS``."""
    discovered = discover_units()
    if unit_rel in KNOWN_MISSING_UNITS:
        if unit_rel in discovered:
            pytest.fail(f"unit {unit_rel!r} is listed in KNOWN_MISSING_UNITS but exists on disk")
        pytest.skip(KNOWN_MISSING_UNITS[unit_rel])
    assert unit_rel in discovered, f"missing reference unit {unit_rel!r} under {REFERENCE}"
    return discovered[unit_rel]


def _machine_identity_tokens() -> list[str]:
    """Collect non-generic local user/host strings that must not appear in run records."""
    candidates = {
        getpass.getuser(),
        socket.gethostname(),
        platform.node(),
        os.environ.get("USERNAME", ""),
        os.environ.get("USER", ""),
        os.environ.get("COMPUTERNAME", ""),
        Path.home().name,
    }
    tokens: list[str] = []
    for raw in candidates:
        token = raw.strip()
        if len(token) >= 3 and token.lower() not in _SENSITIVE_GENERIC_WORDS:
            tokens.append(token)
    return sorted(set(tokens))


def _assert_no_machine_paths(record: dict[str, Any], label: str) -> None:
    """Ensure ``record`` contains no drive letters, home paths, user names, or host names."""
    identity_tokens = _machine_identity_tokens()
    for json_path, text in walk_strings(record):
        for forbidden in ("C:\\", "C:/", "/Users/", "\\Users\\", "/home/", "\\home\\", "AppData"):
            assert forbidden not in text, f"{label} {json_path} contains forbidden path fragment {forbidden!r}"
        assert _DRIVE_LETTER_RE.search(text) is None, (
            f"{label} {json_path} contains a drive-letter path: {text!r}"
        )
        assert not text.startswith(("\\\\", "/")), (
            f"{label} {json_path} starts with an absolute path prefix: {text!r}"
        )
        for token in identity_tokens:
            pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])", re.IGNORECASE)
            assert pattern.search(text) is None, (
                f"{label} {json_path} leaks local user/host token {token!r}"
            )


def _assert_command_lines_sanitized(command_lines: list[str], label: str) -> None:
    """Assert that every file path in ``command_lines`` uses ``<repo>/`` or ``<external>/``."""
    assert command_lines, f"{label}: command_lines must not be empty"
    for cmd in command_lines:
        tokens = shlex.split(cmd, posix=True)
        assert tokens, f"{label}: empty command line"
        for token in tokens:
            assert "\\" not in token, f"{label}: backslash in command token {token!r}"
            assert _DRIVE_LETTER_RE.search(token) is None, f"{label}: drive letter in {token!r}"
            if token.startswith(("<", "/", "~")) or "/" in token:
                assert token.startswith(("<repo>/", "<external>/")), (
                    f"{label}: absolute/prefixed path {token!r} must start with '<repo>/' or '<external>/'"
                )


def _assert_pass_criteria(
    record: dict[str, Any], deck: dict[str, Any], label: str, quantity_levels: dict[str, str]
) -> None:
    """Verify pass_criteria ids match ``deck`` and every outcome matches value/op/bound and the mesh levels.

    ``quantity_levels`` is the mesh level each measured quantity of the record was
    measured at. A criterion is a deck verdict (``passed`` true or false) only when
    every measured quantity its rule uses is at ``finer_2``; otherwise ``passed``
    must be ``null`` with status ``evaluated_below_reported_level``.
    """
    criteria = record["pass_criteria"]
    assert [c["id"] for c in criteria] == [c["id"] for c in deck["pass_criteria"]], (
        f"{label}: pass_criteria ids differ from deck"
    )
    for item in criteria:
        used = item["quantity_mesh_levels"]
        assert used == {name: quantity_levels[name] for name in used}, f"{label} {item['id']}: wrong mesh levels"
        if item["status"] == "not_evaluated":
            assert item["passed"] is None and item["value"] is None and item["missing"]
            assert item["rule_holds_at_evaluated_levels"] is None
            continue
        assert item["value"] is not None and item["bound"] is not None and not item["missing"]
        assert used, f"{label} {item['id']}: an evaluated criterion uses no measured quantity"
        op = item["operator"]
        assert op in COMPARATORS, f"{label}: unknown operator {op!r} in {item['id']}"
        holds = COMPARATORS[op](float(item["value"]), float(item["bound"]))
        assert item["rule_holds_at_evaluated_levels"] is holds
        if all(level == "finer_2" for level in used.values()):
            assert item["status"] == "evaluated"
            assert item["passed"] is holds, (
                f"{label} {item['id']}: passed={item['passed']!r} != {item['value']} {op} {item['bound']}"
            )
        else:
            assert item["status"] == "evaluated_below_reported_level", (
                f"{label} {item['id']}: uses {used}, so it is not a deck verdict")
            assert item["passed"] is None, f"{label} {item['id']}: a result below finer_2 is recorded as a verdict"
    verdict = record["verdict"]
    below = sorted(item["id"] for item in criteria if item["status"] == "evaluated_below_reported_level")
    assert verdict["criteria_evaluated_below_reported_level"] == below
    assert set(below) <= set(verdict["criteria_not_evaluated"])
    if any(item["passed"] is None for item in criteria if item["blocking"]):
        assert verdict["blocking_criteria_passed"] is not True


def _read_glb_accessor(
    gltf: GLTF2, blob: bytes, accessor_index: int
) -> tuple[Any, list[tuple[Any, ...]]]:
    """Validate accessor/bufferView bounds and unpack rows from ``blob``."""
    assert 0 <= accessor_index < len(gltf.accessors)
    acc = gltf.accessors[accessor_index]
    assert acc.bufferView is not None and 0 <= acc.bufferView < len(gltf.bufferViews)
    view = gltf.bufferViews[acc.bufferView]
    comp_bytes = GLTF_COMPONENT_BYTES[acc.componentType]
    code = GLTF_STRUCT_CODES[acc.componentType]
    width = GLTF_TYPE_WIDTHS[acc.type]
    elem_bytes = comp_bytes * width
    stride = view.byteStride if view.byteStride is not None else elem_bytes
    assert stride >= elem_bytes
    view_offset = view.byteOffset or 0
    acc_offset = acc.byteOffset or 0
    required_bytes = acc_offset + (0 if acc.count == 0 else (acc.count - 1) * stride + elem_bytes)
    assert required_bytes <= view.byteLength, (
        f"accessor {accessor_index} exceeds bufferView {acc.bufferView}: {required_bytes} > {view.byteLength}"
    )
    assert view_offset + view.byteLength <= len(blob), (
        f"bufferView {acc.bufferView} exceeds binary blob length {len(blob)}"
    )
    rows: list[tuple[Any, ...]] = []
    base = view_offset + acc_offset
    fmt = f"<{width}{code}"
    for idx in range(acc.count):
        pos = base + idx * stride
        rows.append(struct.unpack_from(fmt, blob, pos))
    return acc, rows


# --------------------------------------------------------------------------- 1. discovery


@pytest.mark.parametrize("unit_rel", UNIT_IDS)
def test_expected_unit_discovery(unit_rel: str) -> None:
    """Every expected unit exists on disk unless explicitly listed in KNOWN_MISSING_UNITS."""
    discovered = discover_units()
    if unit_rel in KNOWN_MISSING_UNITS:
        if unit_rel in discovered:
            pytest.fail(f"unit {unit_rel!r} is in KNOWN_MISSING_UNITS but exists on disk")
        pytest.skip(KNOWN_MISSING_UNITS[unit_rel])
    assert unit_rel in discovered, f"expected reference unit {unit_rel!r} is missing under {REFERENCE}"


def test_no_unexpected_units_or_stale_known_missing() -> None:
    """No unexpected reference_run/1 units exist, and KNOWN_MISSING_UNITS keys are valid."""
    discovered = discover_units()
    unexpected = sorted(set(discovered) - set(EXPECTED_UNITS))
    assert not unexpected, f"unexpected reference units on disk: {unexpected}"
    unknown_keys = sorted(set(KNOWN_MISSING_UNITS) - set(EXPECTED_UNITS))
    assert not unknown_keys, f"KNOWN_MISSING_UNITS names unknown units: {unknown_keys}"
    present_marked_missing = sorted(set(KNOWN_MISSING_UNITS) & set(discovered))
    assert not present_marked_missing, (
        f"KNOWN_MISSING_UNITS lists units that exist on disk: {present_marked_missing}"
    )


# --------------------------------------------------------------------------- 2. provenance


@pytest.mark.parametrize("unit_rel", UNIT_IDS)
def test_unit_run_provenance_and_criteria(unit_rel: str) -> None:
    """Every unit run.json carries valid provenance, deck alignment, no leaks, and consistent criteria."""
    unit_dir = require_unit(unit_rel)
    expected_engine, deck_filename = EXPECTED_UNITS[unit_rel]
    deck = load_deck(deck_filename)
    run_path = unit_dir / "run.json"
    record = read_json(run_path)

    missing_keys = sorted(REQUIRED_UNIT_RUN_KEYS - set(record))
    assert not missing_keys, f"{unit_rel}/run.json lacks keys: {missing_keys}"
    assert record["record_format"] == RUN_RECORD_FORMAT
    assert record["schema_version"] == SCHEMA_VERSION
    assert record["provenance"] == PROVENANCE
    assert record["generator"] == GENERATOR_ID
    assert record["status"] == "completed"

    expected_case_id = unit_rel.split("/", 1)[0]
    assert record["case_id"] == deck["case_id"] == expected_case_id
    assert record["solver"] == expected_engine
    assert isinstance(record["solver_version"], str) and record["solver_version"].strip()
    assert SOLVER_VERSION_REGEXES[expected_engine].search(record["solver_version"]), (
        f"{unit_rel}: solver_version {record['solver_version']!r} does not match pinned "
        f"{PINNED_SOLVER_VERSIONS[expected_engine]!r}"
    )
    assert isinstance(record["solver_version_source"], str) and record["solver_version_source"].strip()
    assert isinstance(record["platform"], str) and record["platform"].strip()
    assert isinstance(record["host"], dict)
    assert set(record["host"]) <= {"logical_cpus", "machine", "os", "processor", "ram_gb"}

    assert record["deck_file"] == f"benchmarks/decks/{deck_filename}"
    assert record["deck_hash"] == deck["deck_hash"]
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", record["date"]) is not None
    datetime.date.fromisoformat(record["date"])
    assert isinstance(record["started"], str) and record["started"].endswith("Z")
    assert isinstance(record["timestamp"], str) and record["timestamp"].endswith("Z")

    deck_run = GEN.deck_run_entry(deck, expected_engine, record["deck_run_id"])
    deck_levels = {entry["level"]: entry["mesh_settings"] for entry in deck_run["mesh_levels"]}

    mesh_level = record["mesh_level"]
    mesh_levels = record["mesh_levels"]
    assert mesh_level in mesh_levels, f"{unit_rel}: mesh_level {mesh_level!r} not in mesh_levels"
    assert record["reported_level_is_deck_reported_level"] is (mesh_level == "finer_2")
    assert record["mesh_settings"] == deck_levels[mesh_level]
    assert record["measured_quantities"] == mesh_levels[mesh_level]["measured_quantities"]

    for level, level_rec in mesh_levels.items():
        assert level in deck_levels, f"{unit_rel}: unexpected mesh level {level!r}"
        lacking = sorted(REQUIRED_LEVEL_KEYS - set(level_rec))
        assert not lacking, f"{unit_rel} mesh_levels[{level!r}] lacks keys: {lacking}"
        assert level_rec["mesh_settings"] == deck_levels[level]
        expected_ms_hash = hashlib.sha256(
            serialize.canonical_bytes(level_rec["mesh_settings"])
        ).hexdigest()
        assert level_rec["mesh_settings_hash"] == expected_ms_hash
        assert level_rec["exit_code"] == 0
        assert level_rec["raw_files"], f"{unit_rel} mesh_levels[{level!r}] has no raw_files"
        for rel in level_rec["raw_files"]:
            assert (unit_dir / rel).is_file(), f"{unit_rel}: missing raw file {rel}"

    for out_key, out_rel in record["outputs"].items():
        assert (unit_dir / out_rel).is_file(), f"{unit_rel}: missing output {out_key} -> {out_rel}"

    _assert_no_machine_paths(record, unit_rel)
    _assert_command_lines_sanitized(record["command_lines"], unit_rel)
    for level, level_rec in mesh_levels.items():
        _assert_command_lines_sanitized([level_rec["command_line"]], f"{unit_rel}:{level}")

    _assert_pass_criteria(record, deck, unit_rel, {name: mesh_level for name in record["measured_quantities"]})

    for check in record["convergence"]["checks"]:
        if check["status"] == "evaluated":
            assert check["finer_1"] is not None and check["finer_2"] is not None
            assert check["passed"] is (float(check["change"]) <= float(check["max_change"]))
        else:
            assert check["status"] == "not_evaluated"
            assert check["passed"] is None


@pytest.mark.parametrize("unit_rel", UNIT_IDS)
def test_unit_mesh_levels_are_complete_or_explained(unit_rel: str) -> None:
    """A unit reports the deck level finer_2, or says which levels it could not complete and why."""
    unit_dir = require_unit(unit_rel)
    engine, deck_filename = EXPECTED_UNITS[unit_rel]
    deck = load_deck(deck_filename)
    record = read_json(unit_dir / "run.json")
    deck_run = GEN.deck_run_entry(deck, engine, record["deck_run_id"])
    deck_levels = {entry["level"]: entry["mesh_settings"] for entry in deck_run["mesh_levels"]}
    not_completed = record["mesh_levels_not_completed"]
    assert isinstance(not_completed, dict)
    assert not set(not_completed) & set(record["mesh_levels"]), "a level is both completed and not completed"

    for level, entry in not_completed.items():
        assert level in deck_levels
        assert isinstance(entry["reason"], str) and entry["reason"].strip()
        assert "measured_quantities" not in entry, f"{unit_rel}: not-completed level {level} carries results"
        assert entry.get("mesh_settings", deck_levels[level]) == deck_levels[level]
        for rel in entry.get("raw_files", []):
            assert (unit_dir / rel).is_file(), f"{unit_rel}: missing raw file {rel}"
        assert any(level in note and entry["reason"] in note for note in record["notes"]), (
            f"{unit_rel}: the notes do not repeat why level {level} was not completed")

    known = KNOWN_INCOMPLETE_UNITS.get(unit_rel)
    if known is None:
        assert record["mesh_level"] == "finer_2", (
            f"{unit_rel} reports {record['mesh_level']}, not the deck's reporting level; "
            "regenerate it or list it in KNOWN_INCOMPLETE_UNITS with the reason")
        assert not_completed == {}
        assert {"finer_1", "finer_2"} <= set(record["mesh_levels"])
        # Every convergence limit on a quantity this unit measures was evaluated, with a pass or a fail.
        own = set(record["measured_quantities"])
        limit_ids = {limit["quantity_id"] for limit in deck["convergence"]["limits"]}
        own_checks = [check for check in record["convergence"]["checks"] if check["quantity_id"] in own]
        assert {check["quantity_id"] for check in own_checks} == limit_ids & own
        for check in own_checks:
            assert check["status"] == "evaluated" and isinstance(check["passed"], bool), check["quantity_id"]
            assert check["finer_1"] == record["mesh_levels"]["finer_1"]["measured_quantities"][check["quantity_id"]]
            assert check["finer_2"] == record["mesh_levels"]["finer_2"]["measured_quantities"][check["quantity_id"]]
        # A limit that stays unevaluated belongs to a quantity of another engine of the same case (the
        # deck's limits cover all its engines); only then is the unit's three-valued verdict null, and
        # the case summary carries the checks of all engines.
        foreign = limit_ids - own
        assert set(record["verdict"]["convergence_not_evaluated"]) == foreign
        own_failed = sorted(check["quantity_id"] for check in own_checks if check["passed"] is False)
        assert record["verdict"]["convergence_failed"] == own_failed
        if own_failed:
            assert record["verdict"]["convergence_passed"] is False
        elif foreign:
            assert "/runs/" in unit_rel, f"{unit_rel}: a single-engine case leaves a convergence limit unevaluated"
            assert record["verdict"]["convergence_passed"] is None
        else:
            assert record["verdict"]["convergence_passed"] is True
        return
    assert record["mesh_level"] == known["reported_level"], (
        f"{unit_rel} now reports {record['mesh_level']}; update KNOWN_INCOMPLETE_UNITS")
    assert record["reported_level_is_deck_reported_level"] is False
    assert set(not_completed) == set(known["not_completed"]), (
        f"{unit_rel}: levels not completed are {sorted(not_completed)}; update KNOWN_INCOMPLETE_UNITS")
    for level, phrases in known["not_completed"].items():
        for phrase in phrases:
            assert phrase in not_completed[level]["reason"], (
                f"{unit_rel} level {level}: reason {not_completed[level]['reason']!r} does not mention {phrase!r}")
    for level, entry in not_completed.items():
        if "memory guard" not in entry["reason"]:
            continue
        # The reason must name the guard condition that fired, and a machine-wide
        # stop must not be presented as the level exceeding the host.
        raw = read_json(unit_dir / "raw" / level / "raw_result.json")
        memory = raw["memory"]
        assert raw["stop_reason"] in entry["reason"]
        process_above_ceiling = max(memory["peak_rss_mb"], memory["peak_private_mb"]) > memory["ram_ceiling_mb"]
        if process_above_ceiling:
            assert "above the RAM ceiling" in raw["stop_reason"]
        else:
            assert raw["stop_reason"] == "machine out of available memory"
            assert memory["min_system_available_mb"] < memory["system_available_floor_mb"]
            assert "does not show that the level exceeds the host" in entry["reason"]
            assert f"{memory['peak_private_mb']:.0f} MB" in entry["reason"]
    assert record["verdict"]["convergence_passed"] is None
    assert all(check["status"] == "not_evaluated" for check in record["convergence"]["checks"]
               if check["quantity_id"] in record["measured_quantities"])


def test_known_incomplete_units_table_is_valid() -> None:
    """KNOWN_INCOMPLETE_UNITS names expected units only and never a missing one."""
    assert set(KNOWN_INCOMPLETE_UNITS) <= set(EXPECTED_UNITS)
    assert not set(KNOWN_INCOMPLETE_UNITS) & set(KNOWN_MISSING_UNITS)
    for unit_rel, known in KNOWN_INCOMPLETE_UNITS.items():
        assert known["reported_level"] in ("base", "finer_1")
        assert "finer_2" in known["not_completed"] and known["why"].strip(), unit_rel
        assert all(isinstance(phrases, tuple) and phrases for phrases in known["not_completed"].values())
        # No recorded stop is a measured limit of the host; the table must not say so.
        assert "host limit" in known["why"] and known["why"].startswith(("A session rule", "Not shown")), unit_rel


# --------------------------------------------------------------------------- 3. case summary


def test_patch_case_summary() -> None:
    """Case summary of rf3d_patch_2g4 matches its deck and the sub-run units on disk."""
    case_dir = REFERENCE / "rf3d_patch_2g4"
    summary_path = case_dir / "run.json"
    assert summary_path.is_file()
    summary = read_json(summary_path)
    assert summary_path.read_bytes() == serialize.canonical_bytes(summary)

    deck = load_deck("03_patch.json")
    assert summary["record_format"] == CASE_RECORD_FORMAT
    assert summary["schema_version"] == SCHEMA_VERSION
    assert summary["provenance"] == PROVENANCE
    assert summary["generator"] == GENERATOR_ID
    assert summary["case_id"] == "rf3d_patch_2g4"
    assert summary["deck_file"] == "benchmarks/decks/03_patch.json"
    assert summary["deck_hash"] == deck["deck_hash"]

    sub_dirs = sorted(
        p.name for p in (case_dir / "runs").iterdir() if p.is_dir() and not p.name.startswith(".")
    )
    assert summary["engines_present"] == sub_dirs
    assert summary["engines_expected"] == sorted({run["engine"] for run in deck["runs"]})
    assert set(summary["sub_runs"]) == set(sub_dirs)

    union_measured: dict[str, Any] = {}
    quantity_levels: dict[str, str] = {}
    for engine in sub_dirs:
        sub_entry = summary["sub_runs"][engine]
        expected_rel = f"runs/{engine}/run.json"
        assert sub_entry["path"] == expected_rel
        sub_path = case_dir / expected_rel
        assert sub_path.is_file()
        assert sub_entry["sha256"] == sha256_file(sub_path)
        sub_record = read_json(sub_path)
        assert sub_entry["solver"] == sub_record["solver"] == engine
        assert sub_entry["solver_version"] == sub_record["solver_version"]
        assert sub_entry["mesh_level"] == sub_record["mesh_level"]
        assert sub_entry["measured_quantities"] == sub_record["measured_quantities"]
        assert sub_entry["mesh_levels_not_completed"] == {
            level: entry["reason"] for level, entry in sub_record["mesh_levels_not_completed"].items()
        }
        union_measured.update(sub_record["measured_quantities"])
        quantity_levels.update({name: sub_record["mesh_level"] for name in sub_record["measured_quantities"]})
        deviations = sub_record["details"].get("deck_deviations", [])
        assert sub_entry["deck_deviations"] == [
            {"id": item["id"], "deck": item["deck"], "effect_measured": item["effect_measured"]}
            for item in deviations
        ]

    assert summary["measured_quantities"] == union_measured
    # The cross-engine criteria compare each engine's reported level; the summary must say
    # whether that is the deck's reporting level for every engine.
    comparison = summary["comparison"]
    assert comparison["deck_reported_level"] == "finer_2"
    assert comparison["reported_level_by_engine"] == {
        engine: summary["sub_runs"][engine]["mesh_level"] for engine in sub_dirs
    }
    assert comparison["all_engines_at_deck_reported_level"] is all(
        level == "finer_2" for level in comparison["reported_level_by_engine"].values()
    )
    assert comparison["engines_with_deck_deviations"] == sorted(
        engine for engine in sub_dirs if summary["sub_runs"][engine]["deck_deviations"])
    _assert_pass_criteria(summary, deck, "rf3d_patch_2g4", quantity_levels)
    if not comparison["all_engines_at_deck_reported_level"]:
        # No engine pair is at the deck's level: the cross-engine criteria are not verdicts.
        by_id = {item["id"]: item for item in summary["pass_criteria"]}
        for criterion_id in ("pass_f0_parity", "pass_gain_parity"):
            if by_id[criterion_id]["status"] != "not_evaluated":
                assert by_id[criterion_id]["passed"] is None
                assert by_id[criterion_id]["status"] == "evaluated_below_reported_level"
        assert summary["verdict"]["blocking_criteria_passed"] is not True
    _assert_no_machine_paths(summary, "rf3d_patch_2g4/run.json")


# --------------------------------------------------------------------------- 4. manifest


def test_manifest_matches_tree_and_generator() -> None:
    """fixtures/reference/manifest.json is canonical, complete, sorted, and matches build_manifest."""
    manifest_path = REFERENCE / "manifest.json"
    assert manifest_path.is_file()
    raw = manifest_path.read_bytes()
    manifest = serialize.loads(raw)
    assert raw == serialize.canonical_bytes(manifest), "manifest.json is not canonical JSON"

    assert set(manifest) == {"files", "generator", "provenance", "schema_version", "tier", "units"}
    assert manifest["generator"] == GENERATOR_ID
    assert manifest["provenance"] == PROVENANCE
    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["tier"] == "reference"

    entries = manifest["files"]
    paths = [entry["path"] for entry in entries]
    assert paths == sorted(paths), "manifest entries must be sorted by path"
    assert len(set(paths)) == len(paths), "manifest paths must be unique"

    on_disk: set[str] = set()
    for case_dir in sorted(p for p in REFERENCE.iterdir() if p.is_dir() and not p.name.startswith(".")):
        for file_path in case_dir.rglob("*"):
            if file_path.is_file():
                rel = file_path.relative_to(REFERENCE)
                if not any(part.startswith(".") for part in rel.parts):
                    on_disk.add(rel.as_posix())

    assert set(paths) == on_disk, "manifest paths must equal files on disk under case directories"
    assert "manifest.json" not in set(paths) and "README.md" not in set(paths)
    top_level_files = sorted(p.name for p in REFERENCE.iterdir() if p.is_file() and not p.name.startswith("."))
    assert top_level_files == ["README.md", "manifest.json"], (
        f"unexpected files directly under fixtures/reference: {top_level_files}")

    for entry in entries:
        assert set(entry) == {
            "case_id",
            "generator",
            "path",
            "provenance",
            "schema_version",
            "sha256",
            "size_bytes",
        }
        assert entry["provenance"] == PROVENANCE
        assert entry["generator"] == GENERATOR_ID
        assert entry["schema_version"] == SCHEMA_VERSION
        assert entry["case_id"] == entry["path"].split("/", 1)[0]
        target = REFERENCE / entry["path"]
        assert entry["sha256"] == sha256_file(target)
        assert entry["size_bytes"] == target.stat().st_size

    rebuilt = GEN.build_manifest(REFERENCE)
    assert manifest == rebuilt
    assert raw == serialize.canonical_bytes(rebuilt)


def test_manifest_units_table_names_every_case_module() -> None:
    """manifest.json "units" lists every case module of the generator, present or absent, with the reason."""
    manifest = read_json(REFERENCE / "manifest.json")
    units = {entry["unit"]: entry for entry in manifest["units"]}
    assert len(units) == len(manifest["units"])
    discovered_modules = {
        info.unit_dir(REFERENCE).relative_to(REFERENCE).as_posix(): info
        for modules in GEN.discover_cases().values()
        for info in modules
    }
    assert set(units) == set(discovered_modules) == set(EXPECTED_UNITS), (
        "the manifest units, the generator's case modules and EXPECTED_UNITS must name the same units")
    on_disk = discover_units()
    for unit_rel, entry in units.items():
        engine, deck_filename = EXPECTED_UNITS[unit_rel]
        assert entry["engine"] == engine and entry["deck_file"] == f"benchmarks/decks/{deck_filename}"
        assert entry["case_id"] == unit_rel.split("/", 1)[0]
        assert entry["present"] is (unit_rel in on_disk)
        if not entry["present"]:
            assert unit_rel in KNOWN_MISSING_UNITS, f"unit {unit_rel} is absent and not in KNOWN_MISSING_UNITS"
            assert entry["reason"].strip()
            continue
        assert unit_rel not in KNOWN_MISSING_UNITS
        record = read_json(on_disk[unit_rel] / "run.json")
        assert entry["solver_version"] == record["solver_version"]
        assert entry["mesh_level"] == record["mesh_level"]
        assert entry["mesh_levels_run"] == sorted(record["mesh_levels"])
        assert entry["mesh_levels_not_completed"] == {
            level: item["reason"] for level, item in record["mesh_levels_not_completed"].items()
        }
        assert entry["reported_level_is_deck_reported_level"] is record["reported_level_is_deck_reported_level"]
        assert entry["blocking_criteria_passed"] is record["verdict"]["blocking_criteria_passed"]
        assert entry["convergence_passed"] is record["verdict"]["convergence_passed"]
        assert set(entry["mesh_levels_not_completed"]) == set(
            KNOWN_INCOMPLETE_UNITS.get(unit_rel, {}).get("not_completed", {}))


def test_case_directories_stay_small() -> None:
    """Each case directory keeps solver input and output below the documented size limit."""
    for case_dir in sorted(p for p in REFERENCE.iterdir() if p.is_dir() and not p.name.startswith(".")):
        total = sum(path.stat().st_size for path in case_dir.rglob("*") if path.is_file())
        assert total <= CASE_SIZE_LIMIT_BYTES, f"{case_dir.name} holds {total} bytes"


def _copy_case(tmp_path: Path, case_id: str) -> Path:
    """Copy one case directory of the fixture tree into ``tmp_path`` and return the copy."""
    require_unit({"rf3d_patch_2g4": "rf3d_patch_2g4/runs/emerge"}.get(case_id, case_id))
    target = tmp_path / case_id
    shutil.copytree(REFERENCE / case_id, target)
    return target


def test_manifest_rebuilds_cleanly_in_tmp_path(tmp_path: Path) -> None:
    """Exercise write_manifest into tmp_path only, confirming dot-files and README are excluded."""
    case_dir = _copy_case(tmp_path, "wire_dipole_halfwave")
    (case_dir / ".staging_tmp").write_bytes(b"ignored")
    (tmp_path / ".hidden_dir").mkdir()
    (tmp_path / ".hidden_dir" / "x.json").write_bytes(b"{}\n")
    (tmp_path / "README.md").write_bytes(b"# ignore\n")

    written = GEN.write_manifest(tmp_path)
    assert written == tmp_path / "manifest.json"
    parsed = read_json(written)
    expected = sorted(
        path.relative_to(REFERENCE).as_posix()
        for path in (REFERENCE / "wire_dipole_halfwave").rglob("*") if path.is_file()
    )
    assert [entry["path"] for entry in parsed["files"]] == expected
    assert written.read_bytes() == serialize.canonical_bytes(parsed)
    reference_manifest = read_json(REFERENCE / "manifest.json")
    assert parsed["files"] == [entry for entry in reference_manifest["files"]
                               if entry["case_id"] == "wire_dipole_halfwave"]


def test_every_fixture_file_is_named_by_a_run_record() -> None:
    """No file under fixtures/reference/ lies outside what the run records name (outputs, raw files, artifacts)."""
    assert GEN.tree_problems(REFERENCE) == []
    for unit_rel, unit_dir in discover_units().items():
        named = GEN.unit_named_files(unit_dir)
        on_disk = {path.relative_to(unit_dir).as_posix() for path in unit_dir.rglob("*") if path.is_file()}
        assert on_disk == named, f"{unit_rel}: files on disk and files named by the records differ"


@pytest.mark.parametrize("stale_rel", [
    "wire_dipole_halfwave/outputs/old_result.json",   # left over inside a unit
    "wire_dipole_halfwave/raw/finer_3/dipole.out",     # a level the record does not know
    "rf3d_patch_2g4/outputs/sparam.json",              # older single-directory layout of a multi-engine case
    "rf3d_patch_2g4/runs/palace/run.json",             # sub-run of an engine without a case module
    "unknown_case/run.json",                           # directory no case module produces
])
def test_manifest_refuses_a_file_no_run_record_names(tmp_path: Path, stale_rel: str) -> None:
    """A stale or hand-placed file is not stamped: build_manifest and --manifest-only fail and name it."""
    for case_id in ("wire_dipole_halfwave", "rf3d_patch_2g4"):
        _copy_case(tmp_path, case_id)
    GEN.write_manifest(tmp_path)  # the clean copy is accepted
    before = (tmp_path / "manifest.json").read_bytes()
    stale = tmp_path / stale_rel
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_bytes(b"{}\n")
    with pytest.raises(GEN.CaseTreeError, match=re.escape(stale_rel)):
        GEN.build_manifest(tmp_path)
    assert GEN.main(["--manifest-only", "--out", str(tmp_path)]) == 1
    assert (tmp_path / "manifest.json").read_bytes() == before, "a refused manifest must not be rewritten"


def test_manifest_refuses_a_missing_named_file(tmp_path: Path) -> None:
    """A file that a run record names but that is gone is reported as well."""
    case_dir = _copy_case(tmp_path, "wire_dipole_halfwave")
    (case_dir / "raw" / "base" / "dipole.out").unlink()
    with pytest.raises(GEN.CaseTreeError, match="wire_dipole_halfwave/raw/base/dipole.out: named by"):
        GEN.build_manifest(tmp_path)


def _patch_emerge_info() -> Any:
    (info,) = [item for item in GEN.discover_cases()["rf3d_patch_2g4"] if item.engine == "emerge"]
    return info


@pytest.mark.parametrize("stale_rel, expected", [
    ("rf3d_patch_2g4/outputs/sparam.json", "not part of the layout"),
    ("rf3d_patch_2g4/mesh.glb", "not part of the layout"),
    ("rf3d_patch_2g4/runs/palace/run.json", "not a sub-run directory of an engine of the deck"),
    ("rf3d_patch_2g4/runs/notes.txt", "not a sub-run directory of an engine of the deck"),
])
def test_per_engine_regeneration_refuses_stale_files_before_solving(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stale_rel: str, expected: str
) -> None:
    """Regenerating one engine of a multi-engine case stops before the solve when the case directory holds strays."""
    case_dir = _copy_case(tmp_path, "rf3d_patch_2g4")
    stale = tmp_path / stale_rel
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_bytes(b"{}\n")
    info = _patch_emerge_info()

    def must_not_run(ctx: Any) -> None:
        raise AssertionError("the solver was launched although the case directory holds stray files")

    monkeypatch.setattr(info.module, "run_case", must_not_run)
    before = {path.relative_to(case_dir).as_posix(): sha256_file(path)
              for path in case_dir.rglob("*") if path.is_file()}
    with pytest.raises(GEN.CaseTreeError, match=expected):
        GEN.generate_unit(info, out_root=tmp_path, mesh_level=None, timeout_s=None, keep_work=False)
    after = {path.relative_to(case_dir).as_posix(): sha256_file(path)
             for path in case_dir.rglob("*") if path.is_file()}
    assert after == before, "a refused regeneration must leave the tree unchanged"


def test_per_engine_regeneration_refuses_a_sibling_of_another_deck_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sibling sub-run that would make the case summary fail is found before the solve, not after the swap."""
    case_dir = _copy_case(tmp_path, "rf3d_patch_2g4")
    sibling = case_dir / "runs" / "openems" / "run.json"
    record = read_json(sibling)
    record["deck_hash"] = "0" * 64
    sibling.write_bytes(serialize.canonical_bytes(record))
    info = _patch_emerge_info()
    monkeypatch.setattr(info.module, "run_case", lambda ctx: pytest.fail("the solver was launched"))
    emerge_before = sha256_file(case_dir / "runs" / "emerge" / "run.json")
    with pytest.raises(GEN.CaseTreeError, match="another deck revision"):
        GEN.generate_unit(info, out_root=tmp_path, mesh_level=None, timeout_s=None, keep_work=False)
    assert sha256_file(case_dir / "runs" / "emerge" / "run.json") == emerge_before
    deck = load_deck("03_patch.json")
    assert GEN.case_tree_problems(REFERENCE, "rf3d_patch_2g4", deck) == []


def test_summary_failure_after_the_swap_is_reported_truthfully(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """If the case summary cannot be rebuilt after a sub-run was replaced, no stale summary stays and the message says so."""
    case_dir = _copy_case(tmp_path, "rf3d_patch_2g4")
    info = _patch_emerge_info()
    swapped: list[Path] = []

    def fake_replace(target: Path, build: Any, *, failed_dir: Any = None) -> None:
        swapped.append(target)  # stands for a completed solve and swap; no solver is launched in a test

    def failing_summary(*args: Any, **kwargs: Any) -> Path:
        raise ValueError("summary cannot be built")

    monkeypatch.setattr(GEN, "replace_directory", fake_replace)
    monkeypatch.setattr(GEN, "write_case_summary", failing_summary)
    monkeypatch.setattr(GEN, "discover_cases", lambda: {"rf3d_patch_2g4": [info]})
    assert (case_dir / "run.json").is_file()
    with pytest.raises(GEN.CaseSummaryError, match="was replaced by the new run"):
        GEN.generate_unit(info, out_root=tmp_path, mesh_level=None, timeout_s=None, keep_work=False)
    assert swapped == [case_dir / "runs" / "emerge"]
    assert not (case_dir / "run.json").exists(), "the summary of the replaced sub-run must not survive"

    shutil.copyfile(REFERENCE / "rf3d_patch_2g4" / "run.json", case_dir / "run.json")
    exit_code = GEN.main(["--case", "rf3d_patch_2g4", "--engine", "emerge", "--out", str(tmp_path)])
    stderr = capsys.readouterr().err
    assert exit_code == 1
    assert "the unit directory WAS replaced" in stderr
    assert "left unchanged" not in stderr
    assert not (case_dir / "run.json").exists()


# --------------------------------------------------------------------------- 5. payloads


def test_run_records_are_canonical_json() -> None:
    """Every run.json under fixtures/reference/ equals serialize.canonical_bytes of its parsed data."""
    run_files = sorted(REFERENCE.rglob("run.json"))
    assert run_files
    for path in run_files:
        raw = path.read_bytes()
        parsed = serialize.loads(raw)
        assert raw == serialize.canonical_bytes(parsed), f"{path.relative_to(ROOT)} is not canonical JSON"


@pytest.mark.parametrize("unit_rel", UNIT_IDS)
def test_result_payloads_validate_canonical_and_consistent(unit_rel: str) -> None:
    """outputs/*.json validate with wire.validate_results_payload, are canonical, and have consistent shapes."""
    unit_dir = require_unit(unit_rel)
    engine, deck_filename = EXPECTED_UNITS[unit_rel]
    deck = load_deck(deck_filename)
    record = read_json(unit_dir / "run.json")
    deck_run = GEN.deck_run_entry(deck, engine, record["deck_run_id"])

    outputs_dir = unit_dir / "outputs"
    json_files = sorted(outputs_dir.glob("*.json"))
    assert json_files, f"{unit_rel}: no payload JSON files under outputs/"
    queries = {p.stem for p in json_files}
    assert "sparam" in queries

    for json_path in json_files:
        query = json_path.stem
        raw_bytes = json_path.read_bytes()
        data = serialize.loads(raw_bytes)
        model = wire.validate_results_payload(query, data)
        assert raw_bytes == serialize.canonical_bytes(data), f"{unit_rel}/outputs/{json_path.name} not canonical"
        assert raw_bytes == serialize.canonical_bytes(model), f"{unit_rel}/outputs/{json_path.name} model not canonical"

        if query == "sparam":
            assert isinstance(model, wire.SparamPayload)
            n_freqs = len(model.freqs_hz)
            n_ports = model.n_ports
            assert n_freqs == deck_run["f_points"]
            assert model.freqs_hz[0] == pytest.approx(float(deck_run["f_start_hz"]), rel=1e-12)
            assert model.freqs_hz[-1] == pytest.approx(float(deck_run["f_stop_hz"]), rel=1e-12)
            assert all(a < b for a, b in zip(model.freqs_hz, model.freqs_hz[1:]))
            assert len(model.z0_ohm) == n_ports
            assert len(model.s_re) == n_freqs and len(model.s_im) == n_freqs
            assert all(len(mat) == n_ports and all(len(row) == n_ports for row in mat) for mat in model.s_re)
            assert all(len(mat) == n_ports and all(len(row) == n_ports for row in mat) for mat in model.s_im)
        elif query == "radiation":
            assert isinstance(model, wire.RadiationPayload)
            assert len(model.gain_dbi) == len(model.theta_rad) >= 1
            assert len(model.phi_rad) >= 1
            assert all(len(row) == len(model.phi_rad) for row in model.gain_dbi)
            assert model.peak_gain_dbi == max(max(row) for row in model.gain_dbi)
            assert model.theta_rad == sorted(model.theta_rad)
            assert model.phi_rad == sorted(model.phi_rad)
            assert 0.0 < model.efficiency <= 1.0
        elif query == "field_slice":
            assert isinstance(model, wire.FieldSlicePayload)
            assert model.nx >= 1 and model.ny >= 1
            assert model.min_val <= model.max_val


# --------------------------------------------------------------------------- 6. progress.jsonl


@pytest.mark.parametrize("unit_rel", UNIT_IDS)
def test_progress_events_match_run_contract(unit_rel: str) -> None:
    """Every progress.jsonl line parses cleanly with contiguous seq, matching run_id, one complete event, and valid artifacts."""
    unit_dir = require_unit(unit_rel)
    record = read_json(unit_dir / "run.json")
    progress_path = unit_dir / "progress.jsonl"
    raw = progress_path.read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw

    lines = raw.decode("utf-8").splitlines()
    assert lines, f"{unit_rel}/progress.jsonl is empty"
    events = [run_contract.parse_event_line(line) for line in lines]

    assert [event.seq for event in events] == list(range(len(events)))
    assert {event.run_id for event in events} == {record["deck_run_id"]}
    assert isinstance(events[-1], run_contract.CompleteEvent)
    assert sum(isinstance(event, run_contract.CompleteEvent) for event in events) == 1
    assert events[-1].status == "completed"

    for event in events:
        if isinstance(event, run_contract.ArtifactEvent):
            target = unit_dir / event.rel_path
            assert target.is_file(), f"{unit_rel}: missing artifact {event.rel_path}"
            if event.sha256 is not None:
                assert event.sha256 == sha256_file(target)
            if event.size_bytes is not None:
                assert event.size_bytes == target.stat().st_size


# --------------------------------------------------------------------------- 7. Touchstone


@pytest.mark.parametrize("unit_rel", UNIT_IDS)
def test_touchstone_matches_sparam_payload(unit_rel: str) -> None:
    """Touchstone .s1p/.s2p option line, comments, R impedance, and S-parameters match sparam.json."""
    unit_dir = require_unit(unit_rel)
    sparam = wire.validate_results_payload("sparam", read_json(unit_dir / "outputs" / "sparam.json"))
    assert isinstance(sparam, wire.SparamPayload)
    n_ports = sparam.n_ports
    assert n_ports in (1, 2)
    assert all(z == sparam.z0_ohm[0] for z in sparam.z0_ohm)

    ts_path = unit_dir / "outputs" / f"sparam.s{n_ports}p"
    assert ts_path.is_file(), f"{unit_rel}: missing Touchstone file {ts_path.name}"
    raw = ts_path.read_bytes()
    assert b"\r" not in raw and raw.endswith(b"\n")

    lines = raw.decode("ascii").splitlines()
    option_lines: list[str] = []
    data_rows: list[list[float]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("!"):
            continue
        if stripped.startswith("#"):
            option_lines.append(stripped)
            continue
        data_rows.append([float(tok) for tok in stripped.split()])

    assert len(option_lines) == 1, f"{unit_rel}: expected one option line, got {option_lines!r}"
    opt_match = re.fullmatch(r"#\s+Hz\s+S\s+RI\s+R\s+([-+]?[0-9]+(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?)", option_lines[0])
    assert opt_match is not None, f"{unit_rel}: unexpected Touchstone option line {option_lines[0]!r}"
    assert float(opt_match.group(1)) == sparam.z0_ohm[0]

    assert len(data_rows) == len(sparam.freqs_hz)
    # 2-port Touchstone column order is S11, S21, S12, S22.
    order = [(0, 0)] if n_ports == 1 else [(0, 0), (1, 0), (0, 1), (1, 1)]
    expected_cols = 1 + 2 * len(order)
    for idx, row in enumerate(data_rows):
        assert len(row) == expected_cols
        assert row[0] == sparam.freqs_hz[idx]
        col = 1
        for out_port, in_port in order:
            assert row[col] == sparam.s_re[idx][out_port][in_port]
            assert row[col + 1] == sparam.s_im[idx][out_port][in_port]
            col += 2


# --------------------------------------------------------------------------- 8. binary payloads


@pytest.mark.parametrize("unit_rel", UNIT_IDS)
def test_field_slice_f32_matches_json(unit_rel: str) -> None:
    """When field_slice.json exists, field_slice.f32 has 4*nx*ny finite float32 values matching min/max."""
    unit_dir = require_unit(unit_rel)
    json_path = unit_dir / "outputs" / "field_slice.json"
    if not json_path.is_file():
        assert unit_rel != "rf3d_wr90_waveguide", "rf3d_wr90_waveguide must provide outputs/field_slice.json"
        return

    fs = wire.validate_results_payload("field_slice", read_json(json_path))
    assert isinstance(fs, wire.FieldSlicePayload)
    f32_path = (unit_dir / fs.data_f32_path).resolve()
    assert f32_path.is_relative_to(unit_dir.resolve()) and f32_path.is_file()

    raw = f32_path.read_bytes()
    expected_count = fs.nx * fs.ny
    assert len(raw) == 4 * expected_count
    values = struct.unpack(f"<{expected_count}f", raw)
    assert all(math.isfinite(v) for v in values)

    min_f32 = struct.unpack("<f", struct.pack("<f", fs.min_val))[0]
    max_f32 = struct.unpack("<f", struct.pack("<f", fs.max_val))[0]
    assert min(values) == min_f32
    assert max(values) == max_f32


@pytest.mark.parametrize("unit_rel", UNIT_IDS)
def test_mesh_glb_structure_and_accessors(unit_rel: str) -> None:
    """Every mesh.glb loads as glTF 2.0 with valid accessors, buffer views, indices, and _FACE_ID."""
    unit_dir = require_unit(unit_rel)
    glb_path = unit_dir / "mesh.glb"
    assert glb_path.is_file(), f"{unit_rel}: missing mesh.glb"

    gltf = GLTF2.load_from_bytes(glb_path.read_bytes())
    assert gltf.asset is not None and gltf.asset.version == "2.0"
    blob = gltf.binary_blob()
    assert blob is not None and len(gltf.buffers) >= 1
    assert len(blob) == gltf.buffers[0].byteLength
    assert gltf.meshes, f"{unit_rel}/mesh.glb has no meshes"

    for acc_idx in range(len(gltf.accessors)):
        _read_glb_accessor(gltf, blob, acc_idx)

    seen_face_id = False
    for mesh in gltf.meshes:
        assert mesh.primitives, f"{unit_rel}/mesh.glb mesh {mesh.name!r} has no primitives"
        for prim in mesh.primitives:
            pos_idx = prim.attributes.POSITION
            assert pos_idx is not None
            pos_acc, _ = _read_glb_accessor(gltf, blob, pos_idx)
            assert pos_acc.count > 0

            if prim.indices is not None:
                idx_acc, idx_rows = _read_glb_accessor(gltf, blob, prim.indices)
                assert idx_acc.count > 0
                indices = [row[0] for row in idx_rows]
                assert min(indices) >= 0 and max(indices) < pos_acc.count

            face_id_idx = getattr(prim.attributes, "_FACE_ID", None)
            if face_id_idx is not None:
                seen_face_id = True
                face_acc, _ = _read_glb_accessor(gltf, blob, face_id_idx)
                assert face_acc.count == pos_acc.count

    if unit_rel == "rf3d_wr90_waveguide":
        assert seen_face_id, "rf3d_wr90_waveguide/mesh.glb must include _FACE_ID"


# --------------------------------------------------------------------------- 9. isolation


def test_contract_tier_is_isolated_from_reference() -> None:
    """Contract fixtures, contract manifest, and generate_contract.py never reference the reference tier."""
    forbidden = ("fixtures/reference", "tools/reference", '"provenance": "reference"', '"provenance":"reference"')
    binary_suffixes = {".glb", ".f32"}

    for path in sorted(CONTRACT.rglob("*")):
        if not path.is_file() or path.suffix in binary_suffixes:
            continue
        text = path.read_text(encoding="utf-8")
        for needle in forbidden:
            assert needle not in text, f"{path.relative_to(ROOT)} mentions {needle!r}"

    gen_text = CONTRACT_GENERATOR_PATH.read_text(encoding="utf-8")
    for needle in forbidden:
        assert needle not in gen_text, f"{CONTRACT_GENERATOR_PATH.relative_to(ROOT)} mentions {needle!r}"

    contract_manifest = read_json(CONTRACT / "manifest.json")
    assert contract_manifest["tier"] == "contract"
    assert contract_manifest["provenance"] == "synthetic"
    ref_root = REFERENCE.resolve()
    contract_root = CONTRACT.resolve()
    for entry in contract_manifest["files"]:
        rel = entry["path"]
        assert not rel.startswith("reference/") and "fixtures/reference" not in rel
        resolved = (CONTRACT / rel).resolve()
        assert resolved.is_relative_to(contract_root)
        assert not resolved.is_relative_to(ref_root)


# --------------------------------------------------------------------------- 10. no solver launch


def test_no_subprocess_or_solver_imports() -> None:
    """This test module never imports subprocess, and generate.py never imports a solver package."""
    test_tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    for node in ast.walk(test_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "subprocess" and not alias.name.startswith("subprocess."), (
                    "test_reference.py must not import subprocess"
                )
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert mod != "subprocess" and not mod.startswith("subprocess."), (
                "test_reference.py must not import from subprocess"
            )

    banned_solvers = {"emerge", "openems", "csxcad", "gmsh", "nec2c", "palace", "sparta"}
    gen_tree = ast.parse(GENERATOR_PATH.read_text(encoding="utf-8"))
    for node in ast.walk(gen_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".", 1)[0].lower()
                assert top not in banned_solvers, f"generate.py imports solver package {alias.name!r}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            top = node.module.split(".", 1)[0].lower()
            assert top not in banned_solvers, f"generate.py imports from solver package {node.module!r}"


def test_dipole_nec_deck_translation_is_deterministic(tmp_path: Path) -> None:
    """Rebuild the NEC-2 card deck for every dipole mesh level and match raw/<level>/dipole.nec bytes."""
    unit_dir = require_unit("wire_dipole_halfwave")
    deck = GEN.load_deck(DECKS_DIR / DIPOLE_CASE.DECK_FILE, expected_case_id=DIPOLE_CASE.CASE_ID)
    deck_hash = deck["deck_hash"]
    run = GEN.deck_run_entry(deck, DIPOLE_CASE.ENGINE)

    (geometry_name,) = run["geometry_refs"]
    (port_name,) = run["port_refs"]
    node = GEN.deck_named(deck, "geometry", geometry_name)
    port = GEN.deck_named(deck, "ports", port_name)
    wire_params = node["params"]
    wire_length = math.dist(
        (wire_params["start_x_m"], wire_params["start_y_m"], wire_params["start_z_m"]),
        (wire_params["end_x_m"], wire_params["end_y_m"], wire_params["end_z_m"]),
    )
    bbox = port["location"]["bbox_si"]
    port_point = [(lo + hi) / 2.0 for lo, hi in zip(bbox["min_m"], bbox["max_m"])]
    phase = math.radians(float(port["phase_deg"]))
    voltage = complex(port["voltage_v"] * math.cos(phase), port["voltage_v"] * math.sin(phase))
    f_start = float(run["f_start_hz"])
    f_stop = float(run["f_stop_hz"])
    f_points = int(run["f_points"])
    wavelength_m = float(deck["constants"]["c0_m_s"]) / float(deck["parameters"]["freq_hz"])
    settings_by_level = {entry["level"]: entry["mesh_settings"] for entry in run["mesh_levels"]}

    expected_segments = {"base": 21, "finer_1": 41, "finer_2": 81}
    raw_dirs = sorted(p for p in (unit_dir / "raw").iterdir() if p.is_dir())
    assert [p.name for p in raw_dirs] == ["base", "finer_1", "finer_2"]

    for level_dir in raw_dirs:
        level = level_dir.name
        count = DIPOLE_CASE.segment_count(settings_by_level[level], wire_length, wavelength_m)
        assert count == expected_segments[level]
        feed_idx = DIPOLE_CASE.feed_segment(wire_params, port_point, count)
        card_deck = DIPOLE_CASE.build_nec_deck(
            comment=f"EMEngine reference {DIPOLE_CASE.CASE_ID} deck_hash {deck_hash[:16]} mesh {level}",
            wire=wire_params,
            count=count,
            feed_index=feed_idx,
            voltage=voltage,
            f_start_hz=f_start,
            f_stop_hz=f_stop,
            f_points=f_points,
            grid=DIPOLE_CASE.PATTERN_GRID_FALLBACK,
        )
        scratch_nec = tmp_path / f"{level}.nec"
        GEN.write_text_lf(scratch_nec, card_deck, encoding="ascii")
        rebuilt_bytes = scratch_nec.read_bytes()
        assert b"\r" not in rebuilt_bytes and rebuilt_bytes.endswith(b"\n")
        assert (level_dir / "dipole.nec").read_bytes() == rebuilt_bytes


# --------------------------------------------------------------------------- 8. review 1R-08/1R-09 (2026-12-14)

CASES_DIR = ROOT / "tools" / "reference" / "cases"
SOLVER_SCRIPTS_DIR = ROOT / "tools" / "reference" / "solver_scripts"
REGISTER_PATH = ROOT / "plan" / "design" / "benchmark-reference-register.md"
WR90_CASE = _load_module_by_path("emengine_reference_case_rf3d_wr90_waveguide", CASES_DIR / "rf3d_wr90_waveguide.py")
PATCH_OPENEMS_CASE = _load_module_by_path(
    "emengine_reference_case_rf3d_patch_2g4__openems", CASES_DIR / "rf3d_patch_2g4__openems.py")
PATCH_EMERGE_CASE = _load_module_by_path(
    "emengine_reference_case_rf3d_patch_2g4__emerge", CASES_DIR / "rf3d_patch_2g4__emerge.py")


def _canonical(value: Any) -> Any:
    """``value`` as a reader of a canonical JSON file sees it (floats rounded to 12 decimals)."""
    return serialize.loads(serialize.canonical_bytes(value))


# ---- criteria below the deck's reporting level are not verdicts (finding 3)


def test_criteria_below_the_reporting_level_are_not_verdicts() -> None:
    """evaluate_pass_criteria gives passed=null for any rule that uses a quantity measured below finer_2."""
    deck = load_deck("03_patch.json")
    ref_f0 = next(ref["value"] for ref in deck["references"] if ref["id"] == "ref_f0")
    measured = {"f0_openems_hz": ref_f0 * 1.001, "f0_emerge_hz": ref_f0 * 0.999,
                "peak_gain_openems_dbi": 7.0, "peak_gain_emerge_dbi": 7.1}

    engine_of = {"f0_openems_hz": "openems", "f0_emerge_hz": "emerge",
                 "peak_gain_openems_dbi": "openems", "peak_gain_emerge_dbi": "emerge"}

    def statuses(levels: dict[str, str]) -> dict[str, tuple[str, Any]]:
        quantity_levels = {name: levels[engine_of[name]] for name in measured}
        results = GEN.evaluate_pass_criteria(deck, measured, quantity_levels=quantity_levels)
        assert all(item["rule_holds_at_evaluated_levels"] is True for item in results)
        return {item["id"]: (item["status"], item["passed"]) for item in results}

    verdict, below = ("evaluated", True), ("evaluated_below_reported_level", None)
    assert statuses({"openems": "finer_2", "emerge": "finer_2"}) == {
        "pass_f0_parity": verdict, "pass_gain_parity": verdict,
        "pass_f0_openems_vs_ref": verdict, "pass_f0_emerge_vs_ref": verdict}
    assert statuses({"openems": "finer_1", "emerge": "base"}) == {
        "pass_f0_parity": below, "pass_gain_parity": below,
        "pass_f0_openems_vs_ref": below, "pass_f0_emerge_vs_ref": below}
    assert statuses({"openems": "finer_2", "emerge": "base"}) == {
        "pass_f0_parity": below, "pass_gain_parity": below,
        "pass_f0_openems_vs_ref": verdict, "pass_f0_emerge_vs_ref": below}

    results = GEN.evaluate_pass_criteria(
        deck, measured, quantity_levels={name: "finer_1" for name in measured})
    summary = GEN.summarize_verdict(results, GEN.evaluate_convergence(deck, {}))
    assert summary["blocking_criteria_passed"] is None
    assert summary["criteria_evaluated_below_reported_level"] == sorted(item["id"] for item in results)
    assert summary["criteria_failed"] == []
    # A failing rule below the reporting level is not a recorded failure either.
    measured["f0_emerge_hz"] = ref_f0 * 0.9
    results = GEN.evaluate_pass_criteria(
        deck, measured, quantity_levels={name: "base" for name in measured})
    by_id = {item["id"]: item for item in results}
    assert by_id["pass_f0_emerge_vs_ref"]["rule_holds_at_evaluated_levels"] is False
    assert by_id["pass_f0_emerge_vs_ref"]["passed"] is None
    # The console line of such a criterion says "no verdict", never PASS or FAIL.
    printed = {item["id"]: GEN.criterion_state(item) for item in results}
    assert printed["pass_f0_emerge_vs_ref"] == (
        "NO VERDICT (below finer_2; the rule does not hold at the evaluated level)")
    assert printed["pass_gain_parity"] == "NO VERDICT (below finer_2; the rule holds at the evaluated level)"
    at_level = GEN.evaluate_pass_criteria(deck, measured, quantity_levels={name: "finer_2" for name in measured})
    assert {item["id"]: GEN.criterion_state(item) for item in at_level}["pass_f0_emerge_vs_ref"] == "FAIL"
    missing = GEN.evaluate_pass_criteria(deck, {"f0_emerge_hz": ref_f0}, quantity_levels={"f0_emerge_hz": "finer_2"})
    assert {item["id"]: GEN.criterion_state(item) for item in missing}["pass_f0_parity"] == "NOT EVALUATED"


# ---- one definition of wall time and peak memory (finding 9)


def test_convergence_with_a_zero_reported_value_does_not_divide_by_zero() -> None:
    """A relative limit with q(finer_2) = 0: change 0 when q(finer_1) is 0 too, otherwise not evaluated with a reason."""
    deck = {"convergence": {"rule": "r", "limits": [
        {"quantity_id": "q", "max_change": 0.01, "unit": "relative"},
        {"quantity_id": "a", "max_change": 0.5, "unit": "dB"},
    ]}}
    both_zero = GEN.evaluate_convergence(deck, {"finer_1": {"q": 0.0, "a": 1.0}, "finer_2": {"q": 0.0, "a": 1.2}})
    by_id = {check["quantity_id"]: check for check in both_zero["checks"]}
    assert by_id["q"]["status"] == "evaluated" and by_id["q"]["change"] == 0.0 and by_id["q"]["passed"] is True
    assert by_id["a"]["change"] == pytest.approx(0.2) and by_id["a"]["passed"] is True
    undefined = GEN.evaluate_convergence(deck, {"finer_1": {"q": 0.3, "a": 1.0}, "finer_2": {"q": 0.0, "a": 2.0}})
    by_id = {check["quantity_id"]: check for check in undefined["checks"]}
    assert by_id["q"]["status"] == "not_evaluated" and by_id["q"]["passed"] is None and by_id["q"]["change"] is None
    assert by_id["q"]["finer_1"] == 0.3 and by_id["q"]["finer_2"] == 0.0
    assert "finer_2 value is zero" in by_id["q"]["reason"]
    assert by_id["a"]["passed"] is False
    assert GEN.summarize_verdict([], undefined)["convergence_passed"] is False
    ordinary = GEN.evaluate_convergence(deck, {"finer_1": {"q": 1.01}, "finer_2": {"q": 1.0}})
    by_id = {check["quantity_id"]: check for check in ordinary["checks"]}
    assert by_id["q"]["change"] == pytest.approx(0.01) and "reason" not in by_id["q"]
    assert by_id["a"]["status"] == "not_evaluated"


def test_run_totals_count_every_launch() -> None:
    """run_totals sums solve, set-up-only and not-completed launches; the completed-level values do not."""
    levels = {"finer_1": {"wall_time_s": 100.0, "peak_rss_mb": 250.0, "setup_wall_time_s": 5.0,
                          "setup_peak_rss_mb": 300.0}}
    not_completed = {
        "finer_2": {"reason": "x", "wall_time_s": 40.0, "peak_rss_mb": 900.0},
        "finer_3": {"reason": "set-up only", "setup_wall_time_s": 9.0, "setup_peak_rss_mb": None},
    }
    assert GEN.run_totals(levels, not_completed) == {
        "peak_rss_completed_levels_mb": 250.0, "peak_rss_mb": 900.0,
        "wall_time_completed_levels_s": 100.0, "wall_time_s": 154.0}
    assert GEN.run_totals(levels) == {
        "peak_rss_completed_levels_mb": 250.0, "peak_rss_mb": 300.0,
        "wall_time_completed_levels_s": 100.0, "wall_time_s": 105.0}


@pytest.mark.parametrize("unit_rel", UNIT_IDS)
def test_run_record_and_complete_event_carry_the_same_totals(unit_rel: str) -> None:
    """run.json wall_time_s / peak_rss_mb equal the progress complete event and the sum over all launches."""
    unit_dir = require_unit(unit_rel)
    record = read_json(unit_dir / "run.json")
    last_line = (unit_dir / "progress.jsonl").read_text(encoding="utf-8").splitlines()[-1]
    complete = run_contract.parse_event_line(last_line)
    assert complete.kind == "complete"
    assert complete.wall_time_s == record["wall_time_s"]
    assert complete.peak_rss_mb == record["peak_rss_mb"]
    totals = GEN.run_totals(record["mesh_levels"], record["mesh_levels_not_completed"])
    # Peaks are a maximum of stored values: exact. Wall times are sums: the record holds the rounded
    # sum of the unrounded launch times, the test adds the stored (12-decimal) launch times, so the
    # two may differ by half a unit of the 12th decimal per launch.
    for key in ("peak_rss_mb", "peak_rss_completed_levels_mb"):
        assert record[key] == totals[key], key
    rounding = 0.5e-12 * (len(record["mesh_levels"]) + len(record["mesh_levels_not_completed"])) * 2 + 1e-12
    for key in ("wall_time_s", "wall_time_completed_levels_s"):
        assert record[key] == pytest.approx(totals[key], rel=0.0, abs=rounding), key
    assert set(totals) == {"peak_rss_mb", "peak_rss_completed_levels_mb", "wall_time_s",
                           "wall_time_completed_levels_s"}
    launches = list(record["mesh_levels"].values()) + list(record["mesh_levels_not_completed"].values())
    assert record["wall_time_s"] >= max(
        float(entry.get("wall_time_s") or 0.0) + float(entry.get("setup_wall_time_s") or 0.0) for entry in launches)
    assert record["wall_time_completed_levels_s"] <= record["wall_time_s"]


def test_write_run_record_rejects_a_complete_event_with_other_totals(tmp_path: Path) -> None:
    """A case module that puts other totals into the complete event than run_totals gives cannot write a record."""
    deck = load_deck("01_dipole.json")
    run = GEN.deck_run_entry(deck, "nec2c")
    settings = next(entry["mesh_settings"] for entry in run["mesh_levels"] if entry["level"] == "finer_2")
    levels = {"finer_2": {"mesh_settings": settings, "mesh": {}, "command_line": "x", "exit_code": 0,
                          "wall_time_s": 2.0, "peak_rss_mb": 10.0, "measured_quantities": {}, "raw_files": []}}
    not_completed = {"finer_1": {"reason": "stopped", "wall_time_s": 3.0, "peak_rss_mb": 50.0}}

    def context(name: str) -> Any:
        run_dir = tmp_path / name
        run_dir.mkdir()
        return GEN.CaseContext(
            case_id=deck["case_id"], engine="nec2c", deck=deck, deck_hash=deck["deck_hash"],
            deck_file="benchmarks/decks/01_dipole.json", run_dir=run_dir, work_dir=tmp_path,
            mesh_level=None, timeout_s=None)

    def write(ctx: Any) -> dict[str, Any]:
        return ctx.write_run_record(
            deck_run_id=run["run_id"], solver_version="x", solver_version_source="x", runtime={},
            levels=levels, reported_level="finer_2", outputs={}, levels_not_completed=not_completed)

    wrong = context("wrong")
    wrong.progress(run["run_id"]).complete("completed", 0, 2.0, 10.0)  # completed levels only
    with pytest.raises(ValueError, match="run_totals"):
        write(wrong)
    assert not (wrong.run_dir / "run.json").exists()

    right = context("right")
    totals = GEN.run_totals(levels, not_completed)
    right.progress(run["run_id"]).complete("completed", 0, totals["wall_time_s"], totals["peak_rss_mb"])
    record = write(right)
    assert (record["wall_time_s"], record["peak_rss_mb"]) == (5.0, 50.0)
    assert (record["wall_time_completed_levels_s"], record["peak_rss_completed_levels_mb"]) == (2.0, 10.0)


# ---- pinned runtime checksums (finding 10) and runtime versions (finding 11)


def test_pinned_checksum_helpers(tmp_path: Path) -> None:
    """check_pinned_sha256 and check_archive_sha256 stop on a mismatch and report what was verified."""
    blob = tmp_path / "solver.dll"
    blob.write_bytes(b"binary")
    digest = hashlib.sha256(b"binary").hexdigest()
    assert GEN.check_pinned_sha256({"a": blob}, {"a": digest}, what="t") == {"a": digest}
    with pytest.raises(RuntimeError, match="differs from the pinned value"):
        GEN.check_pinned_sha256({"a": blob}, {"a": "0" * 64}, what="t")
    with pytest.raises(ValueError):
        GEN.check_pinned_sha256({"a": blob}, {"b": digest}, what="t")

    present = GEN.check_archive_sha256(blob, digest, what="t")
    assert present["present"] is True and present["verified_at_run_time"] is True and present["sha256"] == digest
    absent = GEN.check_archive_sha256(tmp_path / "gone.zip", digest, what="t")
    assert absent["present"] is False and absent["verified_at_run_time"] is False and absent["sha256"] is None
    with pytest.raises(RuntimeError, match="pinned"):
        GEN.check_archive_sha256(blob, "0" * 64, what="t")


def test_record_file_check_rehashes_the_listed_files(tmp_path: Path) -> None:
    """check_record_files stops when a file listed in a RECORD is changed or missing.

    The pinned SHA-256 of a RECORD fixes the list of hashes only; a file edited
    without updating the list would pass that comparison. Both hash encodings of
    the pinned EMerge runtime (URL-safe base64 and hexadecimal) are accepted.
    """
    site = tmp_path / "site-packages"
    (site / "pkg").mkdir(parents=True)
    (site / "pkg-1.dist-info").mkdir()
    (site / "pkg" / "a.py").write_bytes(b"alpha")
    (site / "pkg" / "b.dll").write_bytes(b"beta")
    b64 = base64.urlsafe_b64encode(hashlib.sha256(b"alpha").digest()).rstrip(b"=").decode("ascii")
    record = site / "pkg-1.dist-info" / "RECORD"
    record.write_text(
        f"pkg/a.py,sha256={b64},5\npkg/b.dll,sha256={hashlib.sha256(b'beta').hexdigest()},4\n"
        "pkg-1.dist-info/RECORD,,\npkg/__pycache__/a.cpython-312.pyc,,\n", encoding="utf-8")
    assert GEN.check_record_files(site, "pkg-1.dist-info/RECORD", what="t") == 2

    (site / "pkg" / "b.dll").write_bytes(b"BETA")
    with pytest.raises(RuntimeError, match=r"pkg/b\.dll does not have the listed sha256"):
        GEN.check_record_files(site, "pkg-1.dist-info/RECORD", what="t")
    (site / "pkg" / "b.dll").unlink()
    with pytest.raises(RuntimeError, match=r"pkg/b\.dll is missing"):
        GEN.check_record_files(site, "pkg-1.dist-info/RECORD", what="t")
    record.write_text("pkg-1.dist-info/RECORD,,\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="names no file with a hash"):
        GEN.check_record_files(site, "pkg-1.dist-info/RECORD", what="t")


def test_emerge_case_modules_rehash_the_runtime_files_before_the_first_launch() -> None:
    """Both EMerge case modules call check_record_files for every pinned RECORD, before any solver launch."""
    for name in ("rf3d_wr90_waveguide.py", "rf3d_patch_2g4__emerge.py"):
        text = (CASES_DIR / name).read_text(encoding="utf-8")
        gate = text.index("lib.check_record_files(site_packages, rel,")
        assert text[:gate].rstrip().endswith("for rel in DIST_RECORDS.values():"), name
        assert text.index("lib.check_pinned_sha256(") < gate < text.index("ctx.run_solver("), name


def test_run_records_compare_runtime_checksums_with_pins() -> None:
    """Every unit records the checksums of its solver runtime next to the pinned values, and they agree."""
    dipole = read_json(require_unit("wire_dipole_halfwave") / "run.json")["runtime"]
    assert dipole["executable_sha256"] == dipole["executable_sha256_pinned"] == DIPOLE_CASE.NEC2C_EXE_SHA256
    archive = dipole["source_tarball_check"]
    assert archive["sha256_pinned"] == DIPOLE_CASE.NEC2C_SOURCE_TARBALL_SHA256
    assert dipole["source_tarball_sha256_verified_at_run_time"] is archive["verified_at_run_time"]
    assert archive["verified_at_run_time"] is (archive["sha256"] == archive["sha256_pinned"]) is archive["present"]

    openems = read_json(require_unit("rf3d_patch_2g4/runs/openems") / "run.json")["runtime"]
    assert openems["binary_sha256"] == openems["binary_sha256_pinned"] == PATCH_OPENEMS_CASE.OPENEMS_BINARY_SHA256
    assert openems["binary_sha256_matches_pinned"] is True
    assert set(openems["binary_sha256"]) == {"openEMS.dll", "CSXCAD.dll", "nf2ff.dll"}
    archive = openems["release_zip_check"]
    assert archive["sha256_pinned"] == PATCH_OPENEMS_CASE.OPENEMS_RELEASE_ZIP_SHA256
    assert openems["release_zip_sha256_verified_at_run_time"] is archive["verified_at_run_time"]
    assert archive["verified_at_run_time"] is (archive["sha256"] == archive["sha256_pinned"]) is archive["present"]

    assert WR90_CASE.DIST_RECORD_SHA256 == PATCH_EMERGE_CASE.DIST_RECORD_SHA256
    assert WR90_CASE.DIST_RECORDS == PATCH_EMERGE_CASE.DIST_RECORDS
    for unit_rel in ("rf3d_wr90_waveguide", "rf3d_patch_2g4/runs/emerge"):
        runtime = read_json(require_unit(unit_rel) / "run.json")["runtime"]
        assert runtime["distribution_record_sha256"] == runtime["distribution_record_sha256_pinned"] \
            == PATCH_EMERGE_CASE.DIST_RECORD_SHA256, unit_rel
        assert set(runtime["distribution_record_sha256"]) == {"emerge", "gmsh", "sparta_solver"}
        assert runtime["distribution_record_sha256_matches_pinned"] is True


def test_recorded_solver_script_is_the_script_in_the_tree() -> None:
    """A unit solved through a solver-side script records that script's SHA-256, and it is the file in the tree.

    The script holds the solver set-up (geometry, port, boundary, extraction), so a
    fixture whose recorded hash differs was produced by another set-up than the one
    the repository shows: regenerate the unit after any change to its script.
    """
    scripts = {
        "rf3d_wr90_waveguide": "rf3d_wr90_waveguide_emerge.py",
        "rf3d_patch_2g4/runs/openems": "rf3d_patch_2g4_openems.py",
        "rf3d_patch_2g4/runs/emerge": "rf3d_patch_2g4_emerge.py",
    }
    assert set(scripts) == {unit for unit, (engine, _) in EXPECTED_UNITS.items() if engine != "nec2c"}
    for unit_rel, script_name in scripts.items():
        runtime = read_json(require_unit(unit_rel) / "run.json")["runtime"]
        assert runtime["solver_script"] == f"<repo>/tools/reference/solver_scripts/{script_name}", unit_rel
        assert runtime["solver_script_sha256"] == sha256_file(SOLVER_SCRIPTS_DIR / script_name), (
            f"{unit_rel}: the fixture was generated by another revision of {script_name}; regenerate the unit")


def test_case_module_comments_do_not_claim_the_archives_are_gone() -> None:
    """The kept download archives are named by the case modules, not described as discarded."""
    text = (CASES_DIR / "rf3d_patch_2g4__openems.py").read_text(encoding="utf-8")
    assert "zip itself is not kept" not in text
    assert PATCH_OPENEMS_CASE.OPENEMS_RELEASE_ZIP == "runtimes/_downloads/openEMS_x64_v0.37.0_msvc.zip"


def test_emerge_units_report_the_runtime_the_same_way() -> None:
    """Both EMerge units use one solver_version format, and the patch unit names the MKL that solved it."""
    wr90 = read_json(require_unit("rf3d_wr90_waveguide") / "run.json")
    patch = read_json(require_unit("rf3d_patch_2g4/runs/emerge") / "run.json")
    assert wr90["solver_version"] == patch["solver_version"]
    assert re.fullmatch(r"EMerge 3\.0\.10 \(gmsh 4\.15\.2, sparta-solver 0\.3\.9\)", patch["solver_version"])
    linear = patch["runtime"]["linear_solver"]
    reported = patch["runtime"]["versions_reported_at_run_time"]
    assert linear["em.solvers"] == "Pardiso"
    assert re.fullmatch(r"\d+(\.\d+)+", linear["mkl_distribution"])
    assert linear["mkl_distribution"] == reported["mkl_distribution"] == wr90["runtime"]["packages"]["mkl"]
    for level in patch["mesh_levels"]:
        raw = read_json(require_unit("rf3d_patch_2g4/runs/emerge") / "raw" / level / "raw_result.json")
        assert raw["versions"]["mkl_distribution"] == linear["mkl_distribution"]
        assert any(item["id"] == "linear_solver" and item["used"]["em.solvers"] == "Pardiso"
                   for item in raw["fallbacks"])


# ---- the EMerge patch run does not apply the deck's PML (finding 2)


def test_emerge_patch_records_the_boundary_deviation() -> None:
    """The ABC used instead of the deck's PML is a recorded, machine-readable deviation with an unmeasured effect."""
    deck = load_deck("03_patch.json")
    (boundary,) = deck["boundaries"]
    assert boundary["kind"] == "pml"
    record = read_json(require_unit("rf3d_patch_2g4/runs/emerge") / "run.json")
    (deviation,) = record["details"]["deck_deviations"]
    assert deviation["id"] == "radiation_boundary"
    assert deviation["deck"] == {"kind": "pml", "pml_layers": boundary["pml_layers"]}
    assert deviation["used"]["emerge_bc"] == "AbsorbingBoundary"
    assert deviation["effect_measured"] is False
    assert any(note.startswith("DEVIATION FROM THE DECK") and "not measured" in note for note in record["notes"])
    summary = read_json(REFERENCE / "rf3d_patch_2g4" / "run.json")
    assert summary["comparison"]["engines_with_deck_deviations"] == ["emerge"]
    openems = read_json(require_unit("rf3d_patch_2g4/runs/openems") / "run.json")
    assert openems["details"].get("deck_deviations", []) == []

    script = (SOLVER_SCRIPTS_DIR / "rf3d_patch_2g4_emerge.py").read_text(encoding="utf-8")
    assert "Everything physical comes from the deck" not in script
    assert "already exceeds" not in script
    assert "physical deviation from the deck" in script


def test_emerge_patch_far_field_uses_peak_amplitudes() -> None:
    """The pattern integrated as |E|^2 / (2 eta0) reproduces the power through the NF2FF surface.

    The solver script turns EMerge's far field into radiation intensity with the
    peak-amplitude formula U = |E|^2 / (2 eta0). If EMerge returned RMS amplitudes
    the integral of U over the sphere would be half of the Poynting flux through
    the same surface (and the gain 3 dB low); with the wrong factor the other way
    it would be twice the flux. Both powers are in the run record for every level.
    """
    record = read_json(require_unit("rf3d_patch_2g4/runs/emerge") / "run.json")
    assert record["mesh_levels"], "no completed level"
    for level, level_rec in record["mesh_levels"].items():
        far = level_rec["farfield"]
        ratio = far["p_radiated_from_pattern_w"] / far["p_radiated_w"]
        assert ratio == pytest.approx(1.0, abs=0.05), f"{level}: pattern integral / surface flux = {ratio}"
        assert far["radiation_efficiency"] == pytest.approx(far["p_radiated_w"] / far["p_accepted_w"], rel=1e-9)
        s11_sq = far["s11_at_f0_re"] ** 2 + far["s11_at_f0_im"] ** 2
        assert far["p_accepted_w"] == pytest.approx(far["p_incident_w"] * (1.0 - s11_sq), rel=1e-9)
        # gain = directivity * radiation efficiency; realized gain = gain * (1 - |S11|^2)
        assert far["peak_gain_dbi"] == pytest.approx(
            far["peak_directivity_dbi"] + 10.0 * math.log10(far["radiation_efficiency"]), abs=1e-9)
        assert far["peak_realized_gain_dbi"] == pytest.approx(
            far["peak_gain_dbi"] + 10.0 * math.log10(1.0 - s11_sq), abs=1e-9)
        assert level_rec["measured_quantities"]["peak_gain_emerge_dbi"] == far["peak_gain_dbi"]


# ---- dipole: print-floor samples and gain definition (findings 5 and 6)


def test_dipole_gain_floor_is_a_bound_not_a_gain() -> None:
    """nec2c's -999.99 print marker is not stored; floor samples carry an upper bound and the null depth is flagged."""
    unit_dir = require_unit("wire_dipole_halfwave")
    record = read_json(unit_dir / "run.json")
    radiation = wire.validate_results_payload("radiation", read_json(unit_dir / "outputs" / "radiation.json"))
    floor = DIPOLE_CASE.GAIN_FLOOR_UPPER_BOUND_DBI
    assert floor == -200.0 and DIPOLE_CASE.NEC_GAIN_PRINT_MARKER_DB == -999.99
    flat = [value for row in radiation.gain_dbi for value in row]
    assert min(flat) == floor, "a value below the floor bound (such as the print marker) is stored as a gain"
    floor_rows = sorted({i for i, row in enumerate(radiation.gain_dbi) if floor in row})
    assert floor_rows == [0, len(radiation.theta_rad) - 1]
    assert all(value == floor for i in floor_rows for value in radiation.gain_dbi[i])
    assert all(value > -100.0 for i, row in enumerate(radiation.gain_dbi) if i not in floor_rows for value in row)

    for level, level_rec in record["mesh_levels"].items():
        assert level_rec["measured_quantity_bounds"] == {"pattern_null_depth_db": "lower_bound"}, level
        far = level_rec["far_field"]
        assert far["gain_floor_samples"] == level_rec["cross_checks"]["gain_samples_at_print_floor"] == 146
        assert far["gain_floor_sample_theta_indices"] == [0, 180]
        assert far["gain_floor_stored_value_dbi"] == floor
        measured = level_rec["measured_quantities"]
        assert measured["pattern_null_depth_db"] == pytest.approx(measured["peak_gain_dbi"] - floor, abs=1e-9)
    assert record["details"]["gain_floor"]["stored_value_dbi"] == floor
    raw_text = (unit_dir / "raw" / "finer_2" / "dipole.out").read_text(encoding="ascii")
    assert raw_text.count("-999.99  -999.99  -999.99") == 146


def test_dipole_gain_grid_floor_rule() -> None:
    """gain_grid stores the upper bound at floor rows, lists them, and rejects a table that disagrees."""
    grid = {"theta_start_deg": 0.0, "theta_step_deg": 90.0, "theta_count": 3,
            "phi_start_deg": 0.0, "phi_step_deg": 180.0, "phi_count": 1}
    eta0, power = 376.730313668, 1.0e-3
    strong = math.sqrt(1.5 * eta0 * power / (2.0 * math.pi))  # linear gain 1.5
    rows = [(0.0, 0.0, -999.99, 0.0, 0.0), (90.0, 0.0, 1.76, strong, 0.0), (180.0, 0.0, -999.99, 5.0e-12, 0.0)]
    _, _, gains, worst, floor_samples = DIPOLE_CASE.gain_grid(rows, grid=grid, input_power_w=power, eta0_ohm=eta0)
    assert gains[0] == [-200.0] and gains[2] == [-200.0]
    assert gains[1][0] == pytest.approx(10.0 * math.log10(1.5))
    assert floor_samples == [(0, 0), (2, 0)] and worst < 0.01
    with pytest.raises(ValueError, match="print floor"):
        DIPOLE_CASE.gain_grid([(0.0, 0.0, -35.0, 0.0, 0.0), *rows[1:]], grid=grid, input_power_w=power, eta0_ohm=eta0)
    with pytest.raises(ValueError, match="printed its floor"):
        DIPOLE_CASE.gain_grid([rows[0], (90.0, 0.0, -999.99, strong, 0.0), rows[2]],
                              grid=grid, input_power_w=power, eta0_ohm=eta0)


def test_dipole_records_power_gain_and_realized_gain() -> None:
    """The payload carries NEC power gain; the realized gain the deck text names is recorded next to it."""
    unit_dir = require_unit("wire_dipole_halfwave")
    record = read_json(unit_dir / "run.json")
    sparam = wire.validate_results_payload("sparam", read_json(unit_dir / "outputs" / "sparam.json"))
    radiation = wire.validate_results_payload("radiation", read_json(unit_dir / "outputs" / "radiation.json"))
    assert record["details"]["gain_definition"].startswith("NEC power gain")
    far = record["mesh_levels"][record["mesh_level"]]["far_field"]
    index = sparam.freqs_hz.index(radiation.freq_hz)
    s11_sq = sparam.s_re[index][0][0] ** 2 + sparam.s_im[index][0][0] ** 2
    mismatch_db = -10.0 * math.log10(1.0 - s11_sq)
    assert far["peak_power_gain_dbi"] == radiation.peak_gain_dbi == record["measured_quantities"]["peak_gain_dbi"]
    assert far["mismatch_loss_db"] == pytest.approx(mismatch_db, abs=1e-9)
    assert far["peak_realized_gain_dbi"] == pytest.approx(radiation.peak_gain_dbi - mismatch_db, abs=1e-9)
    assert 0.5 < far["mismatch_loss_db"] < 1.0, "Zin near 77 + j44 ohm against 50 ohm loses about 0.7 dB"
    assert any("realized gain" in note and "not what the payload carries" in note for note in record["notes"])


# ---- outputs are rebuilt from the kept raw solver files (finding 8)


def _assert_touchstone(unit_dir: Path, record: dict[str, Any], sparam: Any, comments: list[str]) -> None:
    stored = GEN.validate_payload("sparam", _canonical(sparam))
    expected = GEN.touchstone_text(stored, comments=comments).encode("ascii")
    assert (unit_dir / record["outputs"]["touchstone"]).read_bytes() == expected


def test_dipole_outputs_rebuild_from_raw() -> None:
    """outputs/ and the measured quantities of every level follow from raw/<level>/dipole.out and the deck."""
    unit_dir = require_unit("wire_dipole_halfwave")
    record = read_json(unit_dir / "run.json")
    deck = load_deck("01_dipole.json")
    run = GEN.deck_run_entry(deck, "nec2c", record["deck_run_id"])
    setup = DIPOLE_CASE.problem_setup(GEN, deck, run)
    for level, level_rec in record["mesh_levels"].items():
        count, feed_index = DIPOLE_CASE.level_geometry(setup, level_rec["mesh_settings"])
        assert (count, feed_index) == (level_rec["mesh"]["segment_count"], level_rec["mesh"]["feed_segment"])
        out_text = (unit_dir / "raw" / level / "dipole.out").read_bytes().decode("ascii", errors="replace")
        built = DIPOLE_CASE.payloads_from_nec_output(
            GEN, out_text, setup=setup, count=count, feed_index=feed_index, level=level)
        _, _, measured = DIPOLE_CASE.measure_stored(GEN, built["sparam"], built["radiation"], setup=setup)
        assert _canonical(measured) == level_rec["measured_quantities"], level
        if level != record["mesh_level"]:
            continue
        assert (unit_dir / "outputs" / "sparam.json").read_bytes() == serialize.canonical_bytes(built["sparam"])
        assert (unit_dir / "outputs" / "radiation.json").read_bytes() == serialize.canonical_bytes(built["radiation"])
        _assert_touchstone(unit_dir, record, built["sparam"], DIPOLE_CASE.touchstone_comments(
            solver_version=record["solver_version"], level=level,
            deck_file=record["deck_file"], deck_hash=record["deck_hash"]))


def test_wr90_outputs_rebuild_from_raw() -> None:
    """outputs/ (S-parameters, Touchstone, field slice, .f32, mesh.glb) follow from raw/<level>/raw_result.json."""
    unit_dir = require_unit("rf3d_wr90_waveguide")
    record = read_json(unit_dir / "run.json")
    deck = load_deck("02_wr90.json")
    run = GEN.deck_run_entry(deck, "emerge", record["deck_run_id"])
    z0_nominal = [float(GEN.deck_named(deck, "ports", name)["z0_target_ohm"]) for name in run["port_refs"]]
    (geometry_name,) = run["geometry_refs"]
    geometry = GEN.deck_named(deck, "geometry", geometry_name)
    for level, level_rec in record["mesh_levels"].items():
        raw = read_json(unit_dir / "raw" / level / "raw_result.json")
        sparam = WR90_CASE.sparam_from_raw(GEN, raw, z0_nominal=z0_nominal, f_points=int(run["f_points"]))
        measured = WR90_CASE.measure(
            GEN.validate_payload("sparam", _canonical(sparam)),
            wg_length_m=float(geometry["params"]["size_z_m"]), c0_m_s=float(deck["constants"]["c0_m_s"]),
            f_anchor_hz=float(run["f_start_hz"]))
        assert _canonical(measured) == level_rec["measured_quantities"], level
        if level != record["mesh_level"]:
            continue
        assert (unit_dir / "outputs" / "sparam.json").read_bytes() == serialize.canonical_bytes(sparam)
        _assert_touchstone(unit_dir, record, sparam, WR90_CASE.touchstone_comments(
            solver_version=record["solver_version"], level=level,
            deck_file=record["deck_file"], deck_hash=record["deck_hash"]))
        field_slice, values = WR90_CASE.field_slice_from_raw(
            GEN, raw, data_f32_path=record["outputs"]["field_slice_f32"])
        assert (unit_dir / "outputs" / "field_slice.json").read_bytes() == serialize.canonical_bytes(field_slice)
        assert (unit_dir / "outputs" / "field_slice.f32").read_bytes() == struct.pack(f"<{len(values)}f", *values)
        glb = GEN.build_glb(
            WR90_CASE.glb_primitives(raw, geometry_name=geometry_name, material=geometry["material"], level=level),
            extras=WR90_CASE.GLB_EXTRAS)
        assert (unit_dir / "mesh.glb").read_bytes() == glb


def test_patch_openems_outputs_rebuild_from_raw() -> None:
    """outputs/ and mesh.glb of the openEMS patch unit follow from raw/<level>/raw_result.json."""
    unit_dir = require_unit("rf3d_patch_2g4/runs/openems")
    record = read_json(unit_dir / "run.json")
    deck = load_deck("03_patch.json")
    run = GEN.deck_run_entry(deck, "openems", record["deck_run_id"])
    (port_name,) = run["port_refs"]
    z0 = float(GEN.deck_named(deck, "ports", port_name)["z0_target_ohm"])
    for level, level_rec in record["mesh_levels"].items():
        raw = read_json(unit_dir / "raw" / level / "raw_result.json")
        sparam, radiation = PATCH_OPENEMS_CASE.payloads_from_raw(GEN, raw, run=run, z0=z0)
        measured = PATCH_OPENEMS_CASE.measure(
            GEN.validate_payload("sparam", _canonical(sparam)),
            GEN.validate_payload("radiation", _canonical(radiation)))
        assert _canonical(measured) == level_rec["measured_quantities"], level
        if level != record["mesh_level"]:
            continue
        assert (unit_dir / "outputs" / "sparam.json").read_bytes() == serialize.canonical_bytes(sparam)
        assert (unit_dir / "outputs" / "radiation.json").read_bytes() == serialize.canonical_bytes(radiation)
        _assert_touchstone(unit_dir, record, sparam, PATCH_OPENEMS_CASE.touchstone_comments(
            solver_version=record["solver_version"], level=level,
            deck_file=record["deck_file"], deck_hash=record["deck_hash"]))
        glb = GEN.build_glb(PATCH_OPENEMS_CASE.build_glb_primitives(raw, level), extras=PATCH_OPENEMS_CASE.GLB_EXTRAS)
        assert (unit_dir / "mesh.glb").read_bytes() == glb


def test_patch_emerge_outputs_rebuild_from_raw() -> None:
    """outputs/ and mesh.glb of the EMerge patch unit follow from raw/<level>/raw_result.json."""
    unit_dir = require_unit("rf3d_patch_2g4/runs/emerge")
    record = read_json(unit_dir / "run.json")
    for level, level_rec in record["mesh_levels"].items():
        raw = read_json(unit_dir / "raw" / level / "raw_result.json")
        assert raw["deck_hash"] == record["deck_hash"] and raw["mesh_level"] == level
        sparam, radiation = PATCH_EMERGE_CASE.payloads_from_raw(GEN, raw)
        measured = PATCH_EMERGE_CASE.measure(
            GEN.validate_payload("sparam", _canonical(sparam)),
            GEN.validate_payload("radiation", _canonical(radiation)))
        assert _canonical(measured) == level_rec["measured_quantities"], level
        if level != record["mesh_level"]:
            continue
        assert (unit_dir / "outputs" / "sparam.json").read_bytes() == serialize.canonical_bytes(sparam)
        assert (unit_dir / "outputs" / "radiation.json").read_bytes() == serialize.canonical_bytes(radiation)
        _assert_touchstone(unit_dir, record, sparam, PATCH_EMERGE_CASE.touchstone_comments(
            raw, solver_version=record["solver_version"], level=level,
            deck_file=record["deck_file"], deck_hash=record["deck_hash"]))
        glb = GEN.build_glb(PATCH_EMERGE_CASE.glb_primitives(raw, level), extras=PATCH_EMERGE_CASE.GLB_EXTRAS)
        assert (unit_dir / "mesh.glb").read_bytes() == glb


def test_a_changed_output_no_longer_matches_its_raw_file() -> None:
    """The rebuild comparison detects an output edited after the run (here: one digit of the dipole S11)."""
    unit_dir = require_unit("wire_dipole_halfwave")
    record = read_json(unit_dir / "run.json")
    deck = load_deck("01_dipole.json")
    setup = DIPOLE_CASE.problem_setup(GEN, deck, GEN.deck_run_entry(deck, "nec2c", record["deck_run_id"]))
    level = record["mesh_level"]
    count, feed_index = DIPOLE_CASE.level_geometry(setup, record["mesh_levels"][level]["mesh_settings"])
    out_text = (unit_dir / "raw" / level / "dipole.out").read_text(encoding="ascii")
    built = DIPOLE_CASE.payloads_from_nec_output(
        GEN, out_text, setup=setup, count=count, feed_index=feed_index, level=level)
    edited = read_json(unit_dir / "outputs" / "sparam.json")
    edited["s_re"][0][0][0] += 1.0e-9
    assert serialize.canonical_bytes(edited) != serialize.canonical_bytes(built["sparam"])


# ---- EMerge patch: a level is solved only when its memory estimate is under the 80 % ceiling


def test_emerge_memory_estimate_is_proportional_to_unknowns() -> None:
    """estimate_memory_mb scales basis memory linearly by unknowns / basis_unknowns."""
    basis_memory_mb = 3115.80078125
    basis_unknowns = 191682
    unknowns = 520146
    expected = basis_memory_mb * unknowns / basis_unknowns
    estimated = PATCH_EMERGE_CASE.estimate_memory_mb(
        basis_memory_mb=basis_memory_mb, basis_unknowns=basis_unknowns, unknowns=unknowns)
    assert math.isclose(estimated, expected, rel_tol=1e-12, abs_tol=0.0)


@pytest.mark.parametrize(
    ("basis_memory_mb", "basis_unknowns", "unknowns"),
    [
        (0.0, 191682, 520146),
        (-1.0, 191682, 520146),
        (3115.80078125, 0, 520146),
        (3115.80078125, -10, 520146),
        (3115.80078125, 191682, 0),
        (3115.80078125, 191682, -5),
    ],
)
def test_emerge_memory_estimate_rejects_non_positive_inputs(
    basis_memory_mb: float, basis_unknowns: int, unknowns: int
) -> None:
    """estimate_memory_mb raises ValueError when any argument is zero or negative."""
    with pytest.raises(ValueError):
        PATCH_EMERGE_CASE.estimate_memory_mb(
            basis_memory_mb=basis_memory_mb, basis_unknowns=basis_unknowns, unknowns=unknowns)


def test_emerge_memory_estimate_record_flags() -> None:
    """memory_estimate_record computes estimated_memory_mb and ceiling/installed flags accurately."""
    ceiling_mb = 12964.15
    installed_mb = 16205.1875

    def make_pre_raw(unknowns: int) -> dict[str, Any]:
        return {
            "mesh": {"dof_from_mesh_counts": unknowns},
            "memory": {"ram_ceiling_mb": ceiling_mb, "installed_ram_mb": installed_mb},
        }

    above_both = PATCH_EMERGE_CASE.memory_estimate_record(
        {"level": "finer_1", "memory_mb": 9739.515625, "unknowns": 520146},
        make_pre_raw(1717172),
    )
    expected_above_both = 9739.515625 * 1717172 / 520146
    assert math.isclose(above_both["estimated_memory_mb"], expected_above_both, rel_tol=1e-12, abs_tol=0.0)
    assert above_both["above_ram_ceiling"] is True
    assert above_both["above_installed_ram"] is True

    below_both = PATCH_EMERGE_CASE.memory_estimate_record(
        {"level": "base", "memory_mb": 3115.80078125, "unknowns": 191682},
        make_pre_raw(520146),
    )
    expected_below_both = 3115.80078125 * 520146 / 191682
    assert math.isclose(below_both["estimated_memory_mb"], expected_below_both, rel_tol=1e-12, abs_tol=0.0)
    assert below_both["above_ram_ceiling"] is False
    assert below_both["above_installed_ram"] is False

    between = PATCH_EMERGE_CASE.memory_estimate_record(
        {"level": "base", "memory_mb": 3115.80078125, "unknowns": 191682},
        make_pre_raw(900000),
    )
    expected_between = 3115.80078125 * 900000 / 191682
    assert ceiling_mb < expected_between < installed_mb
    assert math.isclose(between["estimated_memory_mb"], expected_between, rel_tol=1e-12, abs_tol=0.0)
    assert between["above_ram_ceiling"] is True
    assert between["above_installed_ram"] is False


def test_emerge_memory_estimate_reason_states_the_numbers() -> None:
    """memory_estimate_reason states rounded estimate, limits, basis details, and omits memory guard."""
    ceiling_mb = 12964.15
    installed_mb = 16205.1875

    above_installed = PATCH_EMERGE_CASE.memory_estimate_record(
        {"level": "finer_1", "memory_mb": 9739.515625, "unknowns": 520146},
        {
            "mesh": {"dof_from_mesh_counts": 1717172},
            "memory": {"ram_ceiling_mb": ceiling_mb, "installed_ram_mb": installed_mb},
        },
    )
    reason_above = PATCH_EMERGE_CASE.memory_estimate_reason(above_installed)
    assert reason_above.startswith("not solved: the solver memory estimated for this level")
    assert reason_above.endswith("the level was not run, so its memory was not measured")
    assert f"{above_installed['estimated_memory_mb']:.0f} MB" in reason_above
    assert f"{ceiling_mb:.0f} MB" in reason_above
    assert f"installed RAM of {installed_mb:.0f} MB" in reason_above
    assert "finer_1" in reason_above
    assert "520146" in reason_above
    assert "1717172" in reason_above
    assert "estimate" in reason_above
    assert "not measured" in reason_above
    assert "memory guard" not in reason_above.lower()

    between_limits = PATCH_EMERGE_CASE.memory_estimate_record(
        {"level": "base", "memory_mb": 3115.80078125, "unknowns": 191682},
        {
            "mesh": {"dof_from_mesh_counts": 900000},
            "memory": {"ram_ceiling_mb": ceiling_mb, "installed_ram_mb": installed_mb},
        },
    )
    reason_between = PATCH_EMERGE_CASE.memory_estimate_reason(between_limits)
    assert reason_between.startswith("not solved: the solver memory estimated for this level")
    assert reason_between.endswith("the level was not run, so its memory was not measured")
    assert f"{between_limits['estimated_memory_mb']:.0f} MB" in reason_between
    assert f"{ceiling_mb:.0f} MB" in reason_between
    assert "installed RAM of" not in reason_between
    assert "base" in reason_between
    assert "191682" in reason_between
    assert "900000" in reason_between
    assert "estimate" in reason_between
    assert "not measured" in reason_between
    assert "memory guard" not in reason_between.lower()


def test_emerge_memory_estimate_reason_is_only_for_a_level_above_the_ceiling() -> None:
    """A level whose estimate is under the ceiling is solved: asking for its 'not solved' reason is an error."""
    below = PATCH_EMERGE_CASE.memory_estimate_record(
        {"level": "base", "memory_mb": 3115.80078125, "unknowns": 191682},
        {"mesh": {"dof_from_mesh_counts": 520146},
         "memory": {"ram_ceiling_mb": 12964.15, "installed_ram_mb": 16205.1875}},
    )
    assert below["above_ram_ceiling"] is False
    assert below["ram_ceiling_fraction"] == pytest.approx(0.8, rel=1e-9)
    with pytest.raises(ValueError):
        PATCH_EMERGE_CASE.memory_estimate_reason(below)
    for bad in (float("nan"), float("inf")):
        with pytest.raises(ValueError):
            PATCH_EMERGE_CASE.estimate_memory_mb(basis_memory_mb=bad, basis_unknowns=10, unknowns=20)


class _StubRuntimeLib:
    """``ctx.lib`` for a run without the EMerge runtime: the generator's helpers, runtime checks stubbed."""

    def __getattr__(self, name: str) -> Any:
        return getattr(GEN, name)

    def check_pinned_sha256(self, files: Any, pinned: Any, *, what: str) -> dict[str, str]:
        return dict(pinned)

    def check_record_files(self, site_packages: Path, record_rel: str, *, what: str) -> int:
        return 0


def _run_emerge_patch_case_with_stub_solver(
    tmp_path: Path, script: dict[tuple[str, bool], tuple[dict[str, Any], int]]
) -> tuple[dict[str, Any], Path, list[tuple[str, bool]]]:
    """Run the EMerge patch case module with a stub in place of the solver launches.

    ``script`` maps ``(level, mesh_only)`` to ``(raw result the launch writes, exit code)``. Returns the run
    record, the run directory and the launches made, in order. No solver and no runtime file is used.
    """
    deck = load_deck("03_patch.json")
    repo = tmp_path / "repo"
    interpreter = repo / PATCH_EMERGE_CASE.EMERGE_PYTHON
    interpreter.parent.mkdir(parents=True)
    interpreter.write_bytes(b"stub")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    ctx = GEN.CaseContext(
        case_id="rf3d_patch_2g4", engine="emerge", deck=deck, deck_hash=deck["deck_hash"],
        deck_file="benchmarks/decks/03_patch.json", run_dir=run_dir, work_dir=tmp_path / "work",
        mesh_level=None, timeout_s=None, final_dir=tmp_path / "final", repo_root=repo, lib=_StubRuntimeLib())
    launches: list[tuple[str, bool]] = []

    def run_solver(cmd: Any, *, cwd: Path, timeout_s: float, env: Any = None, log_path: Any = None,
                   check: bool = True) -> Any:
        args = [os.fspath(item) for item in cmd]
        level = args[args.index("--mesh-level") + 1]
        mesh_only = "--mesh-only" in args
        launches.append((level, mesh_only))
        payload, exit_code = script[(level, mesh_only)]
        out = Path(args[args.index("--out") + 1])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(serialize.canonical_bytes(payload).decode("utf-8"), encoding="utf-8")
        Path(log_path).write_text(f"stub launch {level} mesh_only={mesh_only}\n", encoding="utf-8")
        display = f"stub-solver --mesh-level {level}" + (" --mesh-only" if mesh_only else "")
        ctx.commands.append(display)
        return GEN.SubprocessResult(
            command=tuple(args), command_display=display, exit_code=exit_code,
            wall_time_s=3.0 if mesh_only else 100.0, peak_rss_mb=200.0 if mesh_only else 2000.0,
            peak_commit_mb=None, stdout="", stderr="", timed_out=False)

    ctx.run_solver = run_solver  # type: ignore[method-assign]
    PATCH_EMERGE_CASE.run_case(ctx)
    return read_json(run_dir / "run.json"), run_dir, launches


def _emerge_stub_results(unknowns: dict[str, int], memory_mb: dict[str, float]) -> dict[str, Any]:
    """Stub raw results per level, made from the reported level's raw result of the fixture on disk."""
    unit_dir = require_unit("rf3d_patch_2g4/runs/emerge")
    record = read_json(unit_dir / "run.json")
    template = read_json(unit_dir / "raw" / record["mesh_level"] / "raw_result.json")
    assert template["status"] == "completed"
    deck = load_deck("03_patch.json")
    settings = {entry["level"]: entry["mesh_settings"]
                for entry in GEN.deck_run_entry(deck, "emerge")["mesh_levels"]}
    guard = {**template["memory"], "installed_ram_mb": 16000.0, "ram_ceiling_mb": 12800.0}
    solved: dict[str, Any] = {}
    meshed: dict[str, Any] = {}
    for level, count in unknowns.items():
        mesh = {**template["mesh"], "dof": count, "dof_from_mesh_counts": count}
        solved[level] = {
            **template, "mesh_level": level, "mesh_settings": settings[level], "mesh": mesh,
            "memory": {**guard, "peak_rss_mb": 0.9 * memory_mb[level], "peak_private_mb": memory_mb[level]},
        }
        meshed[level] = {
            "raw_result_format": template["raw_result_format"], "case_id": template["case_id"],
            "deck_hash": template["deck_hash"], "mesh_level": level, "mesh_settings": settings[level],
            "status": "mesh_only", "mesh": {key: value for key, value in mesh.items() if key != "dof"},
            "memory": {**guard, "peak_rss_mb": 150.0, "peak_private_mb": 160.0}, "versions": template["versions"],
        }
    return {"solved": solved, "meshed": meshed, "guard": guard}


def test_emerge_patch_does_not_solve_a_level_whose_memory_estimate_is_above_the_ceiling(tmp_path: Path) -> None:
    """base and finer_1 are solved, finer_2 is only meshed: its estimate from finer_1 is above the ceiling."""
    stub = _emerge_stub_results({"base": 100_000, "finer_1": 300_000, "finer_2": 1_000_000},
                                {"base": 3000.0, "finer_1": 9500.0, "finer_2": 0.0})
    script = {
        ("base", False): (stub["solved"]["base"], 0),
        ("finer_1", True): (stub["meshed"]["finer_1"], 0),    # estimate 3000 * 3 = 9000 MB < 12800 MB
        ("finer_1", False): (stub["solved"]["finer_1"], 0),
        ("finer_2", True): (stub["meshed"]["finer_2"], 0),    # estimate 9500 * 10 / 3 = 31667 MB > 12800 MB
    }
    record, run_dir, launches = _run_emerge_patch_case_with_stub_solver(tmp_path, script)
    assert launches == [("base", False), ("finer_1", True), ("finer_1", False), ("finer_2", True)]
    assert record["mesh_level"] == "finer_1" and sorted(record["mesh_levels"]) == ["base", "finer_1"]
    assert "memory_estimate" not in record["mesh_levels"]["base"]
    finer_1 = record["mesh_levels"]["finer_1"]
    assert finer_1["memory_estimate"]["estimated_memory_mb"] == pytest.approx(9000.0)
    assert finer_1["memory_estimate"]["above_ram_ceiling"] is False
    assert finer_1["raw_files"] == ["raw/finer_1/mesh_only_result.json", "raw/finer_1/mesh_only.log",
                                    "raw/finer_1/raw_result.json", "raw/finer_1/solver.log"]
    finer_2 = record["mesh_levels_not_completed"]["finer_2"]
    estimate = finer_2["memory_estimate"]
    assert estimate["basis_level"] == "finer_1" and estimate["basis_memory_mb"] == 9500.0
    assert estimate["estimated_memory_mb"] == pytest.approx(9500.0 * 1_000_000 / 300_000)
    assert estimate["above_ram_ceiling"] is True and estimate["above_installed_ram"] is True
    assert finer_2["reason"] == PATCH_EMERGE_CASE.memory_estimate_reason(estimate)
    assert "memory guard" not in finer_2["reason"] and "not measured" in finer_2["reason"]
    assert finer_2["raw_files"] == ["raw/finer_2/mesh_only_result.json", "raw/finer_2/mesh_only.log"]
    assert finer_2["mesh"]["dof_from_mesh_counts"] == 1_000_000
    assert "wall_time_s" not in finer_2 and "exit_code" not in finer_2  # no solve launch was made
    assert any("finer_2" in note and finer_2["reason"] in note for note in record["notes"])
    # Every launch is in the totals: 2 solves of 100 s and 2 mesh-only launches of 3 s.
    assert record["wall_time_s"] == pytest.approx(206.0) and record["wall_time_completed_levels_s"] == 200.0
    assert record["convergence"]["checks"] and record["verdict"]["convergence_passed"] is None
    assert all(item["passed"] is None for item in record["pass_criteria"])  # reported level is not finer_2
    # The unit's records name every file that was written, and nothing else.
    on_disk = {path.relative_to(run_dir).as_posix() for path in run_dir.rglob("*") if path.is_file()}
    assert GEN.unit_named_files(run_dir) == on_disk
    events = [run_contract.parse_event_line(line)
              for line in (run_dir / "progress.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [event.seq for event in events] == list(range(len(events))) and events[-1].kind == "complete"
    assert (events[-1].wall_time_s, events[-1].peak_rss_mb) == (record["wall_time_s"], record["peak_rss_mb"])
    metrics = {event.name for event in events if event.kind == "metric"}
    assert "estimated_memory_mb" in metrics


def test_emerge_patch_records_a_guard_stop_after_a_sizing_launch(tmp_path: Path) -> None:
    """finer_1 is under the estimate but the memory guard stops it: the reason is the measured one, and
    finer_2 is only meshed."""
    stub = _emerge_stub_results({"base": 100_000, "finer_1": 300_000, "finer_2": 1_000_000},
                                {"base": 3000.0, "finer_1": 0.0, "finer_2": 0.0})
    guard = {**stub["guard"], "peak_rss_mb": 6900.0, "peak_private_mb": 8400.0, "min_system_available_mb": 210.0}
    stopped = {
        **stub["meshed"]["finer_1"], "status": "stopped_by_memory_guard", "stopped_in_stage": "sweep",
        "stop_reason": "machine out of available memory", "memory": guard,
    }
    finer_2_meshed = dict(stub["meshed"]["finer_2"])
    script = {
        ("base", False): (stub["solved"]["base"], 0),
        ("finer_1", True): (stub["meshed"]["finer_1"], 0),
        ("finer_1", False): (stopped, PATCH_EMERGE_CASE.EXIT_MEMORY_GUARD),
        ("finer_2", True): (finer_2_meshed, 0),
    }
    record, run_dir, launches = _run_emerge_patch_case_with_stub_solver(tmp_path, script)
    assert launches == [("base", False), ("finer_1", True), ("finer_1", False), ("finer_2", True)]
    assert record["mesh_level"] == "base" and sorted(record["mesh_levels"]) == ["base"]
    not_completed = record["mesh_levels_not_completed"]
    assert sorted(not_completed) == ["finer_1", "finer_2"]
    finer_1 = not_completed["finer_1"]
    assert finer_1["reason"].startswith(
        "stopped by the solver script's memory guard: machine out of available memory")
    assert "8400 MB of private bytes" in finer_1["reason"]
    assert "does not show that the level exceeds the host" in finer_1["reason"]
    assert finer_1["memory_estimate"]["above_ram_ceiling"] is False
    assert finer_1["exit_code"] == PATCH_EMERGE_CASE.EXIT_MEMORY_GUARD
    assert finer_1["raw_files"] == ["raw/finer_1/mesh_only_result.json", "raw/finer_1/mesh_only.log",
                                    "raw/finer_1/raw_result.json", "raw/finer_1/solver.log"]
    assert not_completed["finer_2"]["reason"].startswith("not solved: a coarser level did not complete")
    assert "memory_estimate" not in not_completed["finer_2"]
    # base solve 100 s, finer_1 sizing 3 s, finer_1 stopped solve 100 s, finer_2 mesh only 3 s.
    assert record["wall_time_s"] == pytest.approx(206.0) and record["wall_time_completed_levels_s"] == 100.0
    on_disk = {path.relative_to(run_dir).as_posix() for path in run_dir.rglob("*") if path.is_file()}
    assert GEN.unit_named_files(run_dir) == on_disk


@pytest.mark.parametrize("unit_rel", UNIT_IDS)
def test_recorded_estimates_decide_which_levels_were_solved(unit_rel: str) -> None:
    """A run-time or memory estimate in a run record follows from its recorded inputs, and a level was
    solved exactly when its estimate was under the limit it is compared with."""
    record = read_json(require_unit(unit_rel) / "run.json")
    entries = {**record["mesh_levels"], **record["mesh_levels_not_completed"]}
    for level, entry in entries.items():
        solved = level in record["mesh_levels"]
        label = f"{unit_rel} level {level}"

        memory = entry.get("memory_estimate")  # EMerge patch: tools/reference/cases/rf3d_patch_2g4__emerge.py
        if memory is not None:
            basis = record["mesh_levels"][memory["basis_level"]]
            guard = basis["memory_measured_by_solver_script"]
            assert memory["basis_unknowns"] == basis["mesh"]["dof"], label
            assert memory["basis_memory_mb"] == max(guard["peak_rss_mb"], guard["peak_private_mb"]), label
            assert memory["unknowns"] == entry["mesh"]["dof_from_mesh_counts"], label
            assert memory["estimated_memory_mb"] == pytest.approx(
                memory["basis_memory_mb"] * memory["unknowns"] / memory["basis_unknowns"], rel=1e-9), label
            assert memory["ram_ceiling_mb"] == pytest.approx(
                memory["ram_ceiling_fraction"] * memory["installed_ram_mb"], rel=1e-9), label
            assert memory["above_ram_ceiling"] is (memory["estimated_memory_mb"] > memory["ram_ceiling_mb"]), label
            assert memory["above_installed_ram"] is (
                memory["estimated_memory_mb"] > memory["installed_ram_mb"]), label
            if memory["above_ram_ceiling"]:
                assert not solved, f"{label}: solved although its memory estimate is above the ceiling"
                assert entry["reason"] == PATCH_EMERGE_CASE.memory_estimate_reason(memory), label
                assert "peak_rss_mb" not in entry and "wall_time_s" not in entry, (
                    f"{label}: a level that was only meshed carries no solve launch")
            else:
                # Under the ceiling the solve was launched; it completed or the memory guard stopped it.
                assert solved or "memory guard" in entry["reason"] or "time limit" in entry["reason"], label
        if not solved and entry["reason"].startswith("not solved: the solver memory estimated"):
            assert memory is not None and memory["above_ram_ceiling"], label

        timing = entry.get("estimate")  # openEMS patch: tools/reference/cases/rf3d_patch_2g4__openems.py
        if timing is not None:
            assert timing["basis_level"] in record["mesh_levels"], label
            assert timing["estimated_fdtd_wall_time_s"] == pytest.approx(
                timing["estimated_timesteps"] * entry["mesh"]["cell_count"] / timing["basis_cell_timesteps_per_s"],
                rel=1e-9), label
            assert timing["estimated_timesteps"] == pytest.approx(
                timing["basis_simulated_time_ns"] * 1.0e3 / entry["mesh"]["timestep_ps"], rel=1e-5), label
            over = timing["estimated_fdtd_wall_time_s"] > timing["time_limit_s"]
            if over:
                assert not solved and "not a limit of the host" in entry["reason"], label
            else:
                assert solved or "time limit" in entry["reason"], label
        if not solved and entry["reason"].startswith("not solved: the estimated FDTD time"):
            assert timing is not None and timing["estimated_fdtd_wall_time_s"] > timing["time_limit_s"], label


def test_openems_default_time_limit_lets_the_recorded_levels_run() -> None:
    """The openEMS case module's default per-launch limit is above every recorded solve and estimate.

    A regeneration without ``--timeout-s`` must reach the same mesh levels as the recorded run: the limit
    is a guard against a run that has gone wrong, not a budget that selects the reported level.
    """
    unit_rel = "rf3d_patch_2g4/runs/openems"
    record = read_json(require_unit(unit_rel) / "run.json")
    limit = PATCH_OPENEMS_CASE.SOLVE_TIMEOUT_S
    for level, entry in record["mesh_levels"].items():
        assert entry["wall_time_s"] < limit, f"{level}: the recorded solve is longer than the default limit"
        if "estimate" in entry:
            assert entry["estimate"]["estimated_fdtd_wall_time_s"] < limit, level
    for level, entry in record["mesh_levels_not_completed"].items():
        assert "time limit" not in entry["reason"] and "time budget" not in entry["reason"], (
            f"{level}: not completed because of a time limit; that is not a limit of the host")
    time_limit = record["details"]["time_limit"]
    assert time_limit["per_launch_time_limit_s"] >= max(entry["wall_time_s"] for entry in record["mesh_levels"].values())
    assert "not a limit of the host" in time_limit["kind"]


# ---- WR-90 reference impedance is recorded as nominal (finding 4, open contract decision)


def test_wr90_records_that_z0_is_not_the_normalisation() -> None:
    """The run record says in machine-readable form that z0_ohm = 50 is nominal and S is referred to Z_TE10(f)."""
    unit_dir = require_unit("rf3d_wr90_waveguide")
    record = read_json(unit_dir / "run.json")
    reference = record["details"]["s_parameter_reference"]
    sparam = read_json(unit_dir / "outputs" / "sparam.json")
    assert reference["z0_ohm_in_payload_and_touchstone"] == sparam["z0_ohm"]
    assert reference["z0_ohm_is_the_normalisation"] is False
    assert reference["z0_modal_first_sweep_point_ohm"] > 10.0 * sparam["z0_ohm"][0]
    touchstone = (unit_dir / record["outputs"]["touchstone"]).read_text(encoding="ascii")
    assert "referred to the TE10 modal impedance" in touchstone


# ---- documents cite the fixtures (finding 13) and the register table equals the fixtures


def _fmt(value: Any) -> str:
    return "-" if value is None else format(float(value), ".10g")


def measured_table_rows() -> list[str]:
    """The measured-values table of the register, built from the fixtures.

    Columns: case, engine, mesh level, quantity, measured, reference, tolerance
    (criterion value, operator, bound), result. One row per measured quantity of
    each unit and one per derived cross-engine quantity of the patch summary.
    """
    rows: list[str] = []

    def result_text(item: dict[str, Any] | None) -> tuple[str, str, str]:
        if item is None:
            return "-", "-", "information only"
        tolerance = f"{_fmt(item['value'])} {item['operator']} {_fmt(item['bound'])} ({item['tolerance_unit']})"
        if item["status"] == "evaluated":
            result = "pass" if item["passed"] else "FAIL"
        elif item["status"] == "evaluated_below_reported_level":
            holds = "holds" if item["rule_holds_at_evaluated_levels"] else "does not hold"
            result = f"no verdict: below finer_2 (rule {holds} at this level)"
        else:
            result = "not evaluated"
        return _fmt(item["reference_value"]), tolerance, result

    for unit_rel, (engine, _) in EXPECTED_UNITS.items():
        record = read_json(require_unit(unit_rel) / "run.json")
        by_quantity = {item["quantity_id"]: item for item in record["pass_criteria"] if item["value"] is not None}
        bounds = record["mesh_levels"][record["mesh_level"]].get("measured_quantity_bounds", {})
        for quantity, value in sorted(record["measured_quantities"].items()):
            reference, tolerance, result = result_text(by_quantity.get(quantity))
            shown = (">= " if bounds.get(quantity) == "lower_bound" else "") + _fmt(value)
            rows.append(f"| `{record['case_id']}` | {engine} | {record['mesh_level']} | `{quantity}` | {shown} | "
                        f"{reference} | {tolerance} | {result} |")
    summary = read_json(REFERENCE / "rf3d_patch_2g4" / "run.json")
    levels = summary["comparison"]["reported_level_by_engine"]
    level_text = ", ".join(f"{engine} {level}" for engine, level in sorted(levels.items()))
    by_quantity = {item["quantity_id"]: item for item in summary["pass_criteria"]}
    for quantity, value in sorted(summary["derived_quantities"].items()):
        reference, tolerance, result = result_text(by_quantity[quantity])
        rows.append(f"| `rf3d_patch_2g4` | openems vs emerge | {level_text} | `{quantity}` | {_fmt(value)} | "
                    f"{reference} | {tolerance} | {result} |")
    return rows


def test_register_measured_table_equals_the_fixtures() -> None:
    """The measured-values table in the benchmark reference register is the one the fixtures give, row for row."""
    text = REGISTER_PATH.read_text(encoding="utf-8")
    begin, end = "<!-- 1R-08 measured values: begin -->", "<!-- 1R-08 measured values: end -->"
    assert text.count(begin) == 1 and text.count(end) == 1
    block = text.split(begin, 1)[1].split(end, 1)[0]
    table_rows = [line.strip() for line in block.splitlines() if line.strip().startswith("| `")]
    assert table_rows == measured_table_rows()


def convergence_table_rows() -> list[str]:
    """The mesh-convergence table of the register, built from the fixtures.

    Columns: case, engine, quantity, value at finer_1, value at finer_2, change, limit, result. One row per
    deck convergence limit whose quantity the unit measures; a check that could not be made says so.
    """
    rows: list[str] = []
    for unit_rel, (engine, _) in EXPECTED_UNITS.items():
        record = read_json(require_unit(unit_rel) / "run.json")
        own = {name for level in record["mesh_levels"].values() for name in level["measured_quantities"]}
        for check in record["convergence"]["checks"]:
            if check["quantity_id"] not in own:
                continue
            if check["status"] == "evaluated":
                result = "pass" if check["passed"] else "FAIL"
            else:
                result = "not evaluated"
            rows.append(
                f"| `{record['case_id']}` | {engine} | `{check['quantity_id']}` | {_fmt(check['finer_1'])} | "
                f"{_fmt(check['finer_2'])} | {_fmt(check['change'])} | {_fmt(check['max_change'])} "
                f"({check['unit']}) | {result} |")
    return rows


def test_register_convergence_table_equals_the_fixtures() -> None:
    """The mesh-convergence table in the benchmark reference register is the one the fixtures give."""
    text = REGISTER_PATH.read_text(encoding="utf-8")
    begin, end = "<!-- 1R-08 convergence: begin -->", "<!-- 1R-08 convergence: end -->"
    assert text.count(begin) == 1 and text.count(end) == 1
    block = text.split(begin, 1)[1].split(end, 1)[0]
    table_rows = [line.strip() for line in block.splitlines() if line.strip().startswith("| `")]
    assert table_rows == convergence_table_rows()


def test_register_cites_fixture_and_solver_version_of_every_unit() -> None:
    """The register (not benchmarks/README.md) names each reference unit and its solver version; the README says so."""
    register = REGISTER_PATH.read_text(encoding="utf-8")
    for unit_rel in UNIT_IDS:
        record = read_json(require_unit(unit_rel) / "run.json")
        assert f"fixtures/reference/{unit_rel}" in register, unit_rel
        assert record["solver_version"] in register, f"{unit_rel}: solver version missing from the register"
    readme = (REFERENCE / "README.md").read_text(encoding="utf-8")
    assert "plan/design/benchmark-reference-register.md" in readme
    assert "`benchmarks/README.md` cite the fixture" not in readme
    benchmarks_readme = (ROOT / "benchmarks" / "README.md").read_text(encoding="utf-8")
    if "fixtures/reference" not in benchmarks_readme:
        assert "does not cite" in readme, "the README must say that benchmarks/README.md does not cite the fixtures"
