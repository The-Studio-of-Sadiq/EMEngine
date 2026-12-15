"""Parity tests between the synthetic contract tier and the solver reference tier (task 1R-09).

Every test reads the on-disk fixtures under ``fixtures/contract/`` and
``fixtures/reference/`` plus the benchmark decks under ``benchmarks/decks/``.
No solver is launched, no subprocess is started, and nothing is written into
the repository.

Acceptance of 1R-09: structural differences zero (payloads, Touchstone, and
``progress.jsonl``), numeric deltas at most half the benchmark tolerance,
exceptions listed. Every compared difference between the tiers that the tests
accept is one entry of ``EXCEPTIONS`` below, with its reason; the same table
is mirrored in ``tools/reference/README.md`` under "Contract/reference parity
(1R-09)". An entry that no longer applies fails its test ("stale exception"), so
the table cannot keep entries after the fixtures have been brought into line.

Numeric rule: for each deck pass criterion in ``NUMERIC_CHECKS`` the benchmark
quantity is computed from the contract payloads with the same function the
reference case module uses on the solver payloads; ``delta`` is the absolute
difference to the value in the reference ``run.json`` (divided by the reference
value when the deck tolerance is relative) and the limit is half the deck
tolerance, read from the deck. Solver numbers are never asserted exactly, and
each numeric exception is pinned to the reference mesh level and reference value
it was justified for.

Not compared:
- the amplitude of the WR-90 field slice (the mock is not normalised to 1 W
  incident power; the amplitude is no benchmark quantity);
- the vertex and triangle counts of ``mesh.glb`` (CAD surface against solver
  mesh);
- the run-directory layout and run-record files (contract: ``metadata.json``,
  ``run_spec.json``, ``input_snapshot``, ``solver_raw.log`` inside
  ``runs/<run_id>/``; reference: ``run.json``, ``raw/`` inside the unit
  directory) because the contract tier exercises the Process 2 -> Process 3
  run-contract layout while the reference tier stores multi-level provenance and
  raw solver files in ``run.json`` and ``raw/``;
- cross-solver criterion ``pass_f0_parity`` (``f0_parity_rel_diff`` in deck 03,
  listed in ``NOT_COMPARED_CRITERIA``), because the contract tier has a single
  synthetic patch case and each solver's ``f0`` is compared against it directly.
"""

from __future__ import annotations

import ast
import functools
import hashlib
import importlib.util
import math
import operator
import re
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any, Literal, get_args, get_origin

import pytest
from pygltflib import GLTF2

from emengine.schema import run_contract, serialize, wire

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "fixtures" / "contract"
REFERENCE = ROOT / "fixtures" / "reference"
DECKS_DIR = ROOT / "benchmarks" / "decks"
CASES_DIR = ROOT / "tools" / "reference" / "cases"
REFERENCE_README = ROOT / "tools" / "reference" / "README.md"

ExceptionKind = Literal["structure", "numeric", "sampling", "mesh"]

GLTF_COMPONENT_FLOAT = 5126
GLTF_COMPONENT_UNSIGNED_INT = 5125
INT_PAYLOAD_FIELDS = frozenset({"n_ports", "nx", "ny"})

COMPARATORS: dict[str, Callable[[float, float], bool]] = {
    "<=": operator.le,
    ">=": operator.ge,
    "<": operator.lt,
    ">": operator.gt,
}
_SIMPLE_RULE_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(<=|>=|<|>)\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*$"
)
_README_HEADING_RE = re.compile(r"^##\s+Contract/reference parity \(1R-09\)\s*$", re.MULTILINE)
_NEXT_H2_RE = re.compile(r"^##\s+", re.MULTILINE)


@dataclass(frozen=True)
class ParityPair:
    """Mapping between a contract fixture case and a reference solver unit."""

    contract_case: str
    reference_unit: str
    engine: str
    deck_file: str


PAIRS: tuple[ParityPair, ...] = (
    ParityPair("wire_dipole_halfwave", "wire_dipole_halfwave", "nec2c", "01_dipole.json"),
    ParityPair("rf3d_wr90_waveguide", "rf3d_wr90_waveguide", "emerge", "02_wr90.json"),
    ParityPair("rf3d_patch_2g4", "rf3d_patch_2g4/runs/openems", "openems", "03_patch.json"),
    ParityPair("rf3d_patch_2g4", "rf3d_patch_2g4/runs/emerge", "emerge", "03_patch.json"),
)
PAIR_BY_UNIT: dict[str, ParityPair] = {pair.reference_unit: pair for pair in PAIRS}
PAIR_IDS: tuple[str, ...] = tuple(pair.reference_unit for pair in PAIRS)


@dataclass(frozen=True)
class ParityException:
    """Explicit documented divergence between the contract and reference tiers."""

    id: str
    kind: ExceptionKind
    unit: str
    subject: str
    reason: str
    # Mesh level and measured value of the reference run that a numeric exception
    # relies on. When set, the exception holds only while the reference unit reports
    # that level and value: a regenerated reference needs a new justification.
    reference_mesh_level: str | None = None
    reference_value: float | None = None
    reference_value_rel_tol: float | None = None


# What progress.jsonl holds in each tier, pinned exactly. ``test_progress_parity``
# first finds which aspects differ (each needs a ``progress:*`` exception) and then
# compares both files with these tables, so the stage orders, metric names, metric
# units and artifact kinds that the PX-34..PX-56 reasons describe cannot drift:
# a regenerated reference with another stage order or metric set fails here even
# when the same aspects still differ.
PROGRESS_FACTS_CONTRACT: dict[str, Any] = {
    "event_kinds": ["artifact", "complete", "error", "metric", "stage"],
    "stages": ["mesh", "solve", "postprocess"],
    "metrics": {"cell_count": "cells", "ram_mb": "MB", "residual": ""},
}
PROGRESS_ARTIFACT_KINDS_CONTRACT: dict[str, list[str]] = {
    "wire_dipole_halfwave": ["field_slice", "radiation", "sparam", "touchstone"],
    "rf3d_wr90_waveguide": ["field_slice", "sparam", "touchstone"],
    "rf3d_patch_2g4/runs/openems": ["field_slice", "radiation", "sparam", "touchstone"],
    "rf3d_patch_2g4/runs/emerge": ["field_slice", "radiation", "sparam", "touchstone"],
}
PROGRESS_FACTS_REFERENCE: dict[str, dict[str, Any]] = {
    "wire_dipole_halfwave": {
        "event_kinds": ["artifact", "complete", "metric", "stage"],
        "stages": ["mesh", "solve", "mesh", "solve", "mesh", "solve", "postprocess"],
        "metrics": {"cell_count": "segments", "ram_mb": "MB", "wall_time_s": "s",
                    "zin_im_ohm": "ohm", "zin_re_ohm": "ohm"},
        "artifact_kinds": ["log", "mesh", "other", "radiation", "sparam", "touchstone"],
    },
    "rf3d_wr90_waveguide": {
        "event_kinds": ["artifact", "complete", "metric", "stage"],
        "stages": ["solve", "postprocess"],
        "metrics": {"cell_count": "tets", "ram_mb": "MB", "s21_min_db": "dB",
                    "te10_cutoff_hz": "Hz", "wall_time_s": "s"},
        "artifact_kinds": ["field_slice", "log", "mesh", "other", "sparam", "touchstone"],
    },
    "rf3d_patch_2g4/runs/openems": {
        "event_kinds": ["artifact", "complete", "metric", "stage"],
        "stages": ["solve", "mesh", "solve", "postprocess"],
        "metrics": {"cell_count": "cells", "energy_decay_db": "dB", "estimated_fdtd_wall_time_s": "s",
                    "f0_openems_hz": "Hz", "peak_gain_openems_dbi": "dBi", "ram_mb": "MB",
                    "timesteps": "steps", "wall_time_s": "s"},
        "artifact_kinds": ["log", "mesh", "other", "radiation", "sparam", "touchstone"],
    },
    "rf3d_patch_2g4/runs/emerge": {
        "event_kinds": ["artifact", "complete", "metric", "stage"],
        "stages": ["solve", "mesh", "solve", "mesh", "solve", "postprocess"],
        "metrics": {"cell_count": "tetrahedra", "estimated_memory_mb": "MB", "f0_emerge_hz": "Hz",
                    "peak_gain_emerge_dbi": "dBi", "ram_mb": "MB", "wall_time_s": "s"},
        "artifact_kinds": ["log", "mesh", "other", "radiation", "sparam", "touchstone"],
    },
}

PROGRESS_DIFF_SUBJECTS = frozenset(
    {
        "progress:run_id",
        "progress:event_kinds",
        "progress:stages",
        "progress:metrics",
        "progress:metric_units",
        "progress:artifact_kinds",
    }
)


