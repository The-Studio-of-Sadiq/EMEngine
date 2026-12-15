"""Reference fixture generator for the EMEngine benchmark decks (task 1R-08).

Single entry point of the reference tier. Run it with the kernel interpreter
from the repository root::

    python\\.venv\\Scripts\\python.exe tools\\reference\\generate.py --case wire_dipole_halfwave
    python\\.venv\\Scripts\\python.exe tools\\reference\\generate.py --case rf3d_patch_2g4 --engine openems --mesh-level fine
    python\\.venv\\Scripts\\python.exe tools\\reference\\generate.py --all
    python\\.venv\\Scripts\\python.exe tools\\reference\\generate.py --list

What it does for every selected case module (``tools/reference/cases/*.py``):

1. loads the deck from ``benchmarks/decks/`` and verifies ``deck_hash`` (CD-027);
2. gives the module a ``CaseContext`` whose ``run_dir`` is an empty staging
   directory; the module launches the solver in its own runtime as a
   subprocess and writes the run record, payloads and raw files there;
3. swaps the staging directory into ``<out>/<case_id>/`` (or
   ``<out>/<case_id>/runs/<engine>/`` for a per-engine module), so files of an
   older run never survive;
4. for cases made of per-engine modules, rebuilds ``<out>/<case_id>/run.json``
   (the case summary with the cross-engine criteria) from the sub-runs on disk;
5. rebuilds ``<out>/manifest.json`` from whatever case directories exist.

This file never imports a solver package. Case modules must not either: a
solver with a Python API runs through a script in
``tools/reference/solver_scripts/`` executed by that runtime's interpreter.

The interface a case module implements is documented in
``tools/reference/README.md`` and in ``tools/reference/cases/__init__.py``.
"""

from __future__ import annotations

import argparse
import ast
import base64
import csv
import ctypes
import hashlib
import importlib.util
import math
import operator
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import Any, Final, Optional

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[2]

from emengine.schema import models, run_contract, serialize, wire  # noqa: E402

CASES_DIR: Final[Path] = Path(__file__).resolve().parent / "cases"
SOLVER_SCRIPTS_DIR: Final[Path] = Path(__file__).resolve().parent / "solver_scripts"
DECKS_DIR: Final[Path] = REPO_ROOT / "benchmarks" / "decks"
DEFAULT_OUT_DIR: Final[Path] = REPO_ROOT / "fixtures" / "reference"
GENERATOR_ID: Final[str] = "tools/reference/generate.py"
PROVENANCE: Final[str] = "reference"
TIER: Final[str] = "reference"
SCHEMA_VERSION: Final[str] = models.SCHEMA_VERSION
RUN_RECORD_FORMAT: Final[str] = "emengine.reference_run/1"
CASE_RECORD_FORMAT: Final[str] = "emengine.reference_case/1"
MANIFEST_FILENAME: Final[str] = "manifest.json"
RUN_RECORD_FILENAME: Final[str] = "run.json"
EVENTS_FILENAME: Final[str] = run_contract.EVENTS_FILENAME
SUB_RUNS_DIRNAME: Final[str] = "runs"

# Deck mesh levels (CD-027) and the two CLI aliases. ``finer_2`` is the level
# the decks report against ``pass_criteria``; convergence is judged between
# ``finer_1`` and ``finer_2``.
DECK_MESH_LEVELS: Final[tuple[str, ...]] = ("base", "finer_1", "finer_2")
MESH_LEVEL_ALIASES: Final[Mapping[str, str]] = {"coarse": "base", "fine": "finer_2"}
REPORTED_LEVEL: Final[str] = "finer_2"
CONVERGENCE_LEVELS: Final[tuple[str, str]] = ("finer_1", "finer_2")

_CASE_ID_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")
_ENGINES: Final[frozenset[str]] = frozenset(run_contract.ENGINE_RUNNER)


# --------------------------------------------------------------------------
# Small utilities
# --------------------------------------------------------------------------


def utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC ``datetime``."""
    return datetime.now(timezone.utc)


def iso_utc(moment: datetime) -> str:
    """Format ``moment`` as RFC 3339 UTC with a ``Z`` suffix and whole seconds."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    """Return the lowercase SHA-256 hex digest of ``data``."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Return the lowercase SHA-256 hex digest of the file at ``path``."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_pinned_sha256(files: Mapping[str, Path], pinned: Mapping[str, str], *, what: str) -> dict[str, str]:
    """Return ``{name: SHA-256}`` of ``files``; raise unless each equals its pinned value.

    ``files`` and ``pinned`` must have the same keys. Case modules call this for
    the solver binaries or the installed-files lists (``RECORD``) of the pinned
    runtime before the first solver launch, so a changed runtime stops the run
    instead of being recorded as if it were the pinned one.
    """
    if set(files) != set(pinned):
        raise ValueError(f"{what}: files {sorted(files)} and pinned checksums {sorted(pinned)} do not match up")
    actual = {name: sha256_file(Path(path)) for name, path in sorted(files.items())}
    wrong = [f"{name} has {actual[name]}, pinned {pinned[name]}" for name in actual if actual[name] != pinned[name]]
    if wrong:
        raise RuntimeError(f"{what}: SHA-256 differs from the pinned value: " + "; ".join(wrong))
    return actual


def check_record_files(site_packages: Path, record_rel: str, *, what: str) -> int:
    """Re-hash every file that an installed-files list (``RECORD``) names with a hash; return how many.

    The pinned SHA-256 of a ``RECORD`` fixes the list of expected file hashes, not
    the files on disk. This closes that gap: every listed file that carries a hash
    must exist under ``site_packages`` and have that hash, otherwise the run stops.
    Entries without a hash (``RECORD`` itself, byte-code caches) are skipped. Both
    encodings found in the pinned runtime are accepted: URL-safe base64 without
    padding (the wheel standard) and hexadecimal.
    """
    record_path = site_packages / record_rel
    wrong: list[str] = []
    checked = 0
    for row in csv.reader(record_path.read_text(encoding="utf-8").splitlines()):
        if len(row) < 2 or not row[1]:
            continue
        rel, spec = row[0], row[1]
        algorithm, _, expected = spec.partition("=")
        path = site_packages / rel
        if not path.is_file():
            wrong.append(f"{rel} is missing")
            continue
        digest = hashlib.new(algorithm)
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        accepted = {digest.hexdigest(), base64.urlsafe_b64encode(digest.digest()).rstrip(b"=").decode("ascii")}
        if expected not in accepted:
            wrong.append(f"{rel} does not have the listed {algorithm}")
        checked += 1
    if wrong:
        shown = "; ".join(wrong[:5]) + (f"; and {len(wrong) - 5} more" if len(wrong) > 5 else "")
        raise RuntimeError(f"{what}: installed files differ from {record_rel}: {shown}")
    if checked == 0:
        raise RuntimeError(f"{what}: {record_rel} names no file with a hash")
    return checked


def check_archive_sha256(archive: Path, pinned: str, *, what: str) -> dict[str, Any]:
    """Compare a kept download archive with its pinned SHA-256 if the file is on disk.

    Returns ``{"file", "present", "sha256", "sha256_pinned", "verified_at_run_time"}``
    for the run record. A missing archive is not an error (``present: false``,
    nothing verified); an archive with another checksum is.
    """
    result: dict[str, Any] = {
        "file": display_path(archive), "present": archive.is_file(), "sha256": None,
        "sha256_pinned": pinned, "verified_at_run_time": False,
    }
    if result["present"]:
        result["sha256"] = sha256_file(archive)
        if result["sha256"] != pinned:
            raise RuntimeError(f"{what}: {archive} has SHA-256 {result['sha256']}, pinned {pinned}")
        result["verified_at_run_time"] = True
    return result