EXCEPTIONS: tuple[ParityException, ...] = (
    # --- structure ---
    ParityException(
        id="PX-01",
        kind="structure",
        unit="wire_dipole_halfwave",
        subject="payload:field_slice",
        reason=(
            "No benchmark deck defines a 2D field slice plane (deck 01 has probes: []); the "
            "contract mock emits a field_slice payload and .f32 binary for every case, whereas "
            "the reference generator chose to emit a fallback slice only for WR-90 and omits "
            "field_slice for wire_dipole_halfwave (nec2c was run without near-field cards)."
        ),
    ),
    ParityException(
        id="PX-02",
        kind="structure",
        unit="rf3d_patch_2g4/runs/openems",
        subject="payload:field_slice",
        reason=(
            "No benchmark deck defines a 2D field slice plane (deck 03 defines only an NF2FF box "
            "probe); the contract mock emits a field_slice payload for every case, whereas the "
            "reference generator chose to emit a fallback slice only for WR-90 and omits "
            "field_slice for the openEMS patch run."
        ),
    ),
    ParityException(
        id="PX-03",
        kind="structure",
        unit="rf3d_patch_2g4/runs/emerge",
        subject="payload:field_slice",
        reason=(
            "No benchmark deck defines a 2D field slice plane (deck 03 defines only an NF2FF box "
            "probe); the contract mock emits a field_slice payload for every case, whereas the "
            "reference generator chose to emit a fallback slice only for WR-90 and omits "
            "field_slice for the EMerge patch run."
        ),
    ),
    ParityException(
        id="PX-04",
        kind="structure",
        unit="rf3d_wr90_waveguide",
        subject="field_slice.data_f32_path",
        reason=(
            "Same key and type, different path root: the contract fixture is a project, so its "
            "data_f32_path is relative to the project directory (runs/<run_id>/outputs/field_slice.f32); "
            "a reference unit has no project directory and no run id, so its path is relative to the "
            "unit directory (outputs/field_slice.f32). Both resolve to the .f32 file next to the JSON."
        ),
    ),
    # --- numeric ---
    ParityException(
        id="PX-10",
        kind="numeric",
        unit="wire_dipole_halfwave",
        subject="zin_re_ohm",
        reason=(
            "The contract mock pins the deck's induced-EMF resistance of 73 ohm (infinitely thin "
            "wire with sinusoidal current), whereas nec2c's mesh-converged finite-radius MoM "
            "solution at mesh level finer_2 for the deck wire (radius 1e-6 m) yields 76.82 ohm, "
            "a +5.0% difference above the 1.5% half-tolerance (open decision CD-028 in "
            "plan/design/contract-decisions.md)."
        ),
        reference_mesh_level="finer_2",
        reference_value=76.823999999898,
        reference_value_rel_tol=1e-6,
    ),
    ParityException(
        id="PX-11",
        kind="numeric",
        unit="wire_dipole_halfwave",
        subject="zin_im_ohm",
        reason=(
            "The contract mock pins the deck's induced-EMF reactance of 42.5 ohm (infinitely thin "
            "wire with sinusoidal current), whereas nec2c's mesh-converged finite-radius MoM "
            "solution at mesh level finer_2 for the deck wire (radius 1e-6 m) yields 44.00 ohm, "
            "a +3.4% difference above the 1.5% half-tolerance (open decision CD-028 in "
            "plan/design/contract-decisions.md)."
        ),
        reference_mesh_level="finer_2",
        reference_value=43.998000000022,
        reference_value_rel_tol=1e-6,
    ),
    ParityException(
        id="PX-12",
        kind="numeric",
        unit="wire_dipole_halfwave",
        subject="pattern_null_depth_db",
        reason=(
            "The tiers differ in how an exact axial radiation null is stored: the contract mock "
            "floors gain_dbi at -40 dBi (null depth 42.15 dB), whereas the nec2c reference at mesh "
            "level finer_2 stores -200 dBi, an upper bound of the gain, at the samples nec2c prints "
            "at its floor marker (null depth 202.16 dB, a lower bound); both satisfy the deck rule "
            "(>= 30 dB), and the deck leaves exact-null storage unspecified."
        ),
        reference_mesh_level="finer_2",
        reference_value=202.160555041974,
        reference_value_rel_tol=1e-6,
    ),
    ParityException(
        id="PX-13",
        kind="numeric",
        unit="rf3d_patch_2g4/runs/openems",
        subject="peak_gain_openems_dbi",
        reason=(
            "The contract mock sits at 7.0 dBi (near the deck's information-only Balanis "
            "directivity of 7.08 dBi), whereas openEMS at mesh level finer_2 reports 7.75 dBi IEEE "
            "gain (directivity 8.03 dBi and radiation efficiency 0.94 on the finite 100 mm ground "
            "plane), giving a 0.75 dB delta above the 0.25 dB half-tolerance; the deck's "
            "ref_peak_gain is still null pending human sign-off."
        ),
        reference_mesh_level="finer_2",
        reference_value=7.754789452534,
        reference_value_rel_tol=1e-6,
    ),
    ParityException(
        id="PX-14",
        kind="numeric",
        unit="rf3d_patch_2g4/runs/emerge",
        subject="f0_emerge_hz",
        reason=(
            "The EMerge patch sub-run reports mesh level finer_1: finer_2 was not solved because "
            "its estimated solver memory (32145 MB, scaled from the 9737 MB measured at finer_1) is "
            "above the installed RAM (16205 MB); the level was not run, so its memory need is an "
            "estimate. Its finer_1 f0 of 2.3496 GHz is 2.1% below the analytical "
            "reference (outside the band of the deck's +/-1.5% criterion, which gives no verdict "
            "below finer_2), while the contract mock sits at 2.4 GHz (delta ~2.1%, above the 0.75% "
            "half-tolerance)."
        ),
        reference_mesh_level="finer_1",
        reference_value=2349567888.0126405,
        reference_value_rel_tol=1e-6,
    ),
    ParityException(
        id="PX-15",
        kind="numeric",
        unit="rf3d_patch_2g4/runs/emerge",
        subject="peak_gain_emerge_dbi",
        reason=(
            "As with openEMS (PX-13), the contract mock sits at 7.0 dBi (near the information-only "
            "Balanis directivity), whereas EMerge at mesh level finer_1 reports 7.83 dBi IEEE gain, "
            "giving a 0.83 dB delta above the 0.25 dB half-tolerance while ref_peak_gain remains "
            "null pending human sign-off."
        ),
        reference_mesh_level="finer_1",
        reference_value=7.834680027492,
        reference_value_rel_tol=1e-6,
    ),
    # --- sampling ---
    ParityException(
        id="PX-20",
        kind="sampling",
        unit="wire_dipole_halfwave",
        subject="sparam.freqs_hz",
        reason=(
            "The contract mock sweeps 21 frequency points around the centre frequency to populate "
            "a Smith chart, whereas deck 01 defines a single-point run (f_points = 1) so the "
            "nec2c reference carries 1 frequency point."
        ),
    ),
    ParityException(
        id="PX-21",
        kind="sampling",
        unit="wire_dipole_halfwave",
        subject="radiation.theta_rad",
        reason=(
            "Deck 01 specifies no far-field angular grid; the contract mock samples theta at 5 deg "
            "(37 points) whereas the nec2c reference generator uses a 1 deg fallback grid (181 points)."
        ),
    ),
    ParityException(
        id="PX-22",
        kind="sampling",
        unit="rf3d_patch_2g4/runs/openems",
        subject="radiation.theta_rad",
        reason=(
            "Deck 03 specifies no far-field angular grid; the contract mock samples theta at 5 deg "
            "(37 points) whereas the openEMS reference script uses a 2 deg fallback grid (91 points)."
        ),
    ),
    ParityException(
        id="PX-23",
        kind="sampling",
        unit="rf3d_patch_2g4/runs/emerge",
        subject="radiation.theta_rad",
        reason=(
            "Deck 03 specifies no far-field angular grid; the contract mock samples theta at 5 deg "
            "(37 points) whereas the EMerge reference script uses a 1 deg fallback grid (181 points)."
        ),
    ),
    # --- mesh ---
    ParityException(
        id="PX-30",
        kind="mesh",
        unit="wire_dipole_halfwave",
        subject="mesh.glb",
        reason=(
            "Contract expected/mesh.glb is the CAD cylindrical wire surface (triangle mode 4 with "
            "POSITION, NORMAL, and _FACE_ID), whereas the nec2c reference mesh.glb stores the "
            "1D segmented wire centreline as GL_LINES (mode 1) with POSITION only, omitting NORMAL "
            "and _FACE_ID."
        ),
    ),
    ParityException(
        id="PX-31",
        kind="mesh",
        unit="rf3d_wr90_waveguide",
        subject="mesh.glb",
        reason=(
            "Contract expected/mesh.glb is the CAD box surface carrying POSITION, NORMAL, and "
            "_FACE_ID, whereas the EMerge reference mesh.glb is the boundary triangulation of the "
            "solved tetrahedral mesh carrying POSITION and _FACE_ID (box-side face IDs) without NORMAL."
        ),
    ),
    ParityException(
        id="PX-32",
        kind="mesh",
        unit="rf3d_patch_2g4/runs/openems",
        subject="mesh.glb",
        reason=(
            "Contract expected/mesh.glb contains the four CAD geometry nodes (air_box, substrate, "
            "ground_plane, patch_conductor) with POSITION, NORMAL, and _FACE_ID, whereas the "
            "openEMS reference mesh.glb renders the FDTD rectilinear grid cut-planes (fdtd_grid) "
            "plus the PEC sheets (ground_plane, patch_conductor) with POSITION only, omitting "
            "air_box, substrate, NORMAL, and _FACE_ID."
        ),
    ),
    ParityException(
        id="PX-33",
        kind="mesh",
        unit="rf3d_patch_2g4/runs/emerge",
        subject="mesh.glb",
        reason=(
            "Contract expected/mesh.glb contains the four CAD geometry nodes with POSITION, NORMAL, "
            "and _FACE_ID, whereas the EMerge reference mesh.glb exports the FEM surface triangles "
            "of those four nodes plus the solver's feed_port and nf2ff_box surfaces with POSITION "
            "only, omitting NORMAL and _FACE_ID."
        ),
    ),
    # --- structure (progress.jsonl) ---
    ParityException(
        id="PX-34",
        kind="structure",
        unit="wire_dipole_halfwave",
        subject="progress:run_id",
        reason=(
            "Contract progress.jsonl uses a UUID run_id matching the contract run directory name, "
            "whereas the wire_dipole_halfwave reference progress.jsonl uses the deck run_id "
            "'nec2c_halfwave_dipole'."
        ),
    ),
    ParityException(
        id="PX-35",
        kind="structure",
        unit="rf3d_wr90_waveguide",
        subject="progress:run_id",
        reason=(
            "Contract progress.jsonl uses a UUID run_id matching the contract run directory name, "
            "whereas the rf3d_wr90_waveguide reference progress.jsonl uses the deck run_id "
            "'emerge_wr90'."
        ),
    ),
    ParityException(
        id="PX-36",
        kind="structure",
        unit="rf3d_patch_2g4/runs/openems",
        subject="progress:run_id",
        reason=(
            "Contract progress.jsonl uses a UUID run_id matching the contract run directory name, "
            "whereas the openEMS patch reference progress.jsonl uses the deck run_id "
            "'openems_patch_2g4'."
        ),
    ),
    ParityException(
        id="PX-37",
        kind="structure",
        unit="rf3d_patch_2g4/runs/emerge",
        subject="progress:run_id",
        reason=(
            "Contract progress.jsonl uses a UUID run_id matching the contract run directory name, "
            "whereas the EMerge patch reference progress.jsonl uses the deck run_id "
            "'emerge_patch_2g4'."
        ),
    ),
    ParityException(
        id="PX-38",
        kind="structure",
        unit="wire_dipole_halfwave",
        subject="progress:event_kinds",
        reason=(
            "Contract progress.jsonl emits event kinds {artifact, complete, error, metric, stage} "
            "(including a non-fatal warning error event), whereas the wire_dipole_halfwave reference "
            "emits {artifact, complete, metric, stage} without error events."
        ),
    ),
    ParityException(
        id="PX-39",
        kind="structure",
        unit="rf3d_wr90_waveguide",
        subject="progress:event_kinds",
        reason=(
            "Contract progress.jsonl emits event kinds {artifact, complete, error, metric, stage} "
            "(including a non-fatal warning error event), whereas the rf3d_wr90_waveguide reference "
            "emits {artifact, complete, metric, stage} without error events."
        ),
    ),
    ParityException(
        id="PX-40",
        kind="structure",
        unit="rf3d_patch_2g4/runs/openems",
        subject="progress:event_kinds",
        reason=(
            "Contract progress.jsonl emits event kinds {artifact, complete, error, metric, stage} "
            "(including a non-fatal warning error event), whereas the openEMS patch reference "
            "emits {artifact, complete, metric, stage} without error events."
        ),
    ),
    ParityException(
        id="PX-41",
        kind="structure",
        unit="rf3d_patch_2g4/runs/emerge",
        subject="progress:event_kinds",
        reason=(
            "Contract progress.jsonl emits event kinds {artifact, complete, error, metric, stage} "
            "(including a non-fatal warning error event), whereas the EMerge patch reference "
            "emits {artifact, complete, metric, stage} without error events."
        ),
    ),
    ParityException(
        id="PX-42",
        kind="structure",
        unit="wire_dipole_halfwave",
        subject="progress:stages",
        reason=(
            "Contract progress.jsonl uses a single mesh -> solve -> postprocess pass, whereas the "
            "nec2c reference repeats mesh -> solve for each of the three mesh levels (base, "
            "finer_1, finer_2) before postprocess (mesh -> solve -> mesh -> solve -> mesh -> "
            "solve -> postprocess)."
        ),
    ),
    ParityException(
        id="PX-43",
        kind="structure",
        unit="rf3d_wr90_waveguide",
        subject="progress:stages",
        reason=(
            "Contract progress.jsonl uses mesh -> solve -> postprocess (vocabulary {mesh, solve, "
            "postprocess}), whereas the EMerge WR-90 reference omits the mesh stage and runs "
            "solve -> solve -> postprocess for finer_1 and finer_2 (vocabulary {solve, postprocess})."
        ),
    ),
    ParityException(
        id="PX-44",
        kind="structure",
        unit="rf3d_patch_2g4/runs/openems",
        subject="progress:stages",
        reason=(
            "Contract progress.jsonl uses a single mesh -> solve -> postprocess pass, whereas the "
            "openEMS patch reference runs solve for finer_1, then mesh -> solve (a set-up-only "
            "launch that sizes the level, then the FDTD solve) for finer_2, then postprocess "
            "(solve -> mesh -> solve -> postprocess)."
        ),
    ),
    ParityException(
        id="PX-45",
        kind="structure",
        unit="rf3d_patch_2g4/runs/emerge",
        subject="progress:stages",
        reason=(
            "Contract progress.jsonl uses a single mesh -> solve -> postprocess pass, whereas the "
            "EMerge patch reference runs solve for base, then mesh -> solve for finer_1 and for "
            "finer_2 (a mesh-only launch that sizes the level, then the solve; the finer_2 solve "
            "event only records that the level was not solved), then postprocess "
            "(solve -> mesh -> solve -> mesh -> solve -> postprocess)."
        ),
    ),
    ParityException(
        id="PX-46",
        kind="structure",
        unit="wire_dipole_halfwave",
        subject="progress:metrics",
        reason=(
            "Contract progress.jsonl emits metrics {cell_count, ram_mb, residual}, whereas the "
            "nec2c reference omits residual and emits {cell_count, ram_mb, wall_time_s, "
            "zin_im_ohm, zin_re_ohm}."
        ),
    ),
    ParityException(
        id="PX-47",
        kind="structure",
        unit="rf3d_wr90_waveguide",
        subject="progress:metrics",
        reason=(
            "Contract progress.jsonl emits metrics {cell_count, ram_mb, residual}, whereas the "
            "EMerge WR-90 reference omits residual and emits {cell_count, ram_mb, s21_min_db, "
            "te10_cutoff_hz, wall_time_s}."
        ),
    ),
    ParityException(
        id="PX-48",
        kind="structure",
        unit="rf3d_patch_2g4/runs/openems",
        subject="progress:metrics",
        reason=(
            "Contract progress.jsonl emits metrics {cell_count, ram_mb, residual}, whereas the "
            "openEMS patch reference omits residual and emits {cell_count, energy_decay_db, "
            "estimated_fdtd_wall_time_s, f0_openems_hz, peak_gain_openems_dbi, ram_mb, timesteps, "
            "wall_time_s}."
        ),
    ),
    ParityException(
        id="PX-49",
        kind="structure",
        unit="rf3d_patch_2g4/runs/emerge",
        subject="progress:metrics",
        reason=(
            "Contract progress.jsonl emits metrics {cell_count, ram_mb, residual}, whereas the "
            "EMerge patch reference omits residual and emits {cell_count, estimated_memory_mb, "
            "f0_emerge_hz, peak_gain_emerge_dbi, ram_mb, wall_time_s}."
        ),
    ),
    ParityException(
        id="PX-50",
        kind="structure",
        unit="wire_dipole_halfwave",
        subject="progress:metric_units",
        reason=(
            "Metric cell_count has unit 'cells' in the contract progress.jsonl, whereas the nec2c "
            "reference uses unit 'segments'."
        ),
    ),
    ParityException(
        id="PX-51",
        kind="structure",
        unit="rf3d_wr90_waveguide",
        subject="progress:metric_units",
        reason=(
            "Metric cell_count has unit 'cells' in the contract progress.jsonl, whereas the EMerge "
            "WR-90 reference uses unit 'tets'."
        ),
    ),
    ParityException(
        id="PX-52",
        kind="structure",
        unit="rf3d_patch_2g4/runs/emerge",
        subject="progress:metric_units",
        reason=(
            "Metric cell_count has unit 'cells' in the contract progress.jsonl, whereas the EMerge "
            "patch reference uses unit 'tetrahedra'."
        ),
    ),
    ParityException(
        id="PX-53",
        kind="structure",
        unit="wire_dipole_halfwave",
        subject="progress:artifact_kinds",
        reason=(
            "Contract progress.jsonl emits artifact kinds {field_slice, radiation, sparam, "
            "touchstone}, whereas the nec2c reference omits field_slice and adds {log, mesh, other} "
            "({log, mesh, other, radiation, sparam, touchstone})."
        ),
    ),
    ParityException(
        id="PX-54",
        kind="structure",
        unit="rf3d_wr90_waveguide",
        subject="progress:artifact_kinds",
        reason=(
            "Contract progress.jsonl emits artifact kinds {field_slice, sparam, touchstone}, "
            "whereas the EMerge WR-90 reference adds {log, mesh, other} ({field_slice, log, mesh, "
            "other, sparam, touchstone})."
        ),
    ),
    ParityException(
        id="PX-55",
        kind="structure",
        unit="rf3d_patch_2g4/runs/openems",
        subject="progress:artifact_kinds",
        reason=(
            "Contract progress.jsonl emits artifact kinds {field_slice, radiation, sparam, "
            "touchstone}, whereas the openEMS patch reference omits field_slice and adds {log, "
            "mesh, other} ({log, mesh, other, radiation, sparam, touchstone})."
        ),
    ),
    ParityException(
        id="PX-56",
        kind="structure",
        unit="rf3d_patch_2g4/runs/emerge",
        subject="progress:artifact_kinds",
        reason=(
            "Contract progress.jsonl emits artifact kinds {field_slice, radiation, sparam, "
            "touchstone}, whereas the EMerge patch reference omits field_slice and adds {log, "
            "mesh, other} ({log, mesh, other, radiation, sparam, touchstone})."
        ),
    ),
)

MESH_DIFF_DESCRIPTORS: dict[str, tuple[str, ...]] = {
    "wire_dipole_halfwave": (
        "node dipole_wire: attribute NORMAL only in contract",
        "node dipole_wire: attribute _FACE_ID only in contract",
        "node dipole_wire: primitive mode 4 in contract, 1 in reference",
    ),
    "rf3d_wr90_waveguide": (
        "node wr90_vacuum_core: attribute NORMAL only in contract",
    ),
    "rf3d_patch_2g4/runs/openems": (
        "node air_box only in contract",
        "node fdtd_grid only in reference",
        "node ground_plane: attribute NORMAL only in contract",
        "node ground_plane: attribute _FACE_ID only in contract",
        "node patch_conductor: attribute NORMAL only in contract",
        "node patch_conductor: attribute _FACE_ID only in contract",
        "node substrate only in contract",
    ),
    "rf3d_patch_2g4/runs/emerge": (
        "node air_box: attribute NORMAL only in contract",
        "node air_box: attribute _FACE_ID only in contract",
        "node feed_port only in reference",
        "node ground_plane: attribute NORMAL only in contract",
        "node ground_plane: attribute _FACE_ID only in contract",
        "node nf2ff_box only in reference",
        "node patch_conductor: attribute NORMAL only in contract",
        "node patch_conductor: attribute _FACE_ID only in contract",
        "node substrate: attribute NORMAL only in contract",
        "node substrate: attribute _FACE_ID only in contract",
    ),
}

NUMERIC_CHECKS: tuple[tuple[str, str, str], ...] = (
    ("wire_dipole_halfwave", "zin_re_ohm", "pass_zin_re"),
    ("wire_dipole_halfwave", "zin_im_ohm", "pass_zin_im"),
    ("wire_dipole_halfwave", "pattern_phi_variation_db", "pass_pattern_phi_uniformity"),
    ("wire_dipole_halfwave", "pattern_theta_asymmetry_db", "pass_pattern_theta_symmetry"),
    ("wire_dipole_halfwave", "pattern_null_depth_db", "pass_pattern_null_depth"),
    ("wire_dipole_halfwave", "pattern_peak_theta_offset_deg", "pass_pattern_peak_theta"),
    ("rf3d_wr90_waveguide", "te10_cutoff_hz", "pass_te10_cutoff"),
    ("rf3d_wr90_waveguide", "s21_min_db", "pass_s21_min"),
    ("rf3d_patch_2g4/runs/openems", "f0_openems_hz", "pass_f0_openems_vs_ref"),
    ("rf3d_patch_2g4/runs/openems", "peak_gain_openems_dbi", "pass_gain_parity"),
    ("rf3d_patch_2g4/runs/emerge", "f0_emerge_hz", "pass_f0_emerge_vs_ref"),
    ("rf3d_patch_2g4/runs/emerge", "peak_gain_emerge_dbi", "pass_gain_parity"),
)
NUMERIC_CHECK_IDS: tuple[str, ...] = tuple(f"{unit}:{qty}" for unit, qty, _ in NUMERIC_CHECKS)

# Deck pass criteria that are intentionally not checked in NUMERIC_CHECKS: (deck_file, criterion_id) -> reason.
NOT_COMPARED_CRITERIA: dict[tuple[str, str], str] = {
    ("03_patch.json", "pass_f0_parity"): (
        "Cross-solver relative difference f0_parity_rel_diff between openEMS and EMerge; the "
        "contract tier has one synthetic patch case, and each engine's f0 is already checked "
        "against it via pass_f0_openems_vs_ref and pass_f0_emerge_vs_ref."
    ),
}

# Criterion ids where NUMERIC_CHECKS intentionally differs from crit['quantity_id'] or treats
# a one-sided deck threshold bound as a tolerance proxy.
NUMERIC_CRITERION_MAPPING_EXCEPTIONS: dict[str, str] = {
    "pass_pattern_null_depth": (
        "Deck 01 rule is a one-sided minimum threshold ('pattern_null_depth_db >= 30.0'), not a "
        "+/- tolerance; half_tolerance uses half of the recorded threshold (15 dB) as a proxy."
    ),
    "pass_s21_min": (
        "Deck 02 rule is a one-sided minimum threshold ('s21_min_db > -0.1'), not a +/- "
        "tolerance; half_tolerance uses half of the threshold magnitude (0.05 dB) as a proxy."
    ),
    "pass_gain_parity": (
        "Deck 03 criterion pass_gain_parity names quantity_id 'peak_gain_parity_diff_db' "
        "(cross-solver difference), whereas NUMERIC_CHECKS checks each solver's "
        "'peak_gain_openems_dbi' and 'peak_gain_emerge_dbi' individually against the contract "
        "mock using half of its +/-0.5 dB tolerance (0.25 dB)."
    ),
}


# --------------------------------------------------------------------------- helpers