def _total_ram_gb() -> Optional[float]:
    if sys.platform != "win32":
        try:
            return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
        except (ValueError, OSError, AttributeError):
            return None
    from ctypes import wintypes

    class _MemoryStatusEx(ctypes.Structure):
        _fields_ = [
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = _MemoryStatusEx()
    status.dwLength = ctypes.sizeof(_MemoryStatusEx)
    if not ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return round(status.ullTotalPhys / 2**30, 1)


def host_info() -> dict[str, Any]:
    """Describe the host for provenance: OS, architecture, CPU, RAM. No host or user name."""
    return {
        "logical_cpus": os.cpu_count(),
        "machine": platform.machine(),
        "os": platform.platform(),
        "processor": platform.processor(),
        "ram_gb": _total_ram_gb(),
    }


def platform_string() -> str:
    """Return the one-line platform string stored in every ``run.json``."""
    return f"{platform.platform()} ({platform.machine()})"


# --------------------------------------------------------------------------
# Decks
# --------------------------------------------------------------------------


def compute_deck_hash(deck: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical bytes of ``deck`` without its ``deck_hash`` key (CD-027)."""
    payload = {key: value for key, value in deck.items() if key != "deck_hash"}
    return sha256_bytes(serialize.canonical_bytes(payload))


def load_deck(deck_path: Path, *, expected_case_id: Optional[str] = None) -> dict[str, Any]:
    """Load a benchmark deck and verify ``deck_hash`` and, if given, ``case_id``.

    Raises ``ValueError`` on a hash mismatch: a deck whose bytes changed without a
    new ``deck_hash`` is never run.
    """
    deck = serialize.loads(deck_path.read_bytes())
    if not isinstance(deck, dict):
        raise ValueError(f"deck {deck_path} is not a JSON object")
    recorded = deck.get("deck_hash")
    if not isinstance(recorded, str) or re.fullmatch(r"[0-9a-f]{64}", recorded) is None:
        raise ValueError(f"deck {deck_path} has no valid deck_hash")
    actual = compute_deck_hash(deck)
    if actual != recorded:
        raise ValueError(
            f"deck_hash mismatch for {deck_path}: file says {recorded}, canonical bytes give {actual}"
        )
    if expected_case_id is not None and deck.get("case_id") != expected_case_id:
        raise ValueError(
            f"deck {deck_path} has case_id {deck.get('case_id')!r}, expected {expected_case_id!r}"
        )
    return deck


def deck_run_entry(deck: Mapping[str, Any], engine: str, run_id: Optional[str] = None) -> dict[str, Any]:
    """Return the deck ``runs`` entry for ``engine`` (and ``run_id`` when several exist)."""
    matches = [
        run
        for run in deck["runs"]
        if run["engine"] == engine and (run_id is None or run["run_id"] == run_id)
    ]
    if len(matches) != 1:
        raise ValueError(
            f"deck {deck.get('case_id')!r} has {len(matches)} runs for engine {engine!r}"
            + (f" and run_id {run_id!r}" if run_id else "")
            + "; expected exactly one"
        )
    return matches[0]


def deck_named(deck: Mapping[str, Any], section: str, name: str) -> dict[str, Any]:
    """Return the entry called ``name`` in a deck list section (``geometry``, ``ports``, ...)."""
    matches = [entry for entry in deck[section] if entry.get("name") == name]
    if len(matches) != 1:
        raise ValueError(f"deck section {section!r} has {len(matches)} entries named {name!r}")
    return matches[0]


def resolve_mesh_level(value: Optional[str]) -> Optional[str]:
    """Map a CLI ``--mesh-level`` value (deck name or ``coarse``/``fine``) to a deck level name."""
    if value is None:
        return None
    level = MESH_LEVEL_ALIASES.get(value, value)
    if level not in DECK_MESH_LEVELS:
        raise ValueError(
            f"unknown mesh level {value!r}; use one of {list(DECK_MESH_LEVELS)} "
            f"or the aliases {dict(MESH_LEVEL_ALIASES)}"
        )
    return level


def mesh_settings_hash(mesh_settings: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical bytes of one deck ``mesh_settings`` object."""
    return sha256_bytes(serialize.canonical_bytes(dict(mesh_settings)))


# --------------------------------------------------------------------------
# Writers: canonical JSON, payloads, Touchstone, float32, glb
# --------------------------------------------------------------------------


def write_bytes(path: Path, data: bytes) -> tuple[str, int]:
    """Write ``data`` to ``path`` (parents created); return ``(sha256, size_bytes)``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return sha256_bytes(data), len(data)


def write_text_lf(path: Path, text: str, *, encoding: str = "utf-8") -> tuple[str, int]:
    """Write ``text`` with LF line endings; return ``(sha256, size_bytes)``."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return write_bytes(path, normalized.encode(encoding))


def write_canonical_json(path: Path, value: Any) -> tuple[str, int]:
    """Write ``value`` as canonical JSON (``serialize.canonical_bytes``, CD-022)."""
    return write_bytes(path, serialize.canonical_bytes(value))


def validate_payload(query: str, data: Any) -> models.EMEngineModel:
    """Validate ``data`` as the ``results/load`` payload for ``query`` (``wire.py``)."""
    return wire.validate_results_payload(query, data)


def write_payload(path: Path, query: str, data: Any) -> tuple[models.EMEngineModel, str, int]:
    """Validate a results payload and write it canonically; return ``(model, sha256, size)``.

    The returned model is re-read from the canonical bytes, so it holds exactly the
    numbers a consumer of the file sees (floats rounded to 12 decimals).
    """
    model = validate_payload(query, data)
    raw = serialize.canonical_bytes(model)
    stored = validate_payload(query, serialize.loads(raw))
    digest, size = write_bytes(path, raw)
    return stored, digest, size


def touchstone_text(sparam: wire.SparamPayload, *, comments: Sequence[str] = ()) -> str:
    """Render a Touchstone v1 file: ``# Hz S RI R <z0>``, 2-port order S11 S21 S12 S22.

    Only 1-port and 2-port data with one common reference impedance are supported,
    which covers benchmark decks 1-3 and the contract fixtures.
    """
    if sparam.n_ports not in (1, 2):
        raise NotImplementedError(f"Touchstone writer supports 1 or 2 ports, got {sparam.n_ports}")
    data = serialize.to_canonical_data(sparam)
    assert isinstance(data, dict)
    z0_values = data["z0_ohm"]
    if any(value != z0_values[0] for value in z0_values):
        raise ValueError(f"Touchstone v1 needs one reference impedance, got {z0_values!r}")
    z0 = float(z0_values[0])
    order = [(0, 0)] if sparam.n_ports == 1 else [(0, 0), (1, 0), (0, 1), (1, 1)]
    lines = [f"! {line}" for comment in comments for line in comment.splitlines()]
    lines.append(f"# Hz S RI R {int(z0) if z0.is_integer() else repr(z0)}")
    for index, freq in enumerate(data["freqs_hz"]):
        tokens = [repr(freq)]
        for row, col in order:
            tokens.append(repr(data["s_re"][index][row][col]))
            tokens.append(repr(data["s_im"][index][row][col]))
        lines.append(" ".join(tokens))
    return "\n".join(lines) + "\n"


def write_touchstone(
    path: Path, sparam: wire.SparamPayload, *, comments: Sequence[str] = ()
) -> tuple[str, int]:
    """Write ``sparam`` as Touchstone v1; the suffix must be ``.s<n_ports>p``."""
    expected_suffix = f".s{sparam.n_ports}p"
    if path.suffix != expected_suffix:
        raise ValueError(f"Touchstone file for {sparam.n_ports} port(s) must end in {expected_suffix}")
    return write_text_lf(path, touchstone_text(sparam, comments=comments), encoding="ascii")


def write_f32(path: Path, values: Sequence[float]) -> tuple[str, int]:
    """Write ``values`` as raw little-endian float32 (field slice / SAR volume, CD-041)."""
    for value in values:
        if not math.isfinite(value):
            raise ValueError("float32 payload contains a non-finite value")
    return write_bytes(path, struct.pack(f"<{len(values)}f", *values))


def build_glb(primitives: Sequence[Mapping[str, Any]], *, extras: Optional[Mapping[str, Any]] = None) -> bytes:
    """Build a binary glTF 2.0 file (Z-up, no node transforms) from solver mesh data.

    Each entry of ``primitives`` becomes one node, one mesh and one primitive:

    - ``name``: node and mesh name (use the deck geometry name);
    - ``mode``: ``"lines"`` (index pairs: wire segments, grid lines) or
      ``"triangles"`` (index triples: surface mesh);
    - ``positions``: sequence of ``(x, y, z)`` in metres;
    - ``indices``: flat sequence of vertex indices;
    - ``face_ids`` (optional): one non-negative integer per vertex, stored as the
      ``_FACE_ID`` attribute (UNSIGNED_INT scalar, as in the contract fixtures);
    - ``extras`` (optional): JSON object stored on the node.
    """
    from pygltflib import (
        ARRAY_BUFFER,
        ELEMENT_ARRAY_BUFFER,
        FLOAT,
        GLTF2,
        LINES,
        SCALAR,
        TRIANGLES,
        UNSIGNED_INT,
        VEC3,
        Accessor,
        Asset,
        Buffer,
        BufferView,
        Mesh,
        Node,
        Primitive,
        Scene,
    )

    modes = {"lines": (LINES, 2), "triangles": (TRIANGLES, 3)}
    blob = bytearray()
    views: list[Any] = []
    accessors: list[Any] = []

    def add(data: bytes, component: int, kind: str, count: int, target: int,
            lo: Optional[list[float]] = None, hi: Optional[list[float]] = None) -> int:
        while len(blob) % 4:
            blob.append(0)
        views.append(BufferView(buffer=0, byteOffset=len(blob), byteLength=len(data), target=target))
        blob.extend(data)
        accessors.append(
            Accessor(bufferView=len(views) - 1, byteOffset=0, componentType=component,
                     count=count, type=kind, min=lo, max=hi)
        )
        return len(accessors) - 1

    meshes: list[Any] = []
    nodes: list[Any] = []
    for prim in primitives:
        mode, arity = modes[prim["mode"]]
        positions = [tuple(float(c) for c in point) for point in prim["positions"]]
        indices = [int(i) for i in prim["indices"]]
        if not positions or not indices or len(indices) % arity:
            raise ValueError(f"glb primitive {prim.get('name')!r} has empty or ragged data")
        if min(indices) < 0 or max(indices) >= len(positions):
            raise ValueError(f"glb primitive {prim.get('name')!r} has an index out of range")
        flat = [struct.unpack("<f", struct.pack("<f", c))[0] for point in positions for c in point]
        lo = [min(flat[axis::3]) for axis in range(3)]
        hi = [max(flat[axis::3]) for axis in range(3)]
        attributes: dict[str, int] = {
            "POSITION": add(struct.pack(f"<{len(flat)}f", *flat), FLOAT, VEC3, len(positions),
                            ARRAY_BUFFER, lo, hi)
        }
        face_ids = prim.get("face_ids")
        if face_ids is not None:
            if len(face_ids) != len(positions):
                raise ValueError("glb face_ids must have one entry per vertex")
            attributes["_FACE_ID"] = add(
                struct.pack(f"<{len(face_ids)}I", *[int(v) for v in face_ids]),
                UNSIGNED_INT, SCALAR, len(face_ids), ARRAY_BUFFER,
            )
        index_accessor = add(struct.pack(f"<{len(indices)}I", *indices), UNSIGNED_INT, SCALAR,
                             len(indices), ELEMENT_ARRAY_BUFFER)
        meshes.append(Mesh(name=prim["name"], primitives=[
            Primitive(attributes=attributes, indices=index_accessor, mode=mode)]))
        nodes.append(Node(name=prim["name"], mesh=len(meshes) - 1,
                          extras=dict(prim.get("extras") or {})))

    gltf = GLTF2(
        asset=Asset(version="2.0", generator=GENERATOR_ID, extras=dict(extras or {})),
        scene=0,
        scenes=[Scene(nodes=list(range(len(nodes))))],
        nodes=nodes,
        meshes=meshes,
        accessors=accessors,
        bufferViews=views,
        buffers=[Buffer(byteLength=len(blob))],
    )
    gltf.set_binary_blob(bytes(blob))
    return b"".join(gltf.save_to_bytes())


def write_glb(path: Path, primitives: Sequence[Mapping[str, Any]], *,
              extras: Optional[Mapping[str, Any]] = None) -> tuple[str, int]:
    """Write ``build_glb(primitives)`` to ``path``; return ``(sha256, size_bytes)``."""
    return write_bytes(path, build_glb(primitives, extras=extras))


# --------------------------------------------------------------------------
# progress.jsonl
# --------------------------------------------------------------------------


class ProgressWriter:
    """Collects ``progress.jsonl`` events that are valid against ``run_contract.py``.

    Every event is serialized with ``run_contract.dump_event_line`` and parsed back
    with ``run_contract.parse_event_line`` before it is kept. ``seq`` counts from 0;
    timestamps are the real wall-clock time of the call (UTC).
    """

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self.lines: list[str] = []
        self.completed = False
        self.complete_totals: Optional[tuple[float, Optional[float]]] = None

    def _emit(self, model_cls: type, **fields: Any) -> None:
        if self.completed:
            raise RuntimeError("progress: no event may follow the 'complete' event")
        event = model_cls(run_id=self.run_id, seq=len(self.lines), timestamp=utc_now(), **fields)
        line = run_contract.dump_event_line(event)
        run_contract.parse_event_line(line)
        self.lines.append(line)

    def stage(self, stage: str, status: str, *, message: str = "",
              progress: Optional[float] = None) -> None:
        """Emit a ``stage`` event; ``status`` is ``started`` or ``completed``."""
        self._emit(run_contract.StageEvent, stage=stage, status=status, message=message,
                   progress=progress)

    def metric(self, name: str, value: float, *, unit: str = "", step: Optional[int] = None) -> None:
        """Emit a ``metric`` event."""
        self._emit(run_contract.MetricEvent, name=name, value=float(value), unit=unit, step=step)

    def artifact(self, artifact_kind: str, rel_path: str, *, sha256: Optional[str] = None,
                 size_bytes: Optional[int] = None) -> None:
        """Emit an ``artifact`` event; ``rel_path`` is relative to the run directory."""
        self._emit(run_contract.ArtifactEvent, artifact_kind=artifact_kind, rel_path=rel_path,
                   sha256=sha256, size_bytes=size_bytes)

    def error(self, code: int, message: str, *, fatal: bool = True,
              details: Optional[Mapping[str, Any]] = None) -> None:
        """Emit an ``error`` event with a frozen EMEngine error code."""
        self._emit(run_contract.ErrorEvent, code=code, message=message, fatal=fatal,
                   details=dict(details or {}))

    def complete(self, status: str, exit_code: int, wall_time_s: float,
                 peak_rss_mb: Optional[float]) -> None:
        """Emit the terminal ``complete`` event."""
        self._emit(run_contract.CompleteEvent, status=status, exit_code=exit_code,
                   wall_time_s=wall_time_s, peak_rss_mb=peak_rss_mb)
        self.completed = True
        self.complete_totals = (float(wall_time_s), None if peak_rss_mb is None else float(peak_rss_mb))

    def write(self, path: Path) -> tuple[str, int]:
        """Write the collected events as UTF-8 JSON lines with LF endings."""
        if not self.completed:
            raise RuntimeError("progress: the 'complete' event is missing")
        return write_text_lf(path, "\n".join(self.lines) + "\n")


# --------------------------------------------------------------------------
# Subprocess launch with timeout, wall time and peak memory
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class SubprocessResult:
    """Outcome of one solver subprocess.

    ``peak_rss_mb`` is the largest peak working set (Windows) or peak resident
    set (POSIX) of any single process in the launched process tree. On Windows
    the tree is tracked with a job object and sampled every ``MEMORY_POLL_S``
    seconds, because a venv ``python.exe`` is only a launcher that starts the real
    interpreter as a child; a child's growth during its last poll interval can
    be missed. ``peak_commit_mb`` is the job object's exact peak committed memory
    of any single process in the tree (Windows only; an upper bound for the
    working set). ``stdout``/``stderr`` are empty when the output went to
    ``log_path``.
    """

    command: tuple[str, ...]
    command_display: str
    exit_code: int
    wall_time_s: float
    peak_rss_mb: Optional[float]
    peak_commit_mb: Optional[float]
    stdout: str
    stderr: str
    timed_out: bool


MEMORY_POLL_S: Final[float] = 0.5


class _WindowsJob:
    """Job object around one solver launch: tree kill, peak commit, per-process peak working set."""

    _CREATE_SUSPENDED = 0x00000004
    _KILL_ON_JOB_CLOSE = 0x00002000
    _EXTENDED_LIMIT_INFORMATION = 9
    _BASIC_PROCESS_ID_LIST = 3
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    def __init__(self) -> None:
        from ctypes import wintypes

        class _BasicLimit(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _ExtendedLimit(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BasicLimit),
                ("IoInfo", ctypes.c_ulonglong * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        class _MemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        class _ProcessIdList(ctypes.Structure):
            _fields_ = [
                ("NumberOfAssignedProcesses", wintypes.DWORD),
                ("NumberOfProcessIdsInList", wintypes.DWORD),
                ("ProcessIdList", ctypes.c_size_t * 1024),
            ]

        self._wintypes = wintypes
        self._extended_cls = _ExtendedLimit
        self._counters_cls = _MemoryCounters
        self._id_list_cls = _ProcessIdList
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        self._k32 = k32
        self._peak_working_set = 0
        self.tracks_tree = False
        self.handle = k32.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
        info = _ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = self._KILL_ON_JOB_CLOSE
        k32.SetInformationJobObject(self.handle, self._EXTENDED_LIMIT_INFORMATION,
                                    ctypes.byref(info), ctypes.sizeof(info))

    def adopt_and_resume(self, proc: "subprocess.Popen[bytes]") -> None:
        """Put the suspended ``proc`` into the job, then let it run.

        If Windows refuses the assignment the process still runs, ``tracks_tree``
        stays ``False``, a warning is printed, memory is measured on the launched
        process only, and a timeout falls back to ``taskkill /T``.
        """
        process_handle = self._wintypes.HANDLE(int(proc._handle))  # type: ignore[attr-defined]
        self.tracks_tree = bool(self._k32.AssignProcessToJobObject(self.handle, process_handle))
        if not self.tracks_tree:
            print(f"warning: could not put process {proc.pid} into a job object (error "
                  f"{ctypes.get_last_error()}); peak memory covers the launched process only",
                  file=sys.stderr)
        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtResumeProcess.argtypes = [self._wintypes.HANDLE]
        if ntdll.NtResumeProcess(process_handle) != 0:
            proc.kill()
            raise OSError("NtResumeProcess failed; the solver process could not be started")

    def _working_set(self, process_handle: Any) -> None:
        counters = self._counters_cls()
        counters.cb = ctypes.sizeof(counters)
        if self._k32.K32GetProcessMemoryInfo(process_handle, ctypes.byref(counters), counters.cb):
            self._peak_working_set = max(self._peak_working_set, int(counters.PeakWorkingSetSize))

    def sample(self, proc: "subprocess.Popen[bytes]") -> None:
        """Record the peak working set of the launched process and of every live process in the job."""
        self._working_set(self._wintypes.HANDLE(int(proc._handle)))  # type: ignore[attr-defined]
        ids = self._id_list_cls()
        if not self.tracks_tree or not self._k32.QueryInformationJobObject(
                self.handle, self._BASIC_PROCESS_ID_LIST, ctypes.byref(ids), ctypes.sizeof(ids), None):
            return
        for index in range(min(ids.NumberOfProcessIdsInList, 1024)):
            handle = self._k32.OpenProcess(self._PROCESS_QUERY_LIMITED_INFORMATION, False,
                                           int(ids.ProcessIdList[index]))
            if handle:
                try:
                    self._working_set(handle)
                finally:
                    self._k32.CloseHandle(handle)

    def terminate(self, proc: "subprocess.Popen[bytes]") -> None:
        """Kill the launched process and all its descendants."""
        if self.tracks_tree:
            self._k32.TerminateJobObject(self.handle, 1)
        else:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

    def peaks_mb(self) -> tuple[Optional[float], Optional[float]]:
        """Return ``(peak working set, peak committed memory)`` of the largest process, in MiB."""
        info = self._extended_cls()
        commit: Optional[float] = None
        if self.tracks_tree and self._k32.QueryInformationJobObject(
                self.handle, self._EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info), None):
            commit = info.PeakProcessMemoryUsed / 2**20
        working_set = self._peak_working_set / 2**20 if self._peak_working_set else None
        return working_set, commit

    def close(self) -> None:
        """Release the job handle (kills any process still in the job)."""
        if self.handle:
            self._k32.CloseHandle(self.handle)
            self.handle = None


def display_path(
    path: str | os.PathLike[str],
    *,
    repo_root: Path = REPO_ROOT,
    aliases: Sequence[tuple[Path, Path]] = (),
) -> str:
    """Render ``path`` for records: repository files as ``<repo>/...``, others by name only.

    Run records must not carry user names or machine paths. ``aliases`` is a
    sequence of ``(directory, shown_as)`` pairs: a path inside ``directory`` is
    rendered as if it were inside ``shown_as``. The generator uses it to show a
    file of the temporary staging directory under the unit directory it ends up
    in, so no random staging name reaches a record.
    """
    text = os.fspath(path)
    candidate = Path(text)
    if not candidate.is_absolute():
        return text.replace("\\", "/")
    resolved = candidate.resolve()
    for directory, shown_as in aliases:
        try:
            resolved = shown_as.resolve() / resolved.relative_to(directory.resolve())
            break
        except ValueError:
            continue
    try:
        return "<repo>/" + resolved.relative_to(repo_root).as_posix()
    except ValueError:
        return "<external>/" + resolved.name


def display_command(
    cmd: Sequence[str | os.PathLike[str]], *, aliases: Sequence[tuple[Path, Path]] = ()
) -> str:
    """Render a command line for ``run.json`` with repository-relative paths."""
    parts = [display_path(part, aliases=aliases) for part in cmd]
    return " ".join(f'"{part}"' if " " in part else part for part in parts)


def run_subprocess(
    cmd: Sequence[str | os.PathLike[str]],
    *,
    cwd: Path,
    timeout_s: float,
    env: Optional[Mapping[str, str]] = None,
    log_path: Optional[Path] = None,
    check: bool = True,
    display_aliases: Sequence[tuple[Path, Path]] = (),
) -> SubprocessResult:
    """Run ``cmd`` and capture exit code, wall time and peak memory of its process tree.

    - ``timeout_s``: the whole process tree is killed when it is exceeded; with
      ``check=True`` a ``TimeoutError`` is raised.
    - ``env``: variables added to (or replacing those of) the current environment.
    - ``log_path``: when given, stdout and stderr are streamed into this file
      (use it for long solves so the log survives a crash); otherwise both are
      captured in memory and returned.
    - ``check``: raise ``RuntimeError`` on a non-zero exit code.
    - ``display_aliases``: see ``display_path``; only affects ``command_display``.
    """
    argv = [os.fspath(part) for part in cmd]
    proc_env = None if env is None else {**os.environ, **env}
    windows = sys.platform == "win32"
    job = _WindowsJob() if windows else None
    log_handle = None
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_handle = open(log_path, "wb")
    start = time.perf_counter()
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd),
            env=proc_env,
            stdin=subprocess.DEVNULL,
            stdout=log_handle if log_handle is not None else subprocess.PIPE,
            stderr=subprocess.STDOUT if log_handle is not None else subprocess.PIPE,
            creationflags=_WindowsJob._CREATE_SUSPENDED if windows else 0,
        )
        if job is not None:
            job.adopt_and_resume(proc)
        deadline = start + timeout_s
        timed_out = False
        while True:
            try:
                out_bytes, err_bytes = proc.communicate(timeout=MEMORY_POLL_S)
                break
            except subprocess.TimeoutExpired:
                if job is not None:
                    job.sample(proc)
                if time.perf_counter() >= deadline:
                    timed_out = True
                    if job is not None:
                        job.terminate(proc)
                    proc.kill()
                    out_bytes, err_bytes = proc.communicate()
                    break
        wall_time_s = time.perf_counter() - start
        peak_rss_mb: Optional[float] = None
        peak_commit_mb: Optional[float] = None
        if job is not None:
            job.sample(proc)  # the launched process: its final, exact peak working set
            peak_rss_mb, peak_commit_mb = job.peaks_mb()
        else:  # pragma: no cover - the reference runs are recorded on Windows
            import resource

            usage = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
            peak_rss_mb = usage / (1024.0 * 1024.0) if sys.platform == "darwin" else usage / 1024.0
    finally:
        if log_handle is not None:
            log_handle.close()
        if job is not None:
            job.close()

    result = SubprocessResult(
        command=tuple(argv),
        command_display=display_command(argv, aliases=display_aliases),
        exit_code=int(proc.returncode),
        wall_time_s=wall_time_s,
        peak_rss_mb=peak_rss_mb,
        peak_commit_mb=peak_commit_mb,
        stdout=(out_bytes or b"").decode("utf-8", errors="replace"),
        stderr=(err_bytes or b"").decode("utf-8", errors="replace"),
        timed_out=timed_out,
    )
    if check and timed_out:
        raise TimeoutError(f"{result.command_display} exceeded the {timeout_s:.0f} s timeout and was killed")
    if check and result.exit_code != 0:
        tail = (result.stderr.strip() or result.stdout.strip())[-2000:]
        where = f" (log: {log_path})" if log_path is not None else ""
        raise RuntimeError(f"{result.command_display} exited with code {result.exit_code}{where}: {tail}")
    return result


# --------------------------------------------------------------------------
# Deck pass criteria and convergence, evaluated from the deck's own rule text
# --------------------------------------------------------------------------

_RULE_RE: Final[re.Pattern[str]] = re.compile(r"^(?P<lhs>.+?)\s*(?P<op><=|>=|<|>)\s*(?P<rhs>[-+]?[0-9.eE+-]+)\s*$")
_COMPARATORS: Final[Mapping[str, Callable[[float, float], bool]]] = {
    "<=": operator.le, ">=": operator.ge, "<": operator.lt, ">": operator.gt,
}
_BINARY_OPS: Final[Mapping[type, Callable[[float, float], float]]] = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
}