def _load_module_by_path(name: str, path: Path) -> ModuleType:
    """Load a Python module from ``path`` without modifying sys.path."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"cannot load module from {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


DIPOLE_CASE = _load_module_by_path("emengine_parity_case_wire_dipole_halfwave", CASES_DIR / "wire_dipole_halfwave.py")
WR90_CASE = _load_module_by_path("emengine_parity_case_rf3d_wr90_waveguide", CASES_DIR / "rf3d_wr90_waveguide.py")
PATCH_OPENEMS_CASE = _load_module_by_path(
    "emengine_parity_case_rf3d_patch_2g4_openems", CASES_DIR / "rf3d_patch_2g4__openems.py"
)
PATCH_EMERGE_CASE = _load_module_by_path(
    "emengine_parity_case_rf3d_patch_2g4_emerge", CASES_DIR / "rf3d_patch_2g4__emerge.py"
)


def exceptions_for(kind: ExceptionKind, unit: str) -> list[ParityException]:
    """Return all parity exceptions matching ``kind`` and ``unit``."""
    return [exc for exc in EXCEPTIONS if exc.kind == kind and exc.unit == unit]


def find_exception(kind: ExceptionKind, unit: str, subject: str) -> ParityException | None:
    """Look up a single parity exception by ``(kind, unit, subject)``."""
    matches = [
        exc for exc in EXCEPTIONS if exc.kind == kind and exc.unit == unit and exc.subject == subject
    ]
    assert len(matches) <= 1, f"duplicate parity exception for {(kind, unit, subject)}"
    return matches[0] if matches else None


def read_json(path: Path) -> Any:
    """Parse a JSON file with the strict loader."""
    return serialize.loads(path.read_bytes())


@functools.lru_cache(maxsize=None)
def load_deck(deck_filename: str) -> dict[str, Any]:
    """Load a benchmark deck from ``benchmarks/decks/``."""
    path = DECKS_DIR / deck_filename
    assert path.is_file(), f"missing benchmark deck {path}"
    deck = read_json(path)
    assert isinstance(deck, dict)
    return deck


def deck_run_for(deck: dict[str, Any], engine: str) -> dict[str, Any]:
    """Return the single entry of ``deck['runs']`` for ``engine``."""
    runs = [run for run in deck["runs"] if run["engine"] == engine]
    assert len(runs) == 1, f"expected 1 run for engine {engine!r} in deck {deck['case_id']}, got {len(runs)}"
    return runs[0]


def contract_case_root(case_id: str) -> Path:
    """Return ``fixtures/contract/<case_id>``."""
    root = CONTRACT / case_id
    assert root.is_dir(), f"missing contract case directory {root}"
    return root


def contract_run_dir(case_id: str) -> Path:
    """Return the single run directory under ``fixtures/contract/<case_id>/runs/``."""
    runs_root = contract_case_root(case_id) / "runs"
    runs = sorted(p for p in runs_root.iterdir() if p.is_dir())
    assert len(runs) == 1, f"{case_id}: expected 1 contract run directory under {runs_root}, found {runs}"
    return runs[0]


def reference_unit_dir(unit_rel: str) -> Path:
    """Return ``fixtures/reference/<unit_rel>`` and verify run.json exists."""
    unit_dir = REFERENCE / unit_rel
    assert unit_dir.is_dir(), f"missing reference unit directory {unit_dir}"
    assert (unit_dir / "run.json").is_file(), f"missing {unit_dir / 'run.json'}"
    return unit_dir


def _contains_float_type(annotation: Any) -> bool:
    """Return True if a Pydantic field type annotation has ``float`` as a leaf type."""
    if annotation is float:
        return True
    origin = get_origin(annotation)
    if origin is None:
        return False
    return any(_contains_float_type(arg) for arg in get_args(annotation))


def _payload_float_fields(query: str) -> frozenset[str]:
    """Return top-level field names of ``wire.RESULTS_PAYLOAD_MODELS[query]`` whose leaf type is float."""
    model_cls = wire.RESULTS_PAYLOAD_MODELS[query]
    fields = frozenset(
        name for name, info in model_cls.model_fields.items() if _contains_float_type(info.annotation)
    )
    assert not (fields & INT_PAYLOAD_FIELDS), f"{query}: integer field leaked into float set"
    return fields


def _json_signature(
    value: Any,
    *,
    path: str = "$",
    allow_number: bool = False,
    float_fields: frozenset[str] = frozenset(),
) -> Any:
    """Compute a structural JSON signature ignoring list lengths; ints and floats unify only in float fields."""
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "number" if allow_number else "int"
    if isinstance(value, float):
        return "number" if allow_number else "float"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        assert value, f"empty list at {path}"
        elem_sigs = [
            _json_signature(item, path=f"{path}[]", allow_number=allow_number)
            for item in value
        ]
        first = elem_sigs[0]
        assert all(sig == first for sig in elem_sigs[1:]), f"mixed element signatures at {path}: {elem_sigs}"
        return ("list", first)
    if isinstance(value, dict):
        return tuple(
            (
                key,
                _json_signature(
                    val,
                    path=f"{path}.{key}",
                    allow_number=(key in float_fields),
                    float_fields=float_fields,
                ),
            )
            for key, val in sorted(value.items())
        )
    raise AssertionError(f"unsupported JSON value type {type(value).__name__} at {path}")


def _parse_touchstone(path: Path) -> tuple[list[str], list[list[float]]]:
    """Parse Touchstone v1 option lines and numeric data rows."""
    lines = path.read_text(encoding="ascii").splitlines()
    options: list[str] = []
    rows: list[list[float]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("!"):
            continue
        if stripped.startswith("#"):
            options.append(stripped)
            continue
        rows.append([float(tok) for tok in stripped.split()])
    return options, rows


def _primitive_attributes(primitive: Any) -> set[str]:
    """Return present attribute names on a pygltflib primitive."""
    attrs: set[str] = set()
    for key, val in vars(primitive.attributes).items():
        if key == "extras":
            if isinstance(val, dict):
                attrs.update(k for k, v in val.items() if v is not None)
        elif val is not None:
            attrs.add(key)
    return attrs


def _validate_and_index_glb(path: Path, label: str) -> dict[str, dict[str, Any]]:
    """Validate glTF 2.0 invariants on ``path`` and return per-node primitive metadata."""
    gltf = GLTF2.load_from_bytes(path.read_bytes())
    assert gltf.asset is not None and gltf.asset.version == "2.0", f"{label}: expected glTF 2.0"
    assert gltf.nodes, f"{label}: no nodes"

    nodes_by_name: dict[str, dict[str, Any]] = {}
    for node in gltf.nodes:
        for field in ("translation", "rotation", "scale", "matrix"):
            assert getattr(node, field) is None, f"{label} node {node.name!r}: unexpected {field}"
        assert node.name is not None and node.name not in nodes_by_name, (
            f"{label}: missing or duplicate node name {node.name!r}"
        )
        assert node.mesh is not None and 0 <= node.mesh < len(gltf.meshes), (
            f"{label} node {node.name!r}: invalid mesh index {node.mesh!r}"
        )
        mesh = gltf.meshes[node.mesh]
        assert len(mesh.primitives) == 1, f"{label} node {node.name!r}: expected 1 primitive"
        prim = mesh.primitives[0]

        attrs = _primitive_attributes(prim)
        assert "POSITION" in attrs, f"{label} node {node.name!r}: missing POSITION attribute"
        pos_acc = gltf.accessors[prim.attributes.POSITION]
        assert pos_acc.componentType == GLTF_COMPONENT_FLOAT and pos_acc.type == "VEC3", (
            f"{label} node {node.name!r}: POSITION must be FLOAT VEC3, got "
            f"({pos_acc.componentType}, {pos_acc.type})"
        )
        assert pos_acc.min is not None and pos_acc.max is not None and len(pos_acc.min) == 3 and len(pos_acc.max) == 3

        assert prim.indices is not None, f"{label} node {node.name!r}: missing indices"
        idx_acc = gltf.accessors[prim.indices]
        assert idx_acc.componentType == GLTF_COMPONENT_UNSIGNED_INT and idx_acc.type == "SCALAR", (
            f"{label} node {node.name!r}: indices must be UNSIGNED_INT SCALAR, got "
            f"({idx_acc.componentType}, {idx_acc.type})"
        )

        nodes_by_name[node.name] = {
            "mode": 4 if prim.mode is None else prim.mode,
            "attrs": attrs,
            "min": [float(v) for v in pos_acc.min],
            "max": [float(v) for v in pos_acc.max],
        }
    return nodes_by_name


def _compute_unit_quantities(
    pair: ParityPair,
    outputs_dir: Path,
    deck: dict[str, Any],
) -> dict[str, float]:
    """Compute deck measured quantities from ``outputs_dir`` using the reference case module functions."""
    sparam = wire.validate_results_payload("sparam", read_json(outputs_dir / "sparam.json"))
    assert isinstance(sparam, wire.SparamPayload)

    if pair.reference_unit == "wire_dipole_halfwave":
        radiation = wire.validate_results_payload("radiation", read_json(outputs_dir / "radiation.json"))
        assert isinstance(radiation, wire.RadiationPayload)
        return DIPOLE_CASE.measure(sparam, radiation, freq_hz=float(deck["parameters"]["freq_hz"]))

    if pair.reference_unit == "rf3d_wr90_waveguide":
        run_cfg = deck_run_for(deck, pair.engine)
        return WR90_CASE.measure(
            sparam,
            wg_length_m=float(deck["parameters"]["wg_length_m"]),
            c0_m_s=float(deck["constants"]["c0_m_s"]),
            f_anchor_hz=float(run_cfg["f_start_hz"]),
        )

    radiation = wire.validate_results_payload("radiation", read_json(outputs_dir / "radiation.json"))
    assert isinstance(radiation, wire.RadiationPayload)
    if pair.reference_unit == "rf3d_patch_2g4/runs/openems":
        f0_hz, _, _ = PATCH_OPENEMS_CASE.compute_f0_from_sparam(sparam)
        return {
            "f0_openems_hz": float(f0_hz),
            "peak_gain_openems_dbi": float(radiation.peak_gain_dbi),
        }

    if pair.reference_unit == "rf3d_patch_2g4/runs/emerge":
        f0_hz = PATCH_EMERGE_CASE.f0_from_sparam(sparam)
        return {
            "f0_emerge_hz": float(f0_hz),
            "peak_gain_emerge_dbi": float(radiation.peak_gain_dbi),
        }

    raise AssertionError(f"unhandled unit {pair.reference_unit!r}")


@dataclass(frozen=True)
class NumericComparison:
    """Computed numeric parity comparison row for one (unit, quantity_id, criterion_id)."""

    unit: str
    mesh_level: str
    quantity_id: str
    criterion_id: str
    contract_val: float
    reference_val: float
    delta: float
    half_tolerance: float
    tolerance_unit: str
    exception: ParityException | None


def _compute_numeric_comparison(
    unit: str,
    quantity_id: str,
    criterion_id: str,
) -> NumericComparison:
    """Compute the contract value, reference value, delta, and half-tolerance for one check."""
    pair = PAIR_BY_UNIT[unit]
    deck = load_deck(pair.deck_file)
    criteria = {c["id"]: c for c in deck["pass_criteria"]}
    crit = criteria[criterion_id]

    c_outputs = contract_run_dir(pair.contract_case) / "outputs"
    r_dir = reference_unit_dir(pair.reference_unit)
    run_record = read_json(r_dir / "run.json")

    contract_val = _compute_unit_quantities(pair, c_outputs, deck)[quantity_id]
    reference_val = float(run_record["measured_quantities"][quantity_id])

    half_tolerance = abs(float(crit["tolerance"])) / 2.0
    tolerance_unit = str(crit["tolerance_unit"])
    if tolerance_unit == "relative":
        delta = abs(contract_val - reference_val) / abs(reference_val)
    else:
        delta = abs(contract_val - reference_val)

    return NumericComparison(
        unit=unit,
        mesh_level=str(run_record["mesh_level"]),
        quantity_id=quantity_id,
        criterion_id=criterion_id,
        contract_val=contract_val,
        reference_val=reference_val,
        delta=delta,
        half_tolerance=half_tolerance,
        tolerance_unit=tolerance_unit,
        exception=find_exception("numeric", unit, quantity_id),
    )


def _read_progress_events(path: Path) -> list[dict[str, Any]]:
    """Parse ``progress.jsonl``, validating each line against the run contract event schema."""
    events: list[dict[str, Any]] = []
    prev_seq: int | None = None
    for line_no, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw_line.strip():
            continue
        run_contract.parse_event_line(raw_line)
        event = serialize.loads(raw_line.encode("utf-8"))
        assert isinstance(event, dict), f"{path}:{line_no}: expected JSON object"
        seq = int(event["seq"])
        if prev_seq is not None:
            assert seq > prev_seq, f"{path}:{line_no}: non-increasing seq {seq} after {prev_seq}"
        prev_seq = seq
        events.append(event)
    assert events, f"{path}: empty progress.jsonl"
    return events


def _collapsed_stage_order(events: list[dict[str, Any]]) -> list[str]:
    """Return the sequence of stage names with consecutive duplicates collapsed."""
    order: list[str] = []
    for event in events:
        if event["kind"] == "stage":
            stage = str(event["stage"])
            if not order or order[-1] != stage:
                order.append(stage)
    return order


def _keys_by_kind(events: list[dict[str, Any]], label: str) -> dict[str, set[str]]:
    """Return ``event['kind'] -> key_set`` and assert every event of a kind shares the same keys."""
    by_kind: dict[str, set[str]] = {}
    for event in events:
        kind = str(event["kind"])
        keys = set(event.keys())
        if kind not in by_kind:
            by_kind[kind] = keys
        else:
            assert keys == by_kind[kind], (
                f"{label}: inconsistent key set for event kind {kind!r}: {sorted(keys)} vs {sorted(by_kind[kind])}"
            )
    return by_kind


def _metric_units(events: list[dict[str, Any]], label: str) -> dict[str, str]:
    """Return ``metric_name -> unit`` and assert each metric name uses one consistent unit."""
    units: dict[str, str] = {}
    for event in events:
        if event["kind"] != "metric":
            continue
        name = str(event["name"])
        unit = str(event["unit"])
        if name not in units:
            units[name] = unit
        else:
            assert unit == units[name], f"{label}: metric {name!r} has mixed units {units[name]!r} vs {unit!r}"
    return units


def _s11_locus_signed_area(sparam: wire.SparamPayload) -> float:
    """Return the summed 2D cross product of successive one-port S11 points (negative = clockwise)."""
    assert sparam.n_ports == 1 and len(sparam.freqs_hz) >= 2
    s11 = [(sparam.s_re[idx][0][0], sparam.s_im[idx][0][0]) for idx in range(len(sparam.freqs_hz))]
    return sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(s11, s11[1:]))


def _check_patch_s11_phase_convention(
    c_sparam: wire.SparamPayload,
    r_sparam: wire.SparamPayload,
    label: str,
) -> None:
    """Verify both tiers' broadband one-port patch S11 loci rotate clockwise with frequency."""
    c_area = _s11_locus_signed_area(c_sparam)
    r_area = _s11_locus_signed_area(r_sparam)
    assert c_area < 0.0 and r_area < 0.0, (
        f"{label}: S11 locus must rotate clockwise in both tiers (cross_sum < 0), "
        f"got contract={c_area!r}, reference={r_area!r}"
    )


def _half_ulp(num_str: str) -> float:
    """Return half of one unit in the last printed digit of a decimal or scientific literal."""
    s = num_str.strip()
    if "e" in s.lower():
        mantissa, exp = s.lower().split("e")
        exp_i = int(exp)
        decimals = len(mantissa.split(".")[1]) if "." in mantissa else 0
        return 0.5 * (10.0 ** (exp_i - decimals))
    decimals = len(s.split(".")[1]) if "." in s else 0
    return 0.5 * (10.0 ** (-decimals))


def _readme_parity_section() -> str:
    """Return the text of '## Contract/reference parity (1R-09)' in tools/reference/README.md."""
    text = REFERENCE_README.read_text(encoding="utf-8")
    match = _README_HEADING_RE.search(text)
    if match is None:
        pytest.fail(
            f"Add the heading '## Contract/reference parity (1R-09)' to {REFERENCE_README.relative_to(ROOT)} "
            f"listing every parity exception id ({', '.join(exc.id for exc in EXCEPTIONS)})."
        )
    rest = text[match.end():]
    next_h2 = _NEXT_H2_RE.search(rest)
    return rest[:next_h2.start()] if next_h2 is not None else rest