def _rule_expression(text: str) -> ast.expr:
    """Parse the left side of a deck rule; ``|x|`` means ``abs(x)``."""
    converted, count = re.subn(r"\|([^|]+)\|", r"abs(\1)", text)
    if "|" in converted:
        raise ValueError(f"unbalanced '|' in rule expression {text!r}")
    del count
    return ast.parse(converted, mode="eval").body


def _rule_names(node: ast.AST) -> set[str]:
    return {
        child.id for child in ast.walk(node)
        if isinstance(child, ast.Name) and child.id != "abs"
    }


def _rule_value(node: ast.AST, values: Mapping[str, float]) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.Name):
        return float(values[node.id])
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        operand = _rule_value(node.operand, values)
        return -operand if isinstance(node.op, ast.USub) else operand
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPS:
        return _BINARY_OPS[type(node.op)](_rule_value(node.left, values), _rule_value(node.right, values))
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "abs"
            and len(node.args) == 1 and not node.keywords):
        return abs(_rule_value(node.args[0], values))
    raise ValueError(f"unsupported element in deck rule: {ast.dump(node)}")


def evaluate_pass_criteria(
    deck: Mapping[str, Any],
    measured: Mapping[str, float],
    *,
    quantity_levels: Optional[Mapping[str, str]] = None,
) -> list[dict[str, Any]]:
    """Evaluate every deck ``pass_criteria`` entry from its ``rule`` text.

    A rule is ``<expression> <op> <number>``; the expression may use measured
    quantity ids, reference ids, numbers, ``+ - * /``, parentheses and ``|x|``.
    The number must equal the criterion's ``tolerance`` field (the deck is
    rejected otherwise). A criterion whose expression needs a quantity that is
    not in ``measured`` (for example the other solver's value in a per-engine
    sub-run), or a reference whose value is ``null``, is returned with
    ``status: "not_evaluated"`` and ``passed: null``.

    ``quantity_levels`` maps each measured quantity id to the deck mesh level it
    was measured at. The deck evaluates its criteria on ``finer_2``
    (``REPORTED_LEVEL``). A criterion whose rule uses a quantity measured at
    another level is not a deck verdict: it gets ``status:
    "evaluated_below_reported_level"`` and ``passed: null``; ``value`` is still
    given, and ``rule_holds_at_evaluated_levels`` says whether the rule holds for
    the numbers at hand (information only, never a pass). Without
    ``quantity_levels`` every quantity is taken to be at the reporting level.

    Each result carries: ``id``, ``quantity_id``, ``rule``, ``blocking``,
    ``status``, ``missing``, ``value`` (the evaluated expression), ``operator``,
    ``bound``, ``passed``, ``measured`` (the quantity itself when it was
    measured), ``reference_id``, ``reference_value``, ``tolerance``,
    ``tolerance_unit``, ``quantity_mesh_levels`` (level of every measured
    quantity the rule uses) and ``rule_holds_at_evaluated_levels``.
    """
    references = {ref["id"]: ref for ref in deck.get("references", [])}
    values: dict[str, float] = {key: float(val) for key, val in measured.items()}
    for ref_id, ref in references.items():
        if ref.get("value") is not None:
            values.setdefault(ref_id, float(ref["value"]))
    results: list[dict[str, Any]] = []
    for criterion in deck["pass_criteria"]:
        match = _RULE_RE.match(criterion["rule"])
        if match is None:
            raise ValueError(f"cannot parse pass criterion rule {criterion['rule']!r}")
        bound = float(match.group("rhs"))
        if bound != float(criterion["tolerance"]):
            raise ValueError(
                f"criterion {criterion['id']!r}: rule bound {bound} differs from tolerance {criterion['tolerance']}"
            )
        expression = _rule_expression(match.group("lhs"))
        names = _rule_names(expression)
        missing = sorted(names - set(values))
        used_levels = {
            name: (REPORTED_LEVEL if quantity_levels is None else quantity_levels[name])
            for name in sorted(names & set(measured))
        }
        reference_id = criterion.get("reference_id")
        reference_value = references.get(reference_id, {}).get("value") if reference_id else None
        quantity_id = criterion["quantity_id"]
        result: dict[str, Any] = {
            "blocking": bool(criterion["blocking"]),
            "bound": bound,
            "id": criterion["id"],
            "measured": float(measured[quantity_id]) if quantity_id in measured else None,
            "missing": missing,
            "operator": match.group("op"),
            "passed": None,
            "quantity_id": quantity_id,
            "quantity_mesh_levels": used_levels,
            "reference_id": reference_id,
            "reference_value": reference_value,
            "rule": criterion["rule"],
            "rule_holds_at_evaluated_levels": None,
            "status": "not_evaluated" if missing else "evaluated",
            "tolerance": float(criterion["tolerance"]),
            "tolerance_unit": criterion["tolerance_unit"],
            "value": None,
        }
        if not missing:
            value = _rule_value(expression, values)
            holds = bool(_COMPARATORS[match.group("op")](value, bound))
            result["value"] = value
            result["rule_holds_at_evaluated_levels"] = holds
            if all(level == REPORTED_LEVEL for level in used_levels.values()):
                result["passed"] = holds
            else:
                result["status"] = "evaluated_below_reported_level"
        results.append(result)
    return results