# --------------------------------------------------------------------------- 2. payload type parity


@pytest.mark.parametrize("pair", PAIRS, ids=PAIR_IDS)
def test_payload_type_parity(pair: ParityPair) -> None:
    """Payload types and Touchstone suffixes match across tiers up to explicit structure exceptions."""
    c_outputs = contract_run_dir(pair.contract_case) / "outputs"
    r_dir = reference_unit_dir(pair.reference_unit)
    r_outputs = r_dir / "outputs"

    deck = load_deck(pair.deck_file)
    run_record = read_json(r_dir / "run.json")
    assert run_record["deck_hash"] == deck["deck_hash"]
    assert run_record["solver"] == pair.engine
    assert run_record["mesh_level"] in {"base", "finer_1", "finer_2"}
    assert [c["id"] for c in run_record["pass_criteria"]] == [c["id"] for c in deck["pass_criteria"]]

    c_types = {p.stem for p in c_outputs.glob("*.json")}
    r_types = {p.stem for p in r_outputs.glob("*.json")}
    diffs = {f"payload:{t}" for t in (c_types ^ r_types)}
    expected = {
        exc.subject
        for exc in exceptions_for("structure", pair.reference_unit)
        if exc.subject.startswith("payload:")
    }

    missing_exceptions = sorted(diffs - expected)
    stale_exceptions = sorted(expected - diffs)
    assert not missing_exceptions, (
        f"{pair.reference_unit}: unlisted structural payload differences: {missing_exceptions}"
    )
    assert not stale_exceptions, (
        f"{pair.reference_unit}: stale structure exception(s) no longer differ: {stale_exceptions}"
    )

    c_ts = sorted(p for p in c_outputs.iterdir() if re.fullmatch(r"\.s\d+p", p.suffix))
    r_ts = sorted(p for p in r_outputs.iterdir() if re.fullmatch(r"\.s\d+p", p.suffix))
    assert len(c_ts) == 1 and len(r_ts) == 1, (
        f"{pair.reference_unit}: expected one Touchstone file in each tier, got {c_ts} vs {r_ts}"
    )
    assert c_ts[0].suffix == r_ts[0].suffix


# --------------------------------------------------------------------------- 2b. progress.jsonl parity


@pytest.mark.parametrize("pair", PAIRS, ids=PAIR_IDS)
def test_progress_parity(pair: ParityPair) -> None:
    """progress.jsonl events match schema, common key sets, and explicit progress:* structure exceptions."""
    deck = load_deck(pair.deck_file)
    run_cfg = deck_run_for(deck, pair.engine)
    c_run = contract_run_dir(pair.contract_case)
    r_dir = reference_unit_dir(pair.reference_unit)

    c_events = _read_progress_events(c_run / "progress.jsonl")
    r_events = _read_progress_events(r_dir / "progress.jsonl")

    c_run_ids = {str(e["run_id"]) for e in c_events}
    r_run_ids = {str(e["run_id"]) for e in r_events}
    assert len(c_run_ids) == 1 and len(r_run_ids) == 1
    c_run_id = next(iter(c_run_ids))
    r_run_id = next(iter(r_run_ids))
    # Contract run_id is a UUID matching the run directory name; reference run_id is the deck run_id.
    assert str(uuid.UUID(c_run_id)) == c_run_id == c_run.name
    assert r_run_id == run_cfg["run_id"]

    c_keys = _keys_by_kind(c_events, f"contract:{pair.contract_case}")
    r_keys = _keys_by_kind(r_events, f"reference:{pair.reference_unit}")
    c_kinds = set(c_keys)
    r_kinds = set(r_keys)
    for common_kind in sorted(c_kinds & r_kinds):
        assert c_keys[common_kind] == r_keys[common_kind], (
            f"{pair.reference_unit} progress {common_kind}: key sets differ "
            f"{sorted(c_keys[common_kind])} vs {sorted(r_keys[common_kind])}"
        )

    c_stages = _collapsed_stage_order(c_events)
    r_stages = _collapsed_stage_order(r_events)
    assert c_stages == ["mesh", "solve", "postprocess"]
    assert set(r_stages) <= {"mesh", "solve", "postprocess"} and r_stages[-1] == "postprocess"

    c_metric_units = _metric_units(c_events, f"contract:{pair.contract_case}")
    r_metric_units = _metric_units(r_events, f"reference:{pair.reference_unit}")
    assert set(c_metric_units) == {"cell_count", "ram_mb", "residual"}
    assert c_metric_units["cell_count"] == "cells"

    c_art_kinds = {str(e["artifact_kind"]) for e in c_events if e["kind"] == "artifact"}
    r_art_kinds = {str(e["artifact_kind"]) for e in r_events if e["kind"] == "artifact"}

    diffs: set[str] = set()
    if c_run_id != r_run_id:
        diffs.add("progress:run_id")
    if c_kinds != r_kinds:
        diffs.add("progress:event_kinds")
    if c_stages != r_stages or set(c_stages) != set(r_stages):
        diffs.add("progress:stages")
    if set(c_metric_units) != set(r_metric_units):
        diffs.add("progress:metrics")
    for metric_name in sorted(set(c_metric_units) & set(r_metric_units)):
        if c_metric_units[metric_name] != r_metric_units[metric_name]:
            diffs.add("progress:metric_units")
    if c_art_kinds != r_art_kinds:
        diffs.add("progress:artifact_kinds")

    expected = {
        exc.subject
        for exc in exceptions_for("structure", pair.reference_unit)
        if exc.subject.startswith("progress:")
    }
    missing_exceptions = sorted(diffs - expected)
    stale_exceptions = sorted(expected - diffs)
    assert not missing_exceptions, (
        f"{pair.reference_unit}: unlisted progress.jsonl differences: {missing_exceptions}"
    )
    assert not stale_exceptions, (
        f"{pair.reference_unit}: stale progress.jsonl exception(s) no longer differ: {stale_exceptions}"
    )

    # The differences are pinned exactly, not only by aspect.
    assert {
        "event_kinds": sorted(c_kinds), "stages": c_stages, "metrics": dict(sorted(c_metric_units.items())),
    } == PROGRESS_FACTS_CONTRACT, f"contract:{pair.contract_case}: progress.jsonl content changed"
    assert sorted(c_art_kinds) == PROGRESS_ARTIFACT_KINDS_CONTRACT[pair.reference_unit]
    assert {
        "event_kinds": sorted(r_kinds), "stages": r_stages, "metrics": dict(sorted(r_metric_units.items())),
        "artifact_kinds": sorted(r_art_kinds),
    } == PROGRESS_FACTS_REFERENCE[pair.reference_unit], (
        f"reference:{pair.reference_unit}: progress.jsonl content changed; update PROGRESS_FACTS_REFERENCE "
        "and the reasons of the progress:* exceptions"
    )

    # The terminal event of the reference file is the run record's own totals (same definition).
    r_record = read_json(r_dir / "run.json")
    assert r_events[-1]["kind"] == "complete" and r_events[-1]["status"] == r_record["status"] == "completed"
    assert r_events[-1]["wall_time_s"] == r_record["wall_time_s"]
    assert r_events[-1]["peak_rss_mb"] == r_record["peak_rss_mb"]
    artifact_paths = {str(e["rel_path"]) for e in r_events if e["kind"] == "artifact"}
    assert set(r_record["outputs"].values()) <= artifact_paths, (
        f"{pair.reference_unit}: an output of the run record has no artifact event")
    for event in r_events:
        if event["kind"] == "artifact":
            target = r_dir / str(event["rel_path"])
            assert target.is_file() and event["size_bytes"] == target.stat().st_size
            assert event["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()


# --------------------------------------------------------------------------- 3. structural signatures


@pytest.mark.parametrize("pair", PAIRS, ids=PAIR_IDS)
def test_structural_signature_parity(pair: ParityPair) -> None:
    """Common JSON payloads are canonical, validate, share structural signatures, and match n_ports/z0_ohm."""
    c_outputs = contract_run_dir(pair.contract_case) / "outputs"
    r_outputs = reference_unit_dir(pair.reference_unit) / "outputs"

    common = sorted({p.stem for p in c_outputs.glob("*.json")} & {p.stem for p in r_outputs.glob("*.json")})
    assert "sparam" in common

    for query in common:
        c_path = c_outputs / f"{query}.json"
        r_path = r_outputs / f"{query}.json"
        c_raw = c_path.read_bytes()
        r_raw = r_path.read_bytes()
        c_parsed = serialize.loads(c_raw)
        r_parsed = serialize.loads(r_raw)

        assert c_raw == serialize.canonical_bytes(c_parsed), f"{c_path} is not canonical JSON"
        assert r_raw == serialize.canonical_bytes(r_parsed), f"{r_path} is not canonical JSON"

        c_model = wire.validate_results_payload(query, c_parsed)
        r_model = wire.validate_results_payload(query, r_parsed)

        float_fields = _payload_float_fields(query)
        c_sig = _json_signature(c_parsed, path=f"contract:{query}", float_fields=float_fields)
        r_sig = _json_signature(r_parsed, path=f"reference:{query}", float_fields=float_fields)
        assert c_sig == r_sig, f"{pair.reference_unit} {query}: structural JSON signature mismatch"

        if query == "sparam":
            assert isinstance(c_model, wire.SparamPayload) and isinstance(r_model, wire.SparamPayload)
            assert c_model.n_ports == r_model.n_ports
            assert len(c_model.z0_ohm) == len(r_model.z0_ohm)
            assert c_model.z0_ohm == r_model.z0_ohm
            assert all(z == 50.0 for z in c_model.z0_ohm)


# --------------------------------------------------------------------------- 4. Touchstone parity


@pytest.mark.parametrize("pair", PAIRS, ids=PAIR_IDS)
def test_touchstone_parity(pair: ParityPair) -> None:
    """Both Touchstone files use '# Hz S RI R 50', share column count, and equal their own sparam.json."""
    c_outputs = contract_run_dir(pair.contract_case) / "outputs"
    r_outputs = reference_unit_dir(pair.reference_unit) / "outputs"

    col_counts: dict[str, int] = {}
    for tier_name, out_dir in (("contract", c_outputs), ("reference", r_outputs)):
        sparam = wire.validate_results_payload("sparam", read_json(out_dir / "sparam.json"))
        assert isinstance(sparam, wire.SparamPayload)
        n = sparam.n_ports
        ts_path = out_dir / f"sparam.s{n}p"
        assert ts_path.is_file(), f"{pair.reference_unit} ({tier_name}): missing {ts_path.name}"

        options, rows = _parse_touchstone(ts_path)
        assert options == ["# Hz S RI R 50"], f"{pair.reference_unit} ({tier_name}): options={options!r}"
        assert len(rows) == len(sparam.freqs_hz)

        order = [(0, 0)] if n == 1 else [(0, 0), (1, 0), (0, 1), (1, 1)]
        expected_cols = 1 + 2 * len(order)
        for idx, row in enumerate(rows):
            assert len(row) == expected_cols
            expected = [sparam.freqs_hz[idx]]
            for out_port, in_port in order:
                expected.append(sparam.s_re[idx][out_port][in_port])
                expected.append(sparam.s_im[idx][out_port][in_port])
            assert row == expected, f"{pair.reference_unit} ({tier_name}) row {idx}: Touchstone != sparam.json"
        col_counts[tier_name] = expected_cols

    assert col_counts["contract"] == col_counts["reference"]


# --------------------------------------------------------------------------- 5. field slice parity


def test_field_slice_parity() -> None:
    """When both tiers emit field_slice (wr90), grid geometry and .f32 sizes match; amplitudes are not compared."""
    # Note: deck 02 (02_wr90.json) defines probes: [], and
    # tools/reference/solver_scripts/rf3d_wr90_waveguide_emerge.py hard-codes a fallback
    # 64 x 48 slice on y = center_y at band centre chosen equal to the contract mock grid.
    # Grid equality here is therefore by construction (keeping the two schemas aligned),
    # not independent solver evidence.
    tested: list[str] = []
    for pair in PAIRS:
        c_case = contract_case_root(pair.contract_case)
        c_run = contract_run_dir(pair.contract_case)
        r_dir = reference_unit_dir(pair.reference_unit)
        c_json = c_run / "outputs" / "field_slice.json"
        r_json = r_dir / "outputs" / "field_slice.json"
        if not (c_json.is_file() and r_json.is_file()):
            continue

        tested.append(pair.reference_unit)
        c_fs = wire.validate_results_payload("field_slice", read_json(c_json))
        r_fs = wire.validate_results_payload("field_slice", read_json(r_json))
        assert isinstance(c_fs, wire.FieldSlicePayload) and isinstance(r_fs, wire.FieldSlicePayload)

        assert c_fs.nx == r_fs.nx
        assert c_fs.ny == r_fs.ny
        assert c_fs.freq_hz == r_fs.freq_hz
        assert list(c_fs.origin_m) == pytest.approx(list(r_fs.origin_m), abs=1e-9)
        assert list(c_fs.u_axis_m) == pytest.approx(list(r_fs.u_axis_m), abs=1e-9)
        assert list(c_fs.v_axis_m) == pytest.approx(list(r_fs.v_axis_m), abs=1e-9)

        # Do NOT compare field amplitudes (min_val, max_val, or .f32 samples): the contract mock
        # is not normalized to 1 W incident power, whereas the reference solver output is.
        path_exc = find_exception("structure", pair.reference_unit, "field_slice.data_f32_path")
        if c_fs.data_f32_path == r_fs.data_f32_path:
            assert path_exc is None, f"{pair.reference_unit}: stale structure exception {path_exc.id}"
        else:
            assert path_exc is not None, (
                f"{pair.reference_unit}: unlisted data_f32_path difference "
                f"{c_fs.data_f32_path!r} vs {r_fs.data_f32_path!r}"
            )
            assert c_fs.data_f32_path == f"runs/{c_run.name}/outputs/field_slice.f32"
            assert r_fs.data_f32_path == "outputs/field_slice.f32"
        for tier_name, fs, tier_root in (
            ("contract", c_fs, c_case),
            ("reference", r_fs, r_dir),
        ):
            rel = PurePosixPath(fs.data_f32_path)
            assert "\\" not in fs.data_f32_path and not rel.is_absolute() and ".." not in rel.parts, (
                f"{pair.reference_unit} ({tier_name}): invalid data_f32_path {fs.data_f32_path!r}"
            )
            assert fs.data_f32_path.endswith("outputs/field_slice.f32")
            resolved = (tier_root / fs.data_f32_path).resolve()
            assert resolved.is_relative_to(tier_root.resolve()) and resolved.is_file()
            assert resolved.stat().st_size == 4 * fs.nx * fs.ny
            assert fs.min_val >= 0.0

    assert tested == ["rf3d_wr90_waveguide"]


# --------------------------------------------------------------------------- 6. units and conventions


@pytest.mark.parametrize("pair", PAIRS, ids=PAIR_IDS)
def test_units_and_conventions(pair: ParityPair) -> None:
    """Frequency bounds, passivity, angular grids, gain consistency, and orientation hold in both tiers."""
    deck = load_deck(pair.deck_file)
    run_cfg = deck_run_for(deck, pair.engine)
    f_start = float(run_cfg["f_start_hz"])
    f_stop = float(run_cfg["f_stop_hz"])

    c_outputs = contract_run_dir(pair.contract_case) / "outputs"
    r_outputs = reference_unit_dir(pair.reference_unit) / "outputs"

    c_sparam = wire.validate_results_payload("sparam", read_json(c_outputs / "sparam.json"))
    r_sparam = wire.validate_results_payload("sparam", read_json(r_outputs / "sparam.json"))
    assert isinstance(c_sparam, wire.SparamPayload) and isinstance(r_sparam, wire.SparamPayload)
    if pair.contract_case == "rf3d_patch_2g4":
        _check_patch_s11_phase_convention(c_sparam, r_sparam, pair.reference_unit)

    for tier_name, out_dir in (("contract", c_outputs), ("reference", r_outputs)):
        sparam = wire.validate_results_payload("sparam", read_json(out_dir / "sparam.json"))
        assert isinstance(sparam, wire.SparamPayload)
        freqs = sparam.freqs_hz
        assert all(a < b for a, b in zip(freqs, freqs[1:])), f"{pair.reference_unit} ({tier_name}): freqs not ascending"
        assert min(freqs) <= f_start and f_stop <= max(freqs), (
            f"{pair.reference_unit} ({tier_name}): deck sweep [{f_start}, {f_stop}] outside [{min(freqs)}, {max(freqs)}]"
        )
        for f_idx in range(len(freqs)):
            for i in range(sparam.n_ports):
                for j in range(sparam.n_ports):
                    mag = math.hypot(sparam.s_re[f_idx][i][j], sparam.s_im[f_idx][i][j])
                    assert mag <= 1.0 + 1e-9, f"{pair.reference_unit} ({tier_name}): non-passive |S|={mag}"

        rad_path = out_dir / "radiation.json"
        if not rad_path.is_file():
            continue
        rad = wire.validate_results_payload("radiation", read_json(rad_path))
        assert isinstance(rad, wire.RadiationPayload)
        assert all(a < b for a, b in zip(rad.theta_rad, rad.theta_rad[1:]))
        assert rad.theta_rad[0] == pytest.approx(0.0, abs=1e-9)
        assert rad.theta_rad[-1] == pytest.approx(math.pi, abs=1e-9)
        assert all(a < b for a, b in zip(rad.phi_rad, rad.phi_rad[1:]))
        assert rad.phi_rad[0] == pytest.approx(0.0, abs=1e-9)
        assert rad.phi_rad[-1] == pytest.approx(2.0 * math.pi, abs=1e-9)
        assert len(rad.gain_dbi) == len(rad.theta_rad)
        assert all(len(row) == len(rad.phi_rad) for row in rad.gain_dbi)
        assert rad.peak_gain_dbi == max(max(row) for row in rad.gain_dbi)
        assert 0.0 < rad.efficiency <= 1.0

        phi_means = [sum(row) / len(row) for row in rad.gain_dbi]
        max_mean = max(phi_means)
        peak_thetas = [rad.theta_rad[idx] for idx, val in enumerate(phi_means) if val == max_mean]
        if pair.contract_case == "wire_dipole_halfwave":
            assert all(abs(th - math.pi / 2.0) <= math.radians(1.0) for th in peak_thetas)
        elif pair.contract_case == "rf3d_patch_2g4":
            assert all(abs(th) <= math.radians(10.0) for th in peak_thetas)


def test_patch_s11_phase_check_rejects_swapped_re_im() -> None:
    """Swapping s_re and s_im in memory on a patch S11 payload causes the phase convention check to fail."""
    c_sparam = wire.validate_results_payload(
        "sparam",
        read_json(contract_run_dir("rf3d_patch_2g4") / "outputs" / "sparam.json"),
    )
    assert isinstance(c_sparam, wire.SparamPayload)
    c_swapped = c_sparam.model_copy(update={"s_re": c_sparam.s_im, "s_im": c_sparam.s_re})

    for unit in ("rf3d_patch_2g4/runs/openems", "rf3d_patch_2g4/runs/emerge"):
        r_sparam = wire.validate_results_payload(
            "sparam",
            read_json(reference_unit_dir(unit) / "outputs" / "sparam.json"),
        )
        assert isinstance(r_sparam, wire.SparamPayload)
        _check_patch_s11_phase_convention(c_sparam, r_sparam, unit)

        r_swapped = r_sparam.model_copy(update={"s_re": r_sparam.s_im, "s_im": r_sparam.s_re})
        with pytest.raises(AssertionError, match="S11 locus"):
            _check_patch_s11_phase_convention(c_swapped, r_sparam, f"{unit}:swapped_contract")
        with pytest.raises(AssertionError, match="S11 locus"):
            _check_patch_s11_phase_convention(c_sparam, r_swapped, f"{unit}:swapped_reference")


# --------------------------------------------------------------------------- 7. sampling and mesh


@pytest.mark.parametrize("pair", PAIRS, ids=PAIR_IDS)
def test_sampling_parity(pair: ParityPair) -> None:
    """Array length differences match sampling exceptions exactly; wr90 and patch frequencies agree."""
    c_outputs = contract_run_dir(pair.contract_case) / "outputs"
    r_outputs = reference_unit_dir(pair.reference_unit) / "outputs"
    common = sorted({p.stem for p in c_outputs.glob("*.json")} & {p.stem for p in r_outputs.glob("*.json")})

    # s_re/s_im track freqs_hz; gain_dbi tracks theta_rad x phi_rad.
    dependent_arrays = {
        ("sparam", "s_re"),
        ("sparam", "s_im"),
        ("radiation", "gain_dbi"),
    }

    sampling_diffs: set[str] = set()
    for query in common:
        c_data = read_json(c_outputs / f"{query}.json")
        r_data = read_json(r_outputs / f"{query}.json")
        for key in sorted(c_data):
            if (query, key) in dependent_arrays:
                continue
            c_val = c_data[key]
            r_val = r_data[key]
            if isinstance(c_val, list) or isinstance(r_val, list):
                assert isinstance(c_val, list) and isinstance(r_val, list)
                if len(c_val) != len(r_val):
                    sampling_diffs.add(f"{query}.{key}")

    expected = {exc.subject for exc in exceptions_for("sampling", pair.reference_unit)}
    missing_exceptions = sorted(sampling_diffs - expected)
    stale_exceptions = sorted(expected - sampling_diffs)
    assert not missing_exceptions, (
        f"{pair.reference_unit}: unlisted sampling differences: {missing_exceptions}"
    )
    assert not stale_exceptions, (
        f"{pair.reference_unit}: stale sampling exception(s) no longer differ: {stale_exceptions}"
    )

    # A coordinate array that is not a listed sampling difference must hold the same values.
    for query, key in (("sparam", "freqs_hz"), ("radiation", "theta_rad"), ("radiation", "phi_rad")):
        if query not in common or f"{query}.{key}" in sampling_diffs:
            continue
        c_axis = read_json(c_outputs / f"{query}.json")[key]
        r_axis = read_json(r_outputs / f"{query}.json")[key]
        assert c_axis == pytest.approx(r_axis, rel=1e-6, abs=1e-9), (
            f"{pair.reference_unit}: {query}.{key} has the same length in both tiers but different values"
        )

    if pair.contract_case in ("rf3d_wr90_waveguide", "rf3d_patch_2g4"):
        c_sp = wire.validate_results_payload("sparam", read_json(c_outputs / "sparam.json"))
        r_sp = wire.validate_results_payload("sparam", read_json(r_outputs / "sparam.json"))
        assert isinstance(c_sp, wire.SparamPayload) and isinstance(r_sp, wire.SparamPayload)
        assert len(c_sp.freqs_hz) == len(r_sp.freqs_hz)
        assert list(c_sp.freqs_hz) == pytest.approx(list(r_sp.freqs_hz), rel=1e-6, abs=0.0)


@pytest.mark.parametrize("pair", PAIRS, ids=PAIR_IDS)
def test_mesh_parity(pair: ParityPair) -> None:
    """Both mesh.glb files satisfy glTF invariants, shared node bboxes match, and diffs match PX-30..PX-33."""
    c_glb_path = contract_case_root(pair.contract_case) / "expected" / "mesh.glb"
    r_glb_path = reference_unit_dir(pair.reference_unit) / "mesh.glb"
    c_nodes = _validate_and_index_glb(c_glb_path, f"contract:{pair.contract_case}")
    r_nodes = _validate_and_index_glb(r_glb_path, f"reference:{pair.reference_unit}")

    diffs: list[str] = []
    for name in sorted(set(c_nodes) - set(r_nodes)):
        diffs.append(f"node {name} only in contract")
    for name in sorted(set(r_nodes) - set(c_nodes)):
        diffs.append(f"node {name} only in reference")

    for name in sorted(set(c_nodes) & set(r_nodes)):
        cn = c_nodes[name]
        rn = r_nodes[name]
        assert cn["min"] == pytest.approx(rn["min"], abs=2e-6), (
            f"{pair.reference_unit} node {name}: bbox min mismatch {cn['min']} vs {rn['min']}"
        )
        assert cn["max"] == pytest.approx(rn["max"], abs=2e-6), (
            f"{pair.reference_unit} node {name}: bbox max mismatch {cn['max']} vs {rn['max']}"
        )
        if cn["mode"] != rn["mode"]:
            diffs.append(f"node {name}: primitive mode {cn['mode']} in contract, {rn['mode']} in reference")
        for attr in sorted(cn["attrs"] - rn["attrs"]):
            diffs.append(f"node {name}: attribute {attr} only in contract")
        for attr in sorted(rn["attrs"] - cn["attrs"]):
            diffs.append(f"node {name}: attribute {attr} only in reference")

    diffs.sort()
    exc = find_exception("mesh", pair.reference_unit, "mesh.glb")
    if not diffs:
        assert exc is None, f"{pair.reference_unit}: stale mesh exception {exc.id} (meshes no longer differ)"
    else:
        assert exc is not None, f"{pair.reference_unit}: unlisted mesh differences: {diffs}"
        expected = list(MESH_DIFF_DESCRIPTORS[pair.reference_unit])
        assert diffs == expected, f"{pair.reference_unit}: mesh diff descriptors {diffs} != expected {expected}"


# --------------------------------------------------------------------------- 8. numeric parity


@pytest.mark.parametrize("unit,quantity_id,criterion_id", NUMERIC_CHECKS, ids=NUMERIC_CHECK_IDS)
def test_numeric_parity(unit: str, quantity_id: str, criterion_id: str) -> None:
    """Contract-derived vs reference quantities are within half the deck tolerance unless excepted."""
    row = _compute_numeric_comparison(unit, quantity_id, criterion_id)
    exc = row.exception
    if exc is None:
        assert row.delta <= row.half_tolerance, (
            f"{unit}:{quantity_id} delta={row.delta} exceeds half_tolerance={row.half_tolerance} "
            f"(contract={row.contract_val}, reference={row.reference_val})"
        )
    else:
        assert row.delta > row.half_tolerance, (
            f"{unit}:{quantity_id}: stale numeric exception {exc.id}; delta={row.delta} <= "
            f"half_tolerance={row.half_tolerance}"
        )
        assert exc.reference_mesh_level is not None, f"{exc.id}: missing reference_mesh_level"
        assert row.mesh_level == exc.reference_mesh_level, (
            f"{unit}:{quantity_id}: exception {exc.id} was justified for reference mesh level "
            f"{exc.reference_mesh_level}, but the reference unit now reports {row.mesh_level}; "
            "justify it again for the new level or remove it"
        )
        assert exc.reference_value is not None, f"{exc.id}: missing pinned reference_value"
        rel_tol = exc.reference_value_rel_tol if exc.reference_value_rel_tol is not None else 1e-6
        assert row.reference_val == pytest.approx(exc.reference_value, rel=rel_tol, abs=0.0), (
            f"{unit}:{quantity_id}: exception {exc.id} was justified for {exc.reference_value!r}; "
            f"re-justify (fixture now reports {row.reference_val!r})"
        )


@pytest.mark.parametrize("unit,quantity_id,criterion_id", NUMERIC_CHECKS, ids=NUMERIC_CHECK_IDS)
def test_reference_reproduction_and_unreferenced_deck_rules(
    unit: str, quantity_id: str, criterion_id: str
) -> None:
    """Reference quantities reproduce from payloads, and unreferenced criteria hold in both tiers."""
    pair = PAIR_BY_UNIT[unit]
    deck = load_deck(pair.deck_file)
    crit = next(c for c in deck["pass_criteria"] if c["id"] == criterion_id)

    c_outputs = contract_run_dir(pair.contract_case) / "outputs"
    r_dir = reference_unit_dir(pair.reference_unit)
    r_outputs = r_dir / "outputs"
    run_record = read_json(r_dir / "run.json")

    ref_stored = float(run_record["measured_quantities"][quantity_id])
    ref_recomputed = _compute_unit_quantities(pair, r_outputs, deck)[quantity_id]
    assert ref_recomputed == pytest.approx(ref_stored, rel=1e-9, abs=1e-9), (
        f"{unit}:{quantity_id}: recomputed {ref_recomputed} != run.json {ref_stored}"
    )

    if crit["reference_id"] is None:
        match = _SIMPLE_RULE_RE.fullmatch(crit["rule"])
        assert match is not None, f"{unit} {criterion_id}: could not parse rule {crit['rule']!r}"
        rule_qty, op_str, bound_str = match.groups()
        assert rule_qty == quantity_id, f"{criterion_id}: rule quantity {rule_qty!r} != {quantity_id!r}"
        op_fn = COMPARATORS[op_str]
        bound = float(bound_str)

        contract_val = _compute_unit_quantities(pair, c_outputs, deck)[quantity_id]
        assert op_fn(contract_val, bound), (
            f"{unit}:{quantity_id} contract value {contract_val} fails rule {crit['rule']!r}"
        )
        assert op_fn(ref_stored, bound), (
            f"{unit}:{quantity_id} reference value {ref_stored} fails rule {crit['rule']!r}"
        )


# --------------------------------------------------------------------------- 9. table hygiene & README


def test_exceptions_table_hygiene() -> None:
    """Parity coverage, exception IDs/fields, NUMERIC_CHECKS, and deck criteria align with fixtures."""
    manifest = read_json(REFERENCE / "manifest.json")
    present_units = {entry["unit"] for entry in manifest["units"] if entry.get("present") is True}
    assert set(PAIR_IDS) == present_units, (
        f"PAIR_IDS {sorted(PAIR_IDS)} != manifest present units {sorted(present_units)}"
    )

    ids = [exc.id for exc in EXCEPTIONS]
    assert len(ids) == len(set(ids)), "duplicate ParityException ids"
    assert all(isinstance(exc.id, str) and exc.id.strip() for exc in EXCEPTIONS)
    assert all(isinstance(exc.reason, str) and exc.reason.strip() for exc in EXCEPTIONS)

    valid_units = set(PAIR_IDS)
    assert all(exc.unit in valid_units for exc in EXCEPTIONS)

    keys = [(exc.kind, exc.unit, exc.subject) for exc in EXCEPTIONS]
    assert len(keys) == len(set(keys)), "duplicate (kind, unit, subject) entries in EXCEPTIONS"

    numeric_pairs = {(unit, qty) for unit, qty, _ in NUMERIC_CHECKS}
    assert len(numeric_pairs) == len(NUMERIC_CHECKS), "duplicate (unit, quantity_id) in NUMERIC_CHECKS"

    seen_criteria_ids: set[str] = set()
    for unit, qty, crit_id in NUMERIC_CHECKS:
        assert unit in valid_units
        deck = load_deck(PAIR_BY_UNIT[unit].deck_file)
        assert qty in {q["id"] for q in deck["measured_quantities"]}, f"{unit}: unknown quantity {qty!r}"
        crit_by_id = {c["id"]: c for c in deck["pass_criteria"]}
        assert crit_id in crit_by_id, f"{unit}: unknown criterion {crit_id!r}"
        seen_criteria_ids.add(crit_id)
        if crit_id not in NUMERIC_CRITERION_MAPPING_EXCEPTIONS:
            assert crit_by_id[crit_id]["quantity_id"] == qty, (
                f"{unit}:{qty} maps to {crit_id} whose deck quantity_id is "
                f"{crit_by_id[crit_id]['quantity_id']!r}; add to NUMERIC_CRITERION_MAPPING_EXCEPTIONS if intentional"
            )

    assert set(NUMERIC_CRITERION_MAPPING_EXCEPTIONS) <= seen_criteria_ids, (
        "stale entry in NUMERIC_CRITERION_MAPPING_EXCEPTIONS"
    )
    assert all(reason.strip() for reason in NUMERIC_CRITERION_MAPPING_EXCEPTIONS.values())

    all_deck_criteria: set[tuple[str, str]] = set()
    for deck_file in sorted({pair.deck_file for pair in PAIRS}):
        deck = load_deck(deck_file)
        for crit in deck["pass_criteria"]:
            all_deck_criteria.add((deck_file, str(crit["id"])))
    compared_criteria = {(PAIR_BY_UNIT[unit].deck_file, crit_id) for unit, _, crit_id in NUMERIC_CHECKS}
    not_compared_keys = set(NOT_COMPARED_CRITERIA)
    assert not (compared_criteria & not_compared_keys), (
        f"criteria in both NUMERIC_CHECKS and NOT_COMPARED_CRITERIA: {sorted(compared_criteria & not_compared_keys)}"
    )
    assert all_deck_criteria == (compared_criteria | not_compared_keys), (
        f"deck pass_criteria coverage mismatch: missing={sorted(all_deck_criteria - (compared_criteria | not_compared_keys))}, "
        f"stale={sorted((compared_criteria | not_compared_keys) - all_deck_criteria)}"
    )
    assert all(reason.strip() for reason in NOT_COMPARED_CRITERIA.values())

    for exc in EXCEPTIONS:
        if exc.kind == "structure":
            assert (
                exc.subject.startswith("payload:")
                or exc.subject == "field_slice.data_f32_path"
                or exc.subject in PROGRESS_DIFF_SUBJECTS
            ), f"{exc.id}: invalid structure subject {exc.subject!r}"
        elif exc.kind == "numeric":
            assert (exc.unit, exc.subject) in numeric_pairs, (
                f"{exc.id}: numeric exception {(exc.unit, exc.subject)} is not in NUMERIC_CHECKS"
            )
            assert exc.reference_mesh_level in {"base", "finer_1", "finer_2"}, exc.id
            assert exc.reference_value is not None and math.isfinite(exc.reference_value), exc.id
            assert exc.reference_value_rel_tol is not None and exc.reference_value_rel_tol > 0.0, exc.id
        else:
            assert exc.reference_mesh_level is None, exc.id
            assert exc.reference_value is None, exc.id
            assert exc.reference_value_rel_tol is None, exc.id

        if exc.reference_mesh_level is not None:
            assert exc.reference_mesh_level in exc.reason, (
                f"{exc.id}: the reason does not name mesh level {exc.reference_mesh_level}"
            )
        if exc.kind == "sampling":
            assert "." in exc.subject, f"{exc.id}: sampling subject {exc.subject!r} must be '<payload>.<field>'"
        elif exc.kind == "mesh":
            assert exc.subject == "mesh.glb", f"{exc.id}: mesh subject must be 'mesh.glb'"
            assert exc.unit in MESH_DIFF_DESCRIPTORS

    mesh_units = {exc.unit for exc in EXCEPTIONS if exc.kind == "mesh"}
    assert mesh_units == valid_units == set(MESH_DIFF_DESCRIPTORS)
    for unit, descs in MESH_DIFF_DESCRIPTORS.items():
        assert descs and list(descs) == sorted(descs), f"{unit}: MESH_DIFF_DESCRIPTORS must be non-empty and sorted"


def test_reference_readme_documents_parity_exceptions() -> None:
    """tools/reference/README.md parity section mirrors EXCEPTIONS field by field in both directions."""
    section = _readme_parity_section()
    readme_rows: list[tuple[str, str, str, str, str]] = []
    for line in section.splitlines():
        if not line.startswith("| PX-"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        assert len(cells) == 5, f"unexpected README exception table row format: {line!r}"
        eid, kind, unit, subject, reason = cells
        readme_rows.append((eid, kind, unit.strip("`"), subject.strip("`"), reason))

    expected_rows = [(exc.id, exc.kind, exc.unit, exc.subject, exc.reason) for exc in EXCEPTIONS]
    assert len(readme_rows) == len({row[0] for row in readme_rows}), "duplicate exception IDs in README table"
    readme_by_id = {row[0]: row for row in readme_rows}
    expected_by_id = {row[0]: row for row in expected_rows}

    missing = sorted(set(expected_by_id) - set(readme_by_id))
    extra = sorted(set(readme_by_id) - set(expected_by_id))
    assert not missing, f"README parity table missing exception(s): {missing}"
    assert not extra, f"README parity table has unknown exception(s): {extra}"
    for eid in expected_by_id:
        assert readme_by_id[eid] == expected_by_id[eid], (
            f"README parity table row {eid} disagrees with EXCEPTIONS: "
            f"README={readme_by_id[eid]!r} vs test={expected_by_id[eid]!r}"
        )


def test_readme_numeric_table_matches_fixtures() -> None:
    """The numeric comparison table in tools/reference/README.md matches _compute_numeric_comparison."""
    section = _readme_parity_section()
    table_rows: list[list[str]] = []
    in_numeric_table = False
    for line in section.splitlines():
        if line.startswith("| Reference unit (mesh level) |"):
            in_numeric_table = True
            continue
        if in_numeric_table:
            if line.startswith("| ---"):
                continue
            if not line.startswith("|"):
                break
            table_rows.append([cell.strip() for cell in line.strip("|").split("|")])

    computed_rows = [_compute_numeric_comparison(unit, qty, crit_id) for unit, qty, crit_id in NUMERIC_CHECKS]
    assert len(table_rows) == len(computed_rows), (
        f"README numeric table has {len(table_rows)} rows, expected {len(computed_rows)}"
    )

    for cells, comp in zip(table_rows, computed_rows):
        assert len(cells) == 7, f"unexpected numeric table row: {cells!r}"
        unit_ml_str, qty_str, c_str, r_str, d_str, lim_str, res_str = cells
        match = re.fullmatch(r"`([^`]+)`\s*\(([^)]+)\)", unit_ml_str)
        assert match is not None, f"cannot parse unit/mesh-level cell {unit_ml_str!r}"
        readme_unit, readme_ml = match.groups()
        readme_qty = qty_str.strip("`")

        assert readme_unit == comp.unit
        assert readme_ml == comp.mesh_level
        assert readme_qty == comp.quantity_id

        d_num_str, d_unit = d_str.split()
        lim_num_str, lim_unit = lim_str.split()
        assert d_unit == comp.tolerance_unit
        assert lim_unit == comp.tolerance_unit

        assert comp.contract_val == pytest.approx(float(c_str), abs=_half_ulp(c_str) + 1e-12, rel=0.0), (
            f"{comp.unit}:{comp.quantity_id} README contract {c_str!r} != {comp.contract_val!r}"
        )
        assert comp.reference_val == pytest.approx(float(r_str), abs=_half_ulp(r_str) + 1e-12, rel=0.0), (
            f"{comp.unit}:{comp.quantity_id} README reference {r_str!r} != {comp.reference_val!r}"
        )
        assert comp.delta == pytest.approx(float(d_num_str), abs=_half_ulp(d_num_str) + 1e-12, rel=0.0), (
            f"{comp.unit}:{comp.quantity_id} README delta {d_str!r} != {comp.delta!r}"
        )
        assert comp.half_tolerance == pytest.approx(float(lim_num_str), abs=_half_ulp(lim_num_str) + 1e-12, rel=0.0), (
            f"{comp.unit}:{comp.quantity_id} README limit {lim_str!r} != {comp.half_tolerance!r}"
        )

        expected_res = "within limit" if comp.exception is None else f"exception {comp.exception.id}"
        assert res_str == expected_res, (
            f"{comp.unit}:{comp.quantity_id} README result {res_str!r} != {expected_res!r}"
        )


def test_numeric_exception_reasons_match_fixtures() -> None:
    """Every figure quoted in PX-10..PX-15 reason text agrees with the live fixtures and decks."""
    by_id = {exc.id: exc for exc in EXCEPTIONS if exc.kind == "numeric"}
    assert set(by_id) == {"PX-10", "PX-11", "PX-12", "PX-13", "PX-14", "PX-15"}

    def assert_reason_number(exc_id: str, pattern: str, actual: float) -> None:
        m = re.search(pattern, by_id[exc_id].reason)
        assert m is not None, f"{exc_id}: missing pattern {pattern!r} in reason"
        num_str = m.group(1)
        assert actual == pytest.approx(float(num_str), abs=_half_ulp(num_str) + 1e-12, rel=0.0), (
            f"{exc_id}: quoted figure {num_str!r} disagrees with fixture value {actual!r}"
        )

    dipole_deck = load_deck("01_dipole.json")
    c_dipole_rad = wire.validate_results_payload(
        "radiation", read_json(contract_run_dir("wire_dipole_halfwave") / "outputs" / "radiation.json")
    )
    r_dipole_rad = wire.validate_results_payload(
        "radiation", read_json(reference_unit_dir("wire_dipole_halfwave") / "outputs" / "radiation.json")
    )
    assert isinstance(c_dipole_rad, wire.RadiationPayload) and isinstance(r_dipole_rad, wire.RadiationPayload)

    comp_10 = _compute_numeric_comparison("wire_dipole_halfwave", "zin_re_ohm", "pass_zin_re")
    assert_reason_number("PX-10", r"resistance of ([0-9.]+) ohm", comp_10.contract_val)
    assert_reason_number("PX-10", r"radius ([0-9.eE+-]+) m", float(dipole_deck["parameters"]["wire_radius_m"]))
    assert_reason_number("PX-10", r"yields ([0-9.]+) ohm", comp_10.reference_val)
    assert_reason_number("PX-10", r"\+([0-9.]+)% difference", comp_10.delta * 100.0)
    assert_reason_number("PX-10", r"above the ([0-9.]+)% half-tolerance", comp_10.half_tolerance * 100.0)

    comp_11 = _compute_numeric_comparison("wire_dipole_halfwave", "zin_im_ohm", "pass_zin_im")
    assert_reason_number("PX-11", r"reactance of ([0-9.]+) ohm", comp_11.contract_val)
    assert_reason_number("PX-11", r"radius ([0-9.eE+-]+) m", float(dipole_deck["parameters"]["wire_radius_m"]))
    assert_reason_number("PX-11", r"yields ([0-9.]+) ohm", comp_11.reference_val)
    assert_reason_number("PX-11", r"\+([0-9.]+)% difference", comp_11.delta * 100.0)
    assert_reason_number("PX-11", r"above the ([0-9.]+)% half-tolerance", comp_11.half_tolerance * 100.0)

    comp_12 = _compute_numeric_comparison("wire_dipole_halfwave", "pattern_null_depth_db", "pass_pattern_null_depth")
    c_min_gain = min(min(row) for row in c_dipole_rad.gain_dbi)
    r_min_gain = min(min(row) for row in r_dipole_rad.gain_dbi)
    null_crit = next(c for c in dipole_deck["pass_criteria"] if c["id"] == "pass_pattern_null_depth")
    assert_reason_number("PX-12", r"at (-?[0-9.]+) dBi", c_min_gain)
    assert_reason_number("PX-12", r"\(null depth ([0-9.]+) dB\),", comp_12.contract_val)
    assert_reason_number("PX-12", r"stores (-?[0-9.]+) dBi, an upper bound", r_min_gain)
    assert_reason_number("PX-12", r"\(null depth ([0-9.]+) dB, a lower bound\);", comp_12.reference_val)
    r_dipole_run = read_json(reference_unit_dir("wire_dipole_halfwave") / "run.json")
    # The words "a lower bound" in the reason hold only while the reference run flags the quantity so.
    assert r_dipole_run["mesh_levels"][r_dipole_run["mesh_level"]]["measured_quantity_bounds"] == {
        "pattern_null_depth_db": "lower_bound"}
    assert r_min_gain > -900.0, "the nec2c print marker -999.99 must not be stored as a gain"
    assert_reason_number("PX-12", r">= ([0-9.]+) dB", float(null_crit["tolerance"]))

    patch_deck = load_deck("03_patch.json")
    balanis_dir = next(r["value"] for r in patch_deck["references"] if r["id"] == "ref_balanis_directivity_info")
    ref_f0 = next(r["value"] for r in patch_deck["references"] if r["id"] == "ref_f0")
    r_oe_rad = wire.validate_results_payload(
        "radiation", read_json(reference_unit_dir("rf3d_patch_2g4/runs/openems") / "outputs" / "radiation.json")
    )
    assert isinstance(r_oe_rad, wire.RadiationPayload)
    oe_directivity_dbi = r_oe_rad.peak_gain_dbi - 10.0 * math.log10(r_oe_rad.efficiency)

    comp_13 = _compute_numeric_comparison("rf3d_patch_2g4/runs/openems", "peak_gain_openems_dbi", "pass_gain_parity")
    assert_reason_number("PX-13", r"sits at ([0-9.]+) dBi", comp_13.contract_val)
    assert_reason_number("PX-13", r"directivity of ([0-9.]+) dBi", float(balanis_dir))
    assert_reason_number("PX-13", r"reports ([0-9.]+) dBi IEEE", comp_13.reference_val)
    assert_reason_number("PX-13", r"\(directivity ([0-9.]+) dBi", oe_directivity_dbi)
    assert_reason_number("PX-13", r"efficiency ([0-9.]+) on", r_oe_rad.efficiency)
    assert_reason_number("PX-13", r"finite ([0-9.]+) mm", float(patch_deck["parameters"]["substrate_width_x_m"]) * 1e3)
    assert_reason_number("PX-13", r"giving a ([0-9.]+) dB delta", comp_13.delta)
    assert_reason_number("PX-13", r"above the ([0-9.]+) dB half-tolerance", comp_13.half_tolerance)

    comp_14 = _compute_numeric_comparison("rf3d_patch_2g4/runs/emerge", "f0_emerge_hz", "pass_f0_emerge_vs_ref")
    r_em_run = read_json(reference_unit_dir("rf3d_patch_2g4/runs/emerge") / "run.json")
    f0_crit = next(c for c in patch_deck["pass_criteria"] if c["id"] == "pass_f0_emerge_vs_ref")
    rel_err_vs_ref_pct = abs(comp_14.reference_val - float(ref_f0)) / float(ref_f0) * 100.0
    # The reason's account of the stopped level is the run record's own.
    em_not_completed = r_em_run["mesh_levels_not_completed"]
    assert set(em_not_completed) == {"finer_2"} and r_em_run["mesh_level"] == "finer_1"
    assert "finer_2 was not solved because its estimated solver memory" in by_id["PX-14"].reason
    assert "the level was not run, so its memory need is an estimate" in by_id["PX-14"].reason
    em_finer_2 = em_not_completed["finer_2"]
    em_estimate = em_finer_2["memory_estimate"]
    assert em_finer_2["reason"].startswith("not solved: the solver memory estimated for this level")
    assert "its memory was not measured" in em_finer_2["reason"]
    assert "exit_code" not in em_finer_2 and "wall_time_s" not in em_finer_2  # no solve launch was made
    assert em_estimate["basis_level"] == "finer_1" and em_estimate["above_installed_ram"] is True
    assert em_estimate["basis_memory_mb"] == max(
        r_em_run["mesh_levels"]["finer_1"]["memory_measured_by_solver_script"][key]
        for key in ("peak_rss_mb", "peak_private_mb"))
    assert_reason_number("PX-14", r"solver memory \(([0-9.]+) MB,", em_estimate["estimated_memory_mb"])
    assert_reason_number("PX-14", r"scaled from the ([0-9.]+) MB measured", em_estimate["basis_memory_mb"])
    assert_reason_number("PX-14", r"installed RAM \(([0-9.]+) MB\)", em_estimate["installed_ram_mb"])
    em_crit = next(c for c in r_em_run["pass_criteria"] if c["id"] == "pass_f0_emerge_vs_ref")
    assert em_crit["status"] == "evaluated_below_reported_level" and em_crit["passed"] is None
    assert em_crit["rule_holds_at_evaluated_levels"] is False  # "outside the band"
    assert_reason_number("PX-14", r"f0 of ([0-9.]+) GHz", comp_14.reference_val / 1e9)
    assert_reason_number("PX-14", r"is ([0-9.]+)% below", rel_err_vs_ref_pct)
    assert_reason_number("PX-14", r"\+/-([0-9.]+)% criterion", float(f0_crit["tolerance"]) * 100.0)
    assert_reason_number("PX-14", r"sits at ([0-9.]+) GHz", comp_14.contract_val / 1e9)
    assert_reason_number("PX-14", r"delta ~([0-9.]+)%,", comp_14.delta * 100.0)
    assert_reason_number("PX-14", r"above the ([0-9.]+)% half-tolerance", comp_14.half_tolerance * 100.0)

    comp_15 = _compute_numeric_comparison("rf3d_patch_2g4/runs/emerge", "peak_gain_emerge_dbi", "pass_gain_parity")
    assert_reason_number("PX-15", r"sits at ([0-9.]+) dBi", comp_15.contract_val)
    assert_reason_number("PX-15", r"reports ([0-9.]+) dBi IEEE", comp_15.reference_val)
    assert_reason_number("PX-15", r"giving a ([0-9.]+) dB delta", comp_15.delta)
    assert_reason_number("PX-15", r"above the ([0-9.]+) dB half-tolerance", comp_15.half_tolerance)


# --------------------------------------------------------------------------- 10. no subprocess or solver


def test_no_subprocess_or_solver_imports() -> None:
    """This test module never imports subprocess or any solver package."""
    banned_solvers = {"emerge", "openems", "csxcad", "gmsh", "nec2c", "palace", "sparta"}
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".", 1)[0].lower()
                assert top != "subprocess", "test_parity.py must not import subprocess"
                assert top not in banned_solvers, f"test_parity.py must not import solver {alias.name!r}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            top = node.module.split(".", 1)[0].lower()
            assert top != "subprocess", "test_parity.py must not import from subprocess"
            assert top not in banned_solvers, f"test_parity.py must not import from solver {node.module!r}"