def evaluate_convergence(
    deck: Mapping[str, Any], measured_by_level: Mapping[str, Mapping[str, float]]
) -> dict[str, Any]:
    """Evaluate the deck ``convergence.limits`` between ``finer_1`` and ``finer_2``.

    ``unit: "relative"`` is computed as ``|q(finer_2) - q(finer_1)| / |q(finer_2)|``
    (the deck does not name the denominator; the reported level is used); any
    other unit is the absolute difference. A limit whose quantity was not
    measured at both levels is ``not_evaluated``. A relative change with
    ``q(finer_2) = 0`` is 0 when ``q(finer_1)`` is 0 as well; otherwise it is
    undefined and the check stays ``not_evaluated`` with a ``reason``.
    """
    coarse_level, fine_level = CONVERGENCE_LEVELS
    coarse = measured_by_level.get(coarse_level)
    fine = measured_by_level.get(fine_level)
    checks: list[dict[str, Any]] = []
    for limit in deck["convergence"]["limits"]:
        quantity_id = limit["quantity_id"]
        check: dict[str, Any] = {
            "basis": limit.get("basis"),
            "change": None,
            coarse_level: None,
            fine_level: None,
            "max_change": float(limit["max_change"]),
            "passed": None,
            "quantity_id": quantity_id,
            "status": "not_evaluated",
            "unit": limit["unit"],
        }
        if coarse is not None and fine is not None and quantity_id in coarse and quantity_id in fine:
            v1, v2 = float(coarse[quantity_id]), float(fine[quantity_id])
            check.update({coarse_level: v1, fine_level: v2})
            change: Optional[float]
            if limit["unit"] != "relative":
                change = abs(v2 - v1)
            elif v2 != 0.0:
                change = abs(v2 - v1) / abs(v2)
            else:
                change = 0.0 if v1 == 0.0 else None
            if change is None:
                check["reason"] = f"relative change undefined: the {fine_level} value is zero"
            else:
                check.update({
                    "change": change,
                    "passed": bool(change <= float(limit["max_change"])), "status": "evaluated",
                })
        checks.append(check)
    return {"checks": checks, "levels": list(CONVERGENCE_LEVELS), "rule": deck["convergence"]["rule"]}


def summarize_verdict(criteria: Sequence[Mapping[str, Any]], convergence: Mapping[str, Any]) -> dict[str, Any]:
    """Fold criterion and convergence results into counts and three-valued verdicts.

    ``blocking_criteria_passed`` and ``convergence_passed`` are ``true`` only when
    every (blocking) item was evaluated and passed, ``false`` when at least one
    evaluated item failed, and ``null`` when nothing failed but something could
    not be evaluated. A criterion evaluated below the deck's reporting level has
    ``passed: null``: it is counted in ``criteria_not_evaluated`` and also listed
    in ``criteria_evaluated_below_reported_level``.
    """
    def verdict(items: Sequence[Mapping[str, Any]]) -> Optional[bool]:
        if any(item["passed"] is False for item in items):
            return False
        if any(item["passed"] is None for item in items):
            return None
        return True

    blocking = [item for item in criteria if item["blocking"]]
    return {
        "blocking_criteria_passed": verdict(blocking),
        "convergence_passed": verdict(convergence["checks"]),
        "criteria_evaluated_below_reported_level": sorted(
            item["id"] for item in criteria if item["status"] == "evaluated_below_reported_level"
        ),
        "criteria_failed": sorted(item["id"] for item in criteria if item["passed"] is False),
        "criteria_not_evaluated": sorted(item["id"] for item in criteria if item["passed"] is None),
        "convergence_failed": sorted(
            item["quantity_id"] for item in convergence["checks"] if item["passed"] is False
        ),
        "convergence_not_evaluated": sorted(
            item["quantity_id"] for item in convergence["checks"] if item["passed"] is None
        ),
    }


def criterion_state(item: Mapping[str, Any]) -> str:
    """The word printed for one criterion result: a verdict only at the reporting level."""
    if item["status"] == "evaluated_below_reported_level":
        holds = "holds" if item["rule_holds_at_evaluated_levels"] else "does not hold"
        return f"NO VERDICT (below {REPORTED_LEVEL}; the rule {holds} at the evaluated level)"
    return {True: "PASS", False: "FAIL", None: "NOT EVALUATED"}[item["passed"]]


def run_totals(
    levels: Mapping[str, Mapping[str, Any]],
    levels_not_completed: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> dict[str, Optional[float]]:
    """The wall time and peak memory of one run, defined once for record and events.

    ``wall_time_s`` is the sum over every solver launch made for a mesh level and
    ``peak_rss_mb`` the largest peak working set of any of them: the solve launch
    of each completed level (``wall_time_s``, ``peak_rss_mb``), a set-up-only
    launch made before a level (``setup_wall_time_s``, ``setup_peak_rss_mb``), and
    the launches of levels that were not completed (stopped by a memory guard or
    a time limit, meshed or set up only). ``run.json`` and the ``complete`` event
    of ``progress.jsonl`` both carry these two numbers. The ``*_completed_levels``
    values count only the solve launches of the levels that produced results. A
    key that is absent or ``null`` contributes nothing. Version queries
    (``nec2c -v``) are not launches of a mesh level and are not counted.
    """
    completed = list(levels.values())
    everything = completed + list((levels_not_completed or {}).values())

    def wall(entries: Sequence[Mapping[str, Any]], keys: Sequence[str] = ("wall_time_s",)) -> float:
        return sum(float(entry[key]) for entry in entries for key in keys if entry.get(key) is not None)

    def peak(entries: Sequence[Mapping[str, Any]], keys: Sequence[str] = ("peak_rss_mb",)) -> Optional[float]:
        peaks = [float(entry[key]) for entry in entries for key in keys if entry.get(key) is not None]
        return max(peaks) if peaks else None

    return {
        "peak_rss_completed_levels_mb": peak(completed),
        "peak_rss_mb": peak(everything, ("peak_rss_mb", "setup_peak_rss_mb")),
        "wall_time_completed_levels_s": wall(completed),
        "wall_time_s": wall(everything, ("wall_time_s", "setup_wall_time_s")),
    }


# --------------------------------------------------------------------------
# Case context handed to case modules
# --------------------------------------------------------------------------


class _Lib:
    """Attribute view of this module's globals (``ctx.lib``).

    Works whether ``generate.py`` runs as ``__main__`` or was loaded by path in a
    test, without importing the file a second time.
    """

    def __getattr__(self, name: str) -> Any:
        try:
            return globals()[name]
        except KeyError:
            raise AttributeError(f"tools/reference/generate.py has no helper {name!r}") from None


_LIB: Final[_Lib] = _Lib()


@dataclass
class CaseContext:
    """Everything a case module needs; passed to ``run_case(ctx)``.

    Attributes
    ----------
    case_id, engine:
        The case and the solver engine of this module.
    deck, deck_hash, deck_file:
        The verified deck, its hash, and its repository-relative POSIX path.
    run_dir:
        Empty staging directory. Write every output below it; the generator moves
        it to its final place when ``run_case`` returns without an exception.
    work_dir:
        Scratch directory outside the fixture tree for large temporary solver
        files (field dumps and the like). Deleted after the run unless
        ``--keep-work`` is given.
    final_dir:
        The unit directory ``run_dir`` is moved to after a successful run. Recorded
        command lines show files of ``run_dir`` under this directory.
    mesh_level:
        Deck level name requested with ``--mesh-level`` (aliases resolved), or
        ``None`` when the module should use its default levels.
    timeout_s:
        ``--timeout-s`` value, or ``None`` when the module should use its own.
    lib:
        View of the ``generate`` module, so that case modules reach every helper
        (``ctx.lib.write_payload``, ``ctx.lib.evaluate_pass_criteria``, ...)
        without importing ``generate`` a second time.
    """

    case_id: str
    engine: str
    deck: dict[str, Any]
    deck_hash: str
    deck_file: str
    run_dir: Path
    work_dir: Path
    mesh_level: Optional[str]
    timeout_s: Optional[float]
    deck_run_id: Optional[str] = None
    final_dir: Optional[Path] = None
    repo_root: Path = REPO_ROOT
    lib: Any = field(default_factory=lambda: _LIB, repr=False)
    started_at: datetime = field(default_factory=utc_now)
    commands: list[str] = field(default_factory=list)
    _progress: Optional[ProgressWriter] = field(default=None, repr=False)

    # -- deck access -------------------------------------------------------

    def deck_run(self, run_id: Optional[str] = None) -> dict[str, Any]:
        """Return the deck ``runs`` entry of this module's engine (``DECK_RUN_ID`` if the module set one)."""
        return deck_run_entry(self.deck, self.engine, run_id or self.deck_run_id)

    def select_levels(self, run_entry: Mapping[str, Any], default: Sequence[str]) -> list[dict[str, Any]]:
        """Return the deck ``mesh_levels`` entries to run, in deck order.

        ``--mesh-level`` selects exactly one level; otherwise ``default`` (deck
        level names) is used. Convergence needs both ``finer_1`` and ``finer_2``.
        """
        wanted = [self.mesh_level] if self.mesh_level is not None else list(default)
        by_name = {entry["level"]: entry for entry in run_entry["mesh_levels"]}
        unknown = [name for name in wanted if name not in by_name]
        if unknown:
            raise ValueError(f"deck run {run_entry['run_id']!r} has no mesh level(s) {unknown}")
        return [entry for entry in run_entry["mesh_levels"] if entry["level"] in wanted]

    # -- running the solver ------------------------------------------------

    def progress(self, run_id: str) -> ProgressWriter:
        """Create the ``progress.jsonl`` writer of this run (once per ``run_case``)."""
        if self._progress is not None:
            raise RuntimeError("ctx.progress() was already called for this run")
        self._progress = ProgressWriter(run_id)
        return self._progress

    def run_solver(
        self,
        cmd: Sequence[str | os.PathLike[str]],
        *,
        cwd: Path,
        timeout_s: float,
        env: Optional[Mapping[str, str]] = None,
        log_path: Optional[Path] = None,
        check: bool = True,
    ) -> SubprocessResult:
        """``run_subprocess`` with the ``--timeout-s`` override applied; records the command line."""
        effective = self.timeout_s if self.timeout_s is not None else timeout_s
        aliases = [] if self.final_dir is None else [(self.run_dir, self.final_dir)]
        try:
            result = run_subprocess(cmd, cwd=cwd, timeout_s=effective, env=env, log_path=log_path,
                                    check=check, display_aliases=aliases)
        except BaseException:
            self.commands.append(display_command(cmd, aliases=aliases))
            raise
        self.commands.append(result.command_display)
        return result

    def rel(self, path: Path) -> str:
        """POSIX path of ``path`` relative to ``run_dir`` (for records and artifact events)."""
        return path.resolve().relative_to(self.run_dir.resolve()).as_posix()

    # -- the run record ----------------------------------------------------

    def write_run_record(
        self,
        *,
        deck_run_id: str,
        solver_version: str,
        solver_version_source: str,
        runtime: Mapping[str, Any],
        levels: Mapping[str, Mapping[str, Any]],
        reported_level: str,
        outputs: Mapping[str, str],
        notes: Sequence[str] = (),
        dropped_raw: Sequence[str] = (),
        extra: Optional[Mapping[str, Any]] = None,
        levels_not_completed: Optional[Mapping[str, Mapping[str, Any]]] = None,
    ) -> dict[str, Any]:
        """Write ``run.json`` and ``progress.jsonl`` for this run and return the record.

        Parameters
        ----------
        deck_run_id:
            ``run_id`` of the deck ``runs`` entry that was executed.
        solver_version, solver_version_source:
            The version string the solver itself reported during this run, and how
            it was obtained (for example ``"nec2c.exe -v"``).
        runtime:
            Provenance of the solver runtime: executable or interpreter path
            (``ctx.lib.display_path``), SHA-256 values computed at run time, and
            the pinned checksums they were compared with.
        levels:
            One entry per executed deck mesh level, keyed by level name. Each must
            hold ``mesh_settings`` (the deck object, unchanged), ``mesh``
            (solver-reported mesh facts: cell/element/segment counts, ...),
            ``command_line``, ``exit_code``, ``wall_time_s``, ``peak_rss_mb``,
            ``measured_quantities`` (``{deck quantity id: number}``) and
            ``raw_files`` (paths relative to ``run_dir``). Further keys are kept
            as given (``peak_commit_mb``, solver-printed values, cross-checks).
        reported_level:
            The level whose payloads are in ``outputs/``. The deck criteria are
            evaluated on this level; it should be ``finer_2``.
        outputs:
            ``{name: path relative to run_dir}`` of the payload, Touchstone and
            mesh files of the reported level.
        notes:
            Facts a reader needs to interpret the numbers (modelling choices,
            deck gaps and the fallback used, solver quirks).
        dropped_raw:
            Raw solver files that were not kept, with the reason.
        extra:
            Further case-specific data, stored under ``details``.
        levels_not_completed:
            Deck mesh levels this run was asked for but did not complete (memory
            guard, time budget), keyed by level name. Each entry must
            hold ``reason`` (one sentence) and should hold what was measured
            (mesh size, memory, estimated time). Stored as
            ``mesh_levels_not_completed``; such a level has no payload and no
            measured quantities, and the manifest and case summary repeat the reason.

        The record also gets: the deck's reference rows, ``pass_criteria`` and
        ``convergence`` evaluated by code from the deck rules, a ``verdict``
        summary, and the totals of ``run_totals``: ``wall_time_s`` and
        ``peak_rss_mb`` over every solver launch of the run (the same two numbers
        the ``complete`` event must carry; a mismatch is an error) and
        ``wall_time_completed_levels_s`` / ``peak_rss_completed_levels_mb`` over the
        completed levels only. A criterion is a deck verdict only when
        ``reported_level`` is ``finer_2`` (see ``evaluate_pass_criteria``).
        """
        if self._progress is None or not self._progress.completed:
            raise RuntimeError("emit the progress 'complete' event before write_run_record()")
        required = {"mesh_settings", "mesh", "command_line", "exit_code", "wall_time_s",
                    "peak_rss_mb", "measured_quantities", "raw_files"}
        for name, level in levels.items():
            if name not in DECK_MESH_LEVELS:
                raise ValueError(f"unknown mesh level {name!r} in run record")
            lacking = sorted(required - set(level))
            if lacking:
                raise ValueError(f"mesh level {name!r} record lacks {lacking}")
        if reported_level not in levels:
            raise ValueError(f"reported level {reported_level!r} was not run")
        not_completed = {name: dict(entry) for name, entry in (levels_not_completed or {}).items()}
        for name, entry in not_completed.items():
            if name not in DECK_MESH_LEVELS or name in levels:
                raise ValueError(f"mesh level {name!r} cannot be listed as not completed")
            if not isinstance(entry.get("reason"), str) or not entry["reason"]:
                raise ValueError(f"mesh level {name!r}: a not-completed level needs a reason")
        for rel_path in outputs.values():
            if not (self.run_dir / rel_path).is_file():
                raise FileNotFoundError(f"output {rel_path!r} named in the run record does not exist")

        level_records = {
            name: {**dict(level), "mesh_settings_hash": mesh_settings_hash(level["mesh_settings"])}
            for name, level in levels.items()
        }
        measured = dict(levels[reported_level]["measured_quantities"])
        criteria = evaluate_pass_criteria(
            self.deck, measured, quantity_levels={name: reported_level for name in measured})
        convergence = evaluate_convergence(
            self.deck, {name: level["measured_quantities"] for name, level in levels.items()}
        )
        totals = run_totals(levels, not_completed)
        if self._progress.complete_totals != (totals["wall_time_s"], totals["peak_rss_mb"]):
            raise ValueError(
                "the progress 'complete' event carries wall time / peak memory "
                f"{self._progress.complete_totals}, the run record {totals['wall_time_s'], totals['peak_rss_mb']}; "
                "take both from ctx.lib.run_totals(levels, levels_not_completed)")
        finished = utc_now()
        record: dict[str, Any] = {
            "case_id": self.case_id,
            "command_lines": list(self.commands),
            "convergence": convergence,
            "date": finished.date().isoformat(),
            "deck_file": self.deck_file,
            "deck_hash": self.deck_hash,
            "deck_run_id": deck_run_id,
            "details": dict(extra or {}),
            "dropped_raw": list(dropped_raw),
            "generator": GENERATOR_ID,
            "host": host_info(),
            "measured_quantities": measured,
            "mesh_level": reported_level,
            "mesh_levels": level_records,
            "mesh_levels_not_completed": not_completed,
            "mesh_settings": dict(levels[reported_level]["mesh_settings"]),
            "notes": list(notes),
            "outputs": dict(outputs),
            "pass_criteria": criteria,
            "peak_rss_completed_levels_mb": totals["peak_rss_completed_levels_mb"],
            "peak_rss_mb": totals["peak_rss_mb"],
            "platform": platform_string(),
            "provenance": PROVENANCE,
            "record_format": RUN_RECORD_FORMAT,
            "references": list(self.deck.get("references", [])),
            "reported_level_is_deck_reported_level": reported_level == REPORTED_LEVEL,
            "runtime": dict(runtime),
            "schema_version": SCHEMA_VERSION,
            "solver": self.engine,
            "solver_version": solver_version,
            "solver_version_source": solver_version_source,
            "started": iso_utc(self.started_at),
            "status": "completed",
            "timestamp": iso_utc(finished),
            "verdict": summarize_verdict(criteria, convergence),
            "wall_time_completed_levels_s": totals["wall_time_completed_levels_s"],
            "wall_time_s": totals["wall_time_s"],
        }
        self._progress.write(self.run_dir / EVENTS_FILENAME)
        write_canonical_json(self.run_dir / RUN_RECORD_FILENAME, record)
        return record


# --------------------------------------------------------------------------
# Case module discovery
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class CaseModuleInfo:
    """One discovered case module and where its output goes."""

    case_id: str
    engine: str
    per_engine: bool
    path: Path
    module: ModuleType

    def unit_dir(self, out_root: Path) -> Path:
        """Directory this module's run replaces."""
        if self.per_engine:
            return out_root / self.case_id / SUB_RUNS_DIRNAME / self.engine
        return out_root / self.case_id


def _load_module(path: Path) -> ModuleType:
    name = f"emengine_reference_case_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load case module {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def discover_cases(cases_dir: Path = CASES_DIR) -> dict[str, list[CaseModuleInfo]]:
    """Find case modules by file name and return ``{case_id: [modules]}``.

    - ``<case_id>.py``: the whole case, one engine; output unit ``<out>/<case_id>/``.
    - ``<case_id>__<engine>.py``: one engine of a multi-engine case; output unit
      ``<out>/<case_id>/runs/<engine>/``.

    A case uses one form or the other. Files starting with ``_`` are ignored.
    Each module must define ``CASE_ID``, ``ENGINE``, ``DECK_FILE`` and
    ``run_case(ctx)``; ``CASE_ID``/``ENGINE`` must agree with the file name.
    """
    found: dict[str, list[CaseModuleInfo]] = {}
    for path in sorted(cases_dir.glob("*.py")):
        if path.name.startswith("_"):
            continue
        stem_case, sep, stem_engine = path.stem.partition("__")
        module = _load_module(path)
        case_id = getattr(module, "CASE_ID", None)
        engine = getattr(module, "ENGINE", None)
        deck_file = getattr(module, "DECK_FILE", None)
        problems: list[str] = []
        if case_id != stem_case or _CASE_ID_RE.match(stem_case) is None:
            problems.append(f"CASE_ID {case_id!r} must equal the file name part {stem_case!r}")
        if engine not in _ENGINES:
            problems.append(f"ENGINE {engine!r} must be one of {sorted(_ENGINES)}")
        if sep and engine != stem_engine:
            problems.append(f"ENGINE {engine!r} must equal the file name part {stem_engine!r}")
        if not isinstance(deck_file, str) or not (DECKS_DIR / deck_file).is_file():
            problems.append(f"DECK_FILE {deck_file!r} must name a file in benchmarks/decks/")
        if not callable(getattr(module, "run_case", None)):
            problems.append("run_case(ctx) is missing")
        if problems:
            raise ValueError(f"case module {path.name}: " + "; ".join(problems))
        found.setdefault(stem_case, []).append(
            CaseModuleInfo(case_id=stem_case, engine=str(engine), per_engine=bool(sep), path=path, module=module)
        )
    for case_id, modules in found.items():
        if len(modules) > 1 and not all(info.per_engine for info in modules):
            raise ValueError(
                f"case {case_id!r} mixes {case_id}.py with {case_id}__<engine>.py modules; use one form"
            )
    return found


# --------------------------------------------------------------------------
# Directory replacement, case summary, manifest
# --------------------------------------------------------------------------


def _retry(action: Callable[[], Any], attempts: int = 20, delay_s: float = 0.25) -> Any:
    """Retry a file-system operation that Windows may refuse while a scanner holds a handle."""
    for attempt in range(attempts):
        try:
            return action()
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay_s)
    return None


def _pid_alive(pid: int) -> bool:
    if sys.platform != "win32":  # pragma: no cover - the reference runs are recorded on Windows
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 5  # access denied: the process exists
    try:
        code = wintypes.DWORD()
        return bool(k32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
    finally:
        k32.CloseHandle(handle)


class UnitLock:
    """Lock file ``.<name>.lock`` next to an output unit: one generator process per unit.

    The file holds the owner's process id. A lock whose owner no longer runs is
    taken over. Two processes may work on different cases of the same output
    root at the same time; two on the same unit may not. Two processes on the two
    engines of ONE case are not supported: each rebuilds the case summary after its
    own swap and may read the other sub-run while it is being replaced, and each
    rewrites ``manifest.json``. After any concurrent use run ``--manifest-only``
    once; it re-checks the whole tree.
    """

    def __init__(self, target: Path) -> None:
        self.path = target.with_name(f".{target.name}.lock")

    def __enter__(self) -> "UnitLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    owner = int(self.path.read_text(encoding="ascii").strip() or "0")
                except (OSError, ValueError):
                    owner = 0
                if owner and _pid_alive(owner):
                    raise RuntimeError(
                        f"{self.path.parent / self.path.name[1:-5]} is being generated by process {owner}"
                    ) from None
                self.path.unlink(missing_ok=True)  # stale lock
                continue
            with os.fdopen(fd, "w", encoding="ascii") as handle:
                handle.write(str(os.getpid()))
            return self
        raise RuntimeError(f"could not take the lock {self.path}")

    def __exit__(self, *exc_info: object) -> None:
        self.path.unlink(missing_ok=True)


def replace_directory(target: Path, build: Callable[[Path], None], *, failed_dir: Optional[Path] = None) -> None:
    """Build into an empty staging directory next to ``target``, then swap it in.

    ``build(staging)`` fills the staging directory. On success the old ``target``
    is removed completely and the staging directory takes its name, so nothing of
    an older run remains. If ``build`` raises, ``target`` is left untouched and the
    partial staging directory is moved to ``failed_dir`` (or deleted when
    ``failed_dir`` is ``None``). If the swap itself fails, the old directory is
    put back. The caller holds the ``UnitLock`` of ``target``.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.staging.", dir=target.parent))
    try:
        build(staging)
    except BaseException:
        if failed_dir is not None:
            failed_dir.parent.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(failed_dir, ignore_errors=True)
            shutil.move(str(staging), str(failed_dir))
        else:
            shutil.rmtree(staging, ignore_errors=True)
        raise
    old: Optional[Path] = None
    try:
        if target.exists():
            candidate = target.with_name(f".{target.name}.old.{os.getpid()}")
            _retry(lambda: os.replace(target, candidate))
            old = candidate
        _retry(lambda: os.replace(staging, target))
    except BaseException:
        if old is not None:
            if target.exists():  # only a half-moved staging directory can be here
                shutil.rmtree(target, ignore_errors=True)
            _retry(lambda: os.replace(old, target))
        shutil.rmtree(staging, ignore_errors=True)
        raise
    if old is not None:
        _retry(lambda: shutil.rmtree(old))


class CaseTreeError(ValueError):
    """The files on disk do not fit the case layout; nothing was changed."""


class CaseSummaryError(RuntimeError):
    """A sub-run was replaced but the case summary could not be rebuilt."""


def _check_sub_run_record(record: Mapping[str, Any], record_path: Path, case_id: str, engine: str,
                          deck: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` unless ``record`` is a sub-run of ``case_id`` / ``engine`` for this deck revision."""
    deck_run_ids = {run["run_id"]: run["engine"] for run in deck["runs"]}
    if engine not in {run["engine"] for run in deck["runs"]}:
        raise ValueError(f"sub-run directory {record_path.parent} is not an engine of deck {case_id}")
    if (record.get("case_id") != case_id or record.get("solver") != engine
            or deck_run_ids.get(record.get("deck_run_id")) != engine):
        raise ValueError(f"sub-run record {record_path} does not belong to {case_id} / {engine}")
    if record.get("deck_hash") != deck["deck_hash"]:
        raise ValueError(f"sub-run {record_path} was generated from another deck revision")


def case_tree_problems(out_root: Path, case_id: str, deck: Mapping[str, Any], *,
                       replacing_engine: Optional[str] = None) -> list[str]:
    """What is wrong in ``<out>/<case_id>/`` of a multi-engine case; empty when nothing is.

    Allowed there: the case summary ``run.json`` and ``runs/<engine>/`` for the
    deck's engines, each with a ``run.json`` that belongs to this case, engine and
    deck revision. Anything else (a file of an older layout, a directory of an
    engine the deck no longer has, a sub-run of another deck revision) is
    reported. ``replacing_engine`` is the sub-run about to be replaced; its
    content is not checked. Names starting with ``.`` (locks, staging and backup
    directories of a run in progress) are ignored.
    """
    case_dir = out_root / case_id
    problems: list[str] = []
    if not case_dir.is_dir():
        return problems
    deck_engines = {run["engine"] for run in deck["runs"]}
    for entry in sorted(case_dir.iterdir()):
        if entry.name.startswith(".") or entry.name == SUB_RUNS_DIRNAME:
            continue
        if entry.name == RUN_RECORD_FILENAME and entry.is_file():
            continue
        problems.append(f"{entry.relative_to(out_root).as_posix()}: not part of the layout of a multi-engine case")
    runs_dir = case_dir / SUB_RUNS_DIRNAME
    for entry in sorted(runs_dir.iterdir()) if runs_dir.is_dir() else []:
        relative = entry.relative_to(out_root).as_posix()
        if entry.name.startswith("."):
            continue
        if not entry.is_dir() or entry.name not in deck_engines:
            problems.append(f"{relative}: not a sub-run directory of an engine of the deck")
            continue
        if entry.name == replacing_engine:
            continue
        record_path = entry / RUN_RECORD_FILENAME
        if not record_path.is_file():
            problems.append(f"{relative}: sub-run directory without {RUN_RECORD_FILENAME}")
            continue
        try:
            _check_sub_run_record(serialize.loads(record_path.read_bytes()), record_path, case_id, entry.name, deck)
        except ValueError as exc:
            problems.append(f"{relative}: {exc}")
    return problems


def unit_named_files(unit_dir: Path) -> set[str]:
    """Files (POSIX paths relative to ``unit_dir``) that the unit's own records name.

    These are ``run.json`` and ``progress.jsonl``, every ``outputs`` path and
    every ``raw_files`` path of the run record (completed and not-completed mesh
    levels), and every ``rel_path`` of an ``artifact`` event.
    """
    record = serialize.loads((unit_dir / RUN_RECORD_FILENAME).read_bytes())
    named = {RUN_RECORD_FILENAME, EVENTS_FILENAME}
    named.update(record["outputs"].values())
    for level in record["mesh_levels"].values():
        named.update(level["raw_files"])
    for entry in record.get("mesh_levels_not_completed", {}).values():
        named.update(entry.get("raw_files", []))
    events_path = unit_dir / EVENTS_FILENAME
    if events_path.is_file():
        for line in events_path.read_text(encoding="utf-8").splitlines():
            event = run_contract.parse_event_line(line)
            if event.kind == "artifact":
                named.add(event.rel_path)
    return named


def tree_problems(out_root: Path) -> list[str]:
    """Files under ``out_root`` that no run record accounts for, and named files that are missing.

    Every file in a case directory must be the case summary of a multi-engine
    case or be named by the records of the unit it lies in (``unit_named_files``),
    and every file a unit names must exist. A file that fails this was not
    produced by the run the record describes (left over from an older run or
    layout, or put there by hand); the manifest is not written while one exists.
    """
    problems: list[str] = []
    cases = discover_cases()
    for case_dir in sorted(p for p in out_root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        accounted: set[str] = set()
        modules = cases.get(case_dir.name, [])
        if not modules:
            problems.append(f"{case_dir.name}/: no case module produces this directory")
        for info in modules:
            unit_dir = info.unit_dir(out_root)
            if not (unit_dir / RUN_RECORD_FILENAME).is_file():
                continue
            prefix = unit_dir.relative_to(out_root).as_posix()
            for name in sorted(unit_named_files(unit_dir)):
                accounted.add(f"{prefix}/{name}")
                if not (unit_dir / name).is_file():
                    problems.append(f"{prefix}/{name}: named by the unit's records but not on disk")
            if info.per_engine and (case_dir / RUN_RECORD_FILENAME).is_file():
                accounted.add(f"{case_dir.name}/{RUN_RECORD_FILENAME}")
        for file_path in sorted(p for p in case_dir.rglob("*") if p.is_file()):
            relative = file_path.relative_to(out_root)
            if any(part.startswith(".") for part in relative.parts):
                continue
            if relative.as_posix() not in accounted:
                problems.append(f"{relative.as_posix()}: not named by any run record (outputs, raw_files, "
                                "artifact events)")
    return problems


def write_case_summary(out_root: Path, case_id: str, deck: Mapping[str, Any], deck_file: str) -> Path:
    """Rebuild ``<out>/<case_id>/run.json`` of a multi-engine case from its sub-runs.

    Reads every ``runs/<engine>/run.json`` on disk, merges the measured quantities
    of all engines (reported level, and per mesh level for convergence) and
    evaluates the full deck ``pass_criteria``, including the cross-engine ones,
    whose values are computed from the deck rule text. Sub-runs whose deck hash
    differs from the current deck, or that do not belong to this case and to a
    deck engine, are refused.

    The deck evaluates its criteria on ``finer_2``. A criterion that uses a
    quantity an engine reports at a coarser level is recorded with ``status:
    "evaluated_below_reported_level"`` and ``passed: null`` (see
    ``evaluate_pass_criteria``); ``comparison`` names the level of each engine.
    """
    case_dir = out_root / case_id
    sub_runs: dict[str, Any] = {}
    measured: dict[str, float] = {}
    quantity_levels: dict[str, str] = {}
    by_level: dict[str, dict[str, float]] = {}
    for record_path in sorted((case_dir / SUB_RUNS_DIRNAME).glob(f"*/{RUN_RECORD_FILENAME}")):
        engine = record_path.parent.name
        if engine.startswith("."):
            continue  # staging or backup directory of a run in progress
        record = serialize.loads(record_path.read_bytes())
        _check_sub_run_record(record, record_path, case_id, engine, deck)
        duplicate = sorted(set(measured) & set(record["measured_quantities"]))
        if duplicate:
            raise ValueError(f"quantities {duplicate} are reported by more than one sub-run of {case_id}")
        measured.update(record["measured_quantities"])
        quantity_levels.update({name: record["mesh_level"] for name in record["measured_quantities"]})
        for level, level_record in record["mesh_levels"].items():
            by_level.setdefault(level, {}).update(level_record["measured_quantities"])
        sub_runs[engine] = {
            "date": record["date"],
            # What this engine's set-up replaces although the deck defines it.
            "deck_deviations": [
                {"id": item["id"], "deck": item["deck"], "effect_measured": item["effect_measured"]}
                for item in record.get("details", {}).get("deck_deviations", [])
            ],
            "measured_quantities": record["measured_quantities"],
            "mesh_level": record["mesh_level"],
            "mesh_levels_not_completed": {
                level: entry["reason"]
                for level, entry in record.get("mesh_levels_not_completed", {}).items()
            },
            "mesh_levels_run": sorted(record["mesh_levels"]),
            "path": f"{SUB_RUNS_DIRNAME}/{engine}/{RUN_RECORD_FILENAME}",
            "platform": record["platform"],
            "sha256": sha256_file(record_path),
            "solver": record["solver"],
            "solver_version": record["solver_version"],
            "status": record["status"],
            "wall_time_s": record["wall_time_s"],
        }
    criteria = evaluate_pass_criteria(deck, measured, quantity_levels=quantity_levels)
    derived = {
        item["quantity_id"]: item["value"]
        for item in criteria
        if item["value"] is not None and item["quantity_id"] not in measured
    }
    convergence = evaluate_convergence(deck, by_level)
    reported_levels = {engine: sub_run["mesh_level"] for engine, sub_run in sub_runs.items()}
    summary = {
        "case_id": case_id,
        "comparison": {
            # The criteria use each engine's reported level. They are deck verdicts
            # only for quantities reported at the deck's level; the others carry
            # status "evaluated_below_reported_level" and passed null.
            "all_engines_at_deck_reported_level": bool(sub_runs) and all(
                level == REPORTED_LEVEL for level in reported_levels.values()),
            "deck_reported_level": REPORTED_LEVEL,
            "engines_with_deck_deviations": sorted(
                engine for engine, sub_run in sub_runs.items() if sub_run["deck_deviations"]),
            "reported_level_by_engine": reported_levels,
        },
        "convergence": convergence,
        "date": utc_now().date().isoformat(),
        "deck_file": deck_file,
        "deck_hash": deck["deck_hash"],
        "derived_quantities": derived,
        "engines_expected": sorted({run["engine"] for run in deck["runs"]}),
        "engines_present": sorted(sub_runs),
        "generator": GENERATOR_ID,
        "measured_quantities": measured,
        "pass_criteria": criteria,
        "provenance": PROVENANCE,
        "record_format": CASE_RECORD_FORMAT,
        "references": list(deck.get("references", [])),
        "schema_version": SCHEMA_VERSION,
        "sub_runs": sub_runs,
        "verdict": summarize_verdict(criteria, convergence),
    }
    path = case_dir / RUN_RECORD_FILENAME
    write_canonical_json(path, summary)
    return path


def unit_status(out_root: Path) -> list[dict[str, Any]]:
    """One entry per discovered case module: is its output unit on disk, and what does it hold.

    ``present: false`` means the module has not completed a run into ``out_root``
    (the solver could not run, or the case was never generated); nothing stands in
    for it. For a unit on disk the entry repeats the facts a reader needs before
    trusting the numbers: solver version, reported mesh level, the deck levels
    that were not completed and why, and the verdicts.
    """
    units: list[dict[str, Any]] = []
    for case_id, modules in sorted(discover_cases().items()):
        for info in modules:
            unit_dir = info.unit_dir(out_root)
            entry: dict[str, Any] = {
                "case_id": case_id,
                "deck_file": f"benchmarks/decks/{info.module.DECK_FILE}",
                "engine": info.engine,
                "present": False,
                "unit": unit_dir.relative_to(out_root).as_posix(),
            }
            record_path = unit_dir / RUN_RECORD_FILENAME
            if record_path.is_file():
                record = serialize.loads(record_path.read_bytes())
                entry.update({
                    "blocking_criteria_passed": record["verdict"]["blocking_criteria_passed"],
                    "convergence_passed": record["verdict"]["convergence_passed"],
                    "date": record["date"],
                    "mesh_level": record["mesh_level"],
                    "mesh_levels_not_completed": {
                        level: item["reason"]
                        for level, item in record.get("mesh_levels_not_completed", {}).items()
                    },
                    "mesh_levels_run": sorted(record["mesh_levels"]),
                    "present": True,
                    "reported_level_is_deck_reported_level": record["reported_level_is_deck_reported_level"],
                    "solver_version": record["solver_version"],
                })
            else:
                entry["reason"] = ("no run record on disk: the case module has not completed a run "
                                   "into this output root")
            units.append(entry)
    return units


def build_manifest(out_root: Path) -> dict[str, Any]:
    """Scan every case directory under ``out_root`` and return the manifest object.

    Raises ``CaseTreeError`` when ``tree_problems`` finds a file that no run
    record accounts for or a named file that is missing: such a tree must not be
    stamped with checksums.

    ``files``: one entry per file, sorted by path: ``path`` (POSIX, relative to
    ``out_root``), ``sha256``, ``size_bytes``, ``schema_version``, ``case_id``,
    ``generator``, ``provenance: "reference"``. ``manifest.json`` itself, files
    directly in ``out_root`` (the README) and directories starting with ``.`` are
    not listed. ``units``: see ``unit_status``; it names every expected unit,
    present or not.
    """
    problems = tree_problems(out_root)
    if problems:
        raise CaseTreeError(
            f"{out_root}: the manifest was not built, {len(problems)} file problem(s): " + "; ".join(problems))
    entries: list[dict[str, Any]] = []
    for case_dir in sorted(p for p in out_root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        for file_path in sorted(p for p in case_dir.rglob("*") if p.is_file()):
            relative = file_path.relative_to(out_root)
            if any(part.startswith(".") for part in relative.parts):
                continue
            entries.append({
                "case_id": case_dir.name,
                "generator": GENERATOR_ID,
                "path": relative.as_posix(),
                "provenance": PROVENANCE,
                "schema_version": SCHEMA_VERSION,
                "sha256": sha256_file(file_path),
                "size_bytes": file_path.stat().st_size,
            })
    entries.sort(key=lambda entry: entry["path"])
    return {
        "files": entries,
        "generator": GENERATOR_ID,
        "provenance": PROVENANCE,
        "schema_version": SCHEMA_VERSION,
        "tier": TIER,
        "units": unit_status(out_root),
    }


def write_manifest(out_root: Path) -> Path:
    """Rebuild ``<out_root>/manifest.json`` atomically from the directories on disk."""
    out_root.mkdir(parents=True, exist_ok=True)
    # Another generator process may be swapping a case directory; retry the scan.
    manifest: Optional[dict[str, Any]] = None
    for attempt in range(5):
        try:
            manifest = build_manifest(out_root)
            break
        except (FileNotFoundError, PermissionError):
            if attempt == 4:
                raise
            time.sleep(0.5)
    assert manifest is not None
    path = out_root / MANIFEST_FILENAME
    fd, tmp_name = tempfile.mkstemp(prefix=f".{MANIFEST_FILENAME}.", suffix=".tmp", dir=out_root)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(serialize.canonical_bytes(manifest))
        _retry(lambda: os.replace(tmp_name, path))
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return path


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------


def generate_unit(
    info: CaseModuleInfo,
    *,
    out_root: Path,
    mesh_level: Optional[str],
    timeout_s: Optional[float],
    keep_work: bool,
) -> Path:
    """Run one case module and replace its output unit; return the unit directory.

    A single-engine case replaces the whole case directory. A per-engine module
    replaces only ``runs/<engine>/``, so before the solver starts the rest of the
    case directory is checked (``case_tree_problems``): a leftover file or a
    sibling sub-run that would make the case summary fail raises
    ``CaseTreeError`` and nothing is changed. After the swap the case summary is
    rebuilt; if that fails the old summary is removed (it described the replaced
    sub-run) and ``CaseSummaryError`` is raised.
    """
    deck_path = DECKS_DIR / info.module.DECK_FILE
    deck = load_deck(deck_path, expected_case_id=info.case_id)
    deck_run_id = getattr(info.module, "DECK_RUN_ID", None)
    deck_run_entry(deck, info.engine, deck_run_id)
    if info.per_engine:
        problems = case_tree_problems(out_root, info.case_id, deck, replacing_engine=info.engine)
        if problems:
            raise CaseTreeError(
                f"{info.case_id} [{info.engine}] was not run: clean up {out_root / info.case_id} first: "
                + "; ".join(problems))
    work_dir = Path(tempfile.mkdtemp(prefix=f"emengine-ref-{info.case_id}-{info.engine}-"))
    failed_dir = work_dir / "failed_run_dir"

    def build(staging: Path) -> None:
        ctx = CaseContext(
            case_id=info.case_id,
            engine=info.engine,
            deck=deck,
            deck_hash=deck["deck_hash"],
            deck_file=deck_path.relative_to(REPO_ROOT).as_posix(),
            run_dir=staging,
            final_dir=target,
            work_dir=work_dir,
            mesh_level=mesh_level,
            timeout_s=timeout_s,
            deck_run_id=deck_run_id,
        )
        info.module.run_case(ctx)
        for name in (RUN_RECORD_FILENAME, EVENTS_FILENAME):
            if not (staging / name).is_file():
                raise RuntimeError(f"case module {info.path.name} did not write {name}")
        for line in (staging / EVENTS_FILENAME).read_text(encoding="utf-8").splitlines():
            run_contract.parse_event_line(line)

    target = info.unit_dir(out_root)
    try:
        with UnitLock(target):
            replace_directory(target, build, failed_dir=failed_dir)
    except BaseException:
        print(f"  work directory kept for inspection: {work_dir}", file=sys.stderr)
        raise
    if keep_work:
        print(f"  work directory kept: {work_dir}")
    else:
        shutil.rmtree(work_dir, ignore_errors=True)
    if info.per_engine:
        summary_path = out_root / info.case_id / RUN_RECORD_FILENAME
        with UnitLock(summary_path):
            try:
                write_case_summary(out_root, info.case_id, deck, deck_path.relative_to(REPO_ROOT).as_posix())
            except Exception as exc:
                # The old summary describes the sub-run that was just replaced.
                summary_path.unlink(missing_ok=True)
                raise CaseSummaryError(
                    f"{target} was replaced by the new run, but the case summary could not be rebuilt ({exc}); "
                    f"the old {summary_path.name} of the case was removed") from exc
    return target


def _print_unit_summary(unit_dir: Path) -> None:
    record = serialize.loads((unit_dir / RUN_RECORD_FILENAME).read_bytes())
    print(f"  solver {record['solver']} {record['solver_version']!r}, mesh level {record['mesh_level']}, "
          f"levels run {sorted(record['mesh_levels'])}, wall {record['wall_time_s']:.2f} s, "
          f"peak RSS {record['peak_rss_mb']} MB")
    for name, value in sorted(record["measured_quantities"].items()):
        print(f"    measured {name} = {value!r}")
    for item in record["pass_criteria"]:
        print(f"    criterion {item['id']}: {criterion_state(item)} "
              f"(value {item['value']!r} {item['operator']} {item['bound']!r})")
    for item in record["convergence"]["checks"]:
        state = {True: "PASS", False: "FAIL", None: "NOT EVALUATED"}[item["passed"]]
        print(f"    convergence {item['quantity_id']}: {state} (change {item['change']!r}, limit {item['max_change']!r})")
    for level, entry in sorted(record.get("mesh_levels_not_completed", {}).items()):
        print(f"    mesh level {level} NOT COMPLETED: {entry['reason']}")


def _print_case_summary(case_dir: Path) -> None:
    summary = serialize.loads((case_dir / RUN_RECORD_FILENAME).read_bytes())
    print(f"case summary {summary['case_id']}: engines present {summary['engines_present']} of "
          f"{summary['engines_expected']}, reported levels {summary['comparison']['reported_level_by_engine']}")
    for item in summary["pass_criteria"]:
        print(f"    criterion {item['id']}: {criterion_state(item)} "
              f"(value {item['value']!r} {item['operator']} {item['bound']!r})")
    for item in summary["convergence"]["checks"]:
        state = {True: "PASS", False: "FAIL", None: "NOT EVALUATED"}[item["passed"]]
        print(f"    convergence {item['quantity_id']}: {state} (change {item['change']!r}, limit {item['max_change']!r})")


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Command-line entry point; returns the process exit code."""
    parser = argparse.ArgumentParser(
        description="Generate solver reference fixtures from the benchmark decks (task 1R-08)."
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--case", dest="case_id", help="case id, e.g. wire_dipole_halfwave")
    target.add_argument("--all", action="store_true", help="run every discovered case module")
    target.add_argument("--list", action="store_true", help="list the discovered case modules and exit")
    target.add_argument("--manifest-only", action="store_true",
                        help="only rebuild manifest.json from the case directories on disk")
    parser.add_argument("--engine", help="run only this engine's module of a multi-engine case")
    parser.add_argument(
        "--mesh-level",
        choices=[*DECK_MESH_LEVELS, *MESH_LEVEL_ALIASES],
        help="run one deck mesh level (coarse = base, fine = finer_2); default: the levels the case module chooses",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR,
                        help="output root (default: fixtures/reference)")
    parser.add_argument("--timeout-s", type=float, default=None,
                        help="override the per-solver-launch timeout of the case module")
    parser.add_argument("--keep-work", action="store_true",
                        help="keep the scratch work directory of each run")
    args = parser.parse_args(argv)

    out_root = args.out if args.out.is_absolute() else (REPO_ROOT / args.out)
    if args.manifest_only:
        try:
            print(f"manifest: {write_manifest(out_root)}")
        except CaseTreeError as exc:
            print(f"MANIFEST NOT WRITTEN: {exc}", file=sys.stderr)
            return 1
        return 0

    cases = discover_cases()
    if args.list:
        for case_id, modules in sorted(cases.items()):
            for info in modules:
                print(f"{case_id}  engine={info.engine}  module={info.path.name}  "
                      f"deck={info.module.DECK_FILE}  output={info.unit_dir(Path('<out>')).as_posix()}")
        return 0
    if args.case_id is not None and args.case_id not in cases:
        parser.error(f"unknown case {args.case_id!r}; available: {sorted(cases)}")
    selected = [
        info
        for case_id in (sorted(cases) if args.all else [args.case_id])
        for info in cases[case_id]
        if args.engine is None or info.engine == args.engine
    ]
    if not selected:
        parser.error(f"no case module matches --engine {args.engine!r}")

    mesh_level = resolve_mesh_level(args.mesh_level)
    failures: list[str] = []
    for info in selected:
        label = f"{info.case_id} [{info.engine}]"
        print(f"running {label} ...", flush=True)
        try:
            unit_dir = generate_unit(info, out_root=out_root, mesh_level=mesh_level,
                                     timeout_s=args.timeout_s, keep_work=args.keep_work)
        except CaseSummaryError as exc:
            traceback.print_exc()
            print(f"FAILED {label}: the unit directory WAS replaced by the new run; {exc}", file=sys.stderr)
            failures.append(label)
            continue
        except Exception:  # noqa: BLE001 - report and continue with the other cases
            traceback.print_exc()
            print(f"FAILED {label}: previous output (if any) left unchanged", file=sys.stderr)
            failures.append(label)
            continue
        print(f"generated {label} -> {unit_dir}")
        _print_unit_summary(unit_dir)
    for case_id in sorted({info.case_id for info in selected if info.per_engine}):
        if (out_root / case_id / RUN_RECORD_FILENAME).is_file():
            _print_case_summary(out_root / case_id)
    try:
        print(f"manifest: {write_manifest(out_root)}")
    except CaseTreeError as exc:
        print(f"MANIFEST NOT WRITTEN: {exc}", file=sys.stderr)
        return 1
    if failures:
        print(f"{len(failures)} case module(s) failed: {failures}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
