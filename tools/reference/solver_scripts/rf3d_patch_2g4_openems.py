"""openEMS solver script for benchmark deck ``03_patch.json`` (``rf3d_patch_2g4``).

This script runs INSIDE the pinned ``runtimes/openems/venv`` Python runtime
(openEMS 0.37.0, CSXCAD 0.7.0). It never imports ``emengine``. Geometry,
materials, port, boundary, NF2FF probe, frequency sweep and mesh settings come
from the deck JSON file; every value the deck does not give is a named
``*_FALLBACK`` constant below and is listed in the raw result (``fallbacks``).

Command line::

    python rf3d_patch_2g4_openems.py --deck <deck.json> --mesh-level <base|finer_1|finer_2>
                                     --workdir <dir> --out <raw_result.json> [--setup-only]

Physics of the set-up
---------------------
- Units: CSXCAD drawing unit 1 m; all coordinates are the deck's SI values.
- Substrate: deck box, ``eps_r``, ``mu_r``; the loss tangent becomes a constant
  conductivity ``kappa = sigma + 2*pi*f_c*eps0*eps_r*tan_d`` at the sweep centre
  frequency ``f_c`` (FDTD has no constant-tan_d material).
- Ground plane and patch: zero-thickness PEC sheets. ``patch_conductor`` is
  evaluated from the deck's boolean tree of axis-aligned rectangles into
  non-overlapping rectangles.
- Port: deck ``lumped_port`` -> openEMS ``AddLumpedPort`` (resistor ``R = z0``
  in parallel with a soft E-field excitation along the port direction, voltage
  probe along the port, current probe around it). The deck port is a vertical
  sheet at the substrate edge; its zero-extent coordinate is moved to the
  nearest mesh plane (see ``run_simulation``).
- Boundary: deck PML with ``pml_layers`` -> ``PML_<n>`` on all six sides. The
  PML cells are appended outside ``air_box`` (see ``run_simulation``).
- Excitation: Gaussian pulse centred on the sweep; run until the field energy
  has decayed by the deck's ``end_criteria_db``.
- NF2FF: time-domain recording on the deck's ``nf2ff_box``; far field at the
  resonant frequency found from S11.

Quantities written
------------------
- ``S11 = uf_ref / uf_inc`` from ``LumpedPort.CalcPort`` with reference impedance
  ``z0``; ``Zin = uf_tot / if_tot``; accepted power ``0.5*Re(U I*)``.
- ``f0``: discrete minimum of ``20*log10|S11|`` over the deck sweep plus 3-point
  parabolic interpolation in dB (the deck's method).
- Far field at ``f0``: ``Dmax`` and ``Prad`` from openEMS nf2ff; directivity
  ``D = Dmax * (|E| / max|E|)^2``; IEEE gain ``G = D * Prad / P_acc``; realized
  gain ``D * Prad / P_inc``; radiation efficiency ``Prad / P_acc``.
"""

from __future__ import annotations

import argparse
import ctypes
import importlib.metadata
import json
import math
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

# Repository root from tools/reference/solver_scripts/<this file>; the openEMS
# DLL directory must be registered before CSXCAD / openEMS are imported.
REPO_ROOT = Path(__file__).resolve().parents[3]
OPENEMS_DLL_DIR = REPO_ROOT / "runtimes" / "openems" / "openEMS"
_DLL_DIR_COOKIE = (
    os.add_dll_directory(str(OPENEMS_DLL_DIR))
    if hasattr(os, "add_dll_directory") and OPENEMS_DLL_DIR.is_dir()
    else None
)

import CSXCAD  # noqa: E402
import openEMS as openEMS_pkg  # noqa: E402
from CSXCAD import ContinuousStructure  # noqa: E402
from openEMS import openEMS  # noqa: E402


# ---------------------------------------------------------------------------
# Fallback constants (not specified in benchmarks/decks/03_patch.json)
# ---------------------------------------------------------------------------

# FALLBACK: mesh grading ratio (largest ratio of neighbouring cell sizes) is not
# in the deck; 1.4 is the value of the openEMS Simple_Patch_Antenna tutorial.
MESH_SMOOTH_RATIO_FALLBACK: float = 1.4

# FALLBACK: the Gaussian pulse's 20 dB half-bandwidth fc is not in the deck; it
# is (f_stop - f_start) / 2, so the sweep is exactly f0 +/- fc (the tutorial's
# convention).
GAUSS_FC_FALLBACK_FACTOR: float = 0.5

# FALLBACK: the timestep cap NrTS is not in the deck; large enough that the
# deck's end criterion stops the run. The raw result says which one stopped it.
NR_TS_FALLBACK: int = 1_000_000

# FALLBACK: CSXCAD priority of the port primitives is not in the deck; 5 is
# above the substrate (1) and the metal sheets (2), as in the tutorial.
PORT_PRIORITY_FALLBACK: int = 5

# FALLBACK: cells across the substrate thickness h are not in the deck:
# max(4, ceil(h / (SUBSTRATE_Z_DIVISOR_FALLBACK * min_cell_size_m))).
SUBSTRATE_Z_DIVISOR_FALLBACK: float = 2.5

# FALLBACK: the deck says "thirds_rule: true" but gives no edge cell size. The
# cell that contains a metal edge is 3 * min_cell_size_m wide (limited by half
# the largest cell and by 0.6 of the smallest geometric feature), with the edge
# at one third: the piece inside the metal is then min_cell_size_m.
EDGE_RES_MIN_CELLS_FALLBACK: float = 3.0
EDGE_RES_MAX_CELL_FRACTION_FALLBACK: float = 0.5
EDGE_RES_FEATURE_FRACTION_FALLBACK: float = 0.6

# FALLBACK: the far-field angular grid is not in the deck: theta 0..180 deg in
# 2 deg steps (91 points), phi 0..360 deg in 5 deg steps (73 points).
THETA_START_DEG_FALLBACK: float = 0.0
THETA_STOP_DEG_FALLBACK: float = 180.0
THETA_STEP_DEG_FALLBACK: float = 2.0
PHI_START_DEG_FALLBACK: float = 0.0
PHI_STOP_DEG_FALLBACK: float = 360.0
PHI_STEP_DEG_FALLBACK: float = 5.0

# FALLBACK: the NF2FF phase centre is not in the deck; the origin is inside the
# NF2FF box. Gain magnitudes do not depend on it.
NF2FF_CENTER_FALLBACK_M: list[float] = [0.0, 0.0, 0.0]

# Floor when converting a linear gain to dB (pattern nulls).
GAIN_FLOOR_LINEAR: float = 1.0e-20


# ---------------------------------------------------------------------------
# Deck helpers and the 2D boolean evaluator for axis-aligned sheets
# ---------------------------------------------------------------------------


def _by_name(items: list[dict[str, Any]], section: str) -> dict[str, dict[str, Any]]:
    mapping: dict[str, dict[str, Any]] = {}
    for entry in items:
        name = entry.get("name")
        if not isinstance(name, str) or name in mapping:
            raise ValueError(f"deck section {section!r} has missing or duplicate name {name!r}")
        mapping[name] = entry
    return mapping


def _box_bounds_m(node: dict[str, Any]) -> tuple[list[float], list[float]]:
    if node.get("kind") != "primitive" or node.get("primitive_type") != "box":
        raise ValueError(f"expected primitive box node, got {node.get('name')!r}")
    p = node["params"]
    cx, cy, cz = float(p["center_x_m"]), float(p["center_y_m"]), float(p["center_z_m"])
    sx, sy, sz = float(p["size_x_m"]), float(p["size_y_m"]), float(p["size_z_m"])
    return (
        [cx - 0.5 * sx, cy - 0.5 * sy, cz - 0.5 * sz],
        [cx + 0.5 * sx, cy + 0.5 * sy, cz + 0.5 * sz],
    )


def _dedup_sorted(values: list[float], tol: float = 1e-12) -> list[float]:
    out: list[float] = []
    for val in sorted(values):
        if not out or abs(val - out[-1]) > tol:
            out.append(val)
    return out


def _collect_sheet_primitives(
    geom: dict[str, dict[str, Any]],
    node_name: str,
    out: list[tuple[float, float, float, float, float]],
) -> None:
    node = geom[node_name]
    kind = node.get("kind")
    if kind == "primitive":
        lo, hi = _box_bounds_m(node)
        if abs(hi[2] - lo[2]) > 1e-12:
            raise ValueError(f"sheet node {node_name!r} has non-zero z thickness ({lo[2]}..{hi[2]})")
        out.append((lo[0], lo[1], hi[0], hi[1], lo[2]))
        return
    if kind == "boolean":
        _collect_sheet_primitives(geom, node["target"], out)
        for tool in node["tools"]:
            _collect_sheet_primitives(geom, tool, out)
        return
    raise ValueError(f"unsupported geometry node kind {kind!r} on {node_name!r}")


def _eval_sheet_mask(
    geom: dict[str, dict[str, Any]],
    node_name: str,
    xs: list[float],
    ys: list[float],
) -> np.ndarray:
    """Boolean mask over the cells of the (xs, ys) coordinate grid: True where the node is metal."""
    node = geom[node_name]
    kind = node.get("kind")
    nx_c, ny_c = len(xs) - 1, len(ys) - 1
    if kind == "primitive":
        lo, hi = _box_bounds_m(node)
        mask = np.zeros((nx_c, ny_c), dtype=bool)
        for ix in range(nx_c):
            mx = 0.5 * (xs[ix] + xs[ix + 1])
            if not (lo[0] < mx < hi[0]):
                continue
            for iy in range(ny_c):
                my = 0.5 * (ys[iy] + ys[iy + 1])
                if lo[1] < my < hi[1]:
                    mask[ix, iy] = True
        return mask
    if kind == "boolean":
        op = node.get("operation")
        target_mask = _eval_sheet_mask(geom, node["target"], xs, ys)
        tools_mask = np.zeros((nx_c, ny_c), dtype=bool)
        for tool in node["tools"]:
            tools_mask |= _eval_sheet_mask(geom, tool, xs, ys)
        if op == "cut":
            return target_mask & (~tools_mask)
        if op == "union":
            return target_mask | tools_mask
        if op == "intersect":
            return target_mask & tools_mask
        raise ValueError(f"unsupported boolean operation {op!r} on {node_name!r}")
    raise ValueError(f"unsupported geometry node kind {kind!r} on {node_name!r}")


def evaluate_sheet_node(geom: dict[str, dict[str, Any]], node_name: str) -> dict[str, Any]:
    """Evaluate a sheet primitive or boolean tree into rectangles and metal edges.

    Returns ``z_m`` (sheet elevation), ``rects`` (non-overlapping ``(x0, y0, x1,
    y1)``), ``x_edges`` / ``y_edges`` (``(position, inside_sign)`` of every
    metal-to-air edge line; ``inside_sign`` is +1 when the metal is on the
    positive side) and ``min_gap_m`` (smallest spacing of distinct coordinates).
    """
    prims: list[tuple[float, float, float, float, float]] = []
    _collect_sheet_primitives(geom, node_name, prims)
    z0 = prims[0][4]
    if any(abs(p[4] - z0) > 1e-12 for p in prims):
        raise ValueError(f"sheet boolean tree {node_name!r} spans multiple z elevations")

    xs = _dedup_sorted([c for p in prims for c in (p[0], p[2])])
    ys = _dedup_sorted([c for p in prims for c in (p[1], p[3])])
    mask = _eval_sheet_mask(geom, node_name, xs, ys)
    nx_c, ny_c = mask.shape

    # Merge metal cells into rectangles: maximal x-runs per row, then merge
    # identical runs of consecutive rows.
    active_runs: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for iy in range(ny_c):
        ix = 0
        while ix < nx_c:
            if not mask[ix, iy]:
                ix += 1
                continue
            ix_end = ix + 1
            while ix_end < nx_c and mask[ix_end, iy]:
                ix_end += 1
            active_runs.setdefault((ix, ix_end), []).append((iy, iy + 1))
            ix = ix_end

    rects: list[tuple[float, float, float, float]] = []
    for (ix0, ix1), y_spans in active_runs.items():
        merged_y: list[tuple[int, int]] = []
        for y0_i, y1_i in y_spans:
            if merged_y and merged_y[-1][1] == y0_i:
                merged_y[-1] = (merged_y[-1][0], y1_i)
            else:
                merged_y.append((y0_i, y1_i))
        for iy0, iy1 in merged_y:
            rects.append((xs[ix0], ys[iy0], xs[ix1], ys[iy1]))
    rects.sort(key=lambda r: (r[1], r[0], r[3], r[2]))

    # Metal-to-air edges (not the seams between rectangles).
    x_edges_set: set[tuple[float, int]] = set()
    for ix in range(len(xs)):
        for iy in range(ny_c):
            left = bool(mask[ix - 1, iy]) if ix > 0 else False
            right = bool(mask[ix, iy]) if ix < nx_c else False
            if not left and right:
                x_edges_set.add((xs[ix], +1))
            elif left and not right:
                x_edges_set.add((xs[ix], -1))

    y_edges_set: set[tuple[float, int]] = set()
    for iy in range(len(ys)):
        for ix in range(nx_c):
            below = bool(mask[ix, iy - 1]) if iy > 0 else False
            above = bool(mask[ix, iy]) if iy < ny_c else False
            if not below and above:
                y_edges_set.add((ys[iy], +1))
            elif below and not above:
                y_edges_set.add((ys[iy], -1))

    gaps = [xs[i + 1] - xs[i] for i in range(len(xs) - 1)] + [ys[i + 1] - ys[i] for i in range(len(ys) - 1)]
    return {
        "z_m": z0,
        "rects": rects,
        "x_edges": sorted(x_edges_set),
        "y_edges": sorted(y_edges_set),
        "min_gap_m": min(gaps),
    }


# ---------------------------------------------------------------------------
# C-level stdout capture (teed, so the caller's log stays live)
# ---------------------------------------------------------------------------


def _run_capturing_fd1(fn: Any) -> str:
    """Run ``fn()`` while copying everything written to fd 1 (C++ ``cout`` included) into a string."""
    sys.stdout.flush()
    r_fd, w_fd = os.pipe()
    orig_fd = os.dup(1)
    os.dup2(w_fd, 1)
    os.close(w_fd)
    chunks: list[bytes] = []

    def _reader() -> None:
        try:
            while True:
                buf = os.read(r_fd, 4096)
                if not buf:
                    break
                os.write(orig_fd, buf)
                chunks.append(buf)
        finally:
            os.close(r_fd)

    reader = threading.Thread(target=_reader, daemon=True)
    reader.start()
    try:
        fn()
    finally:
        sys.stdout.flush()
        try:
            ctypes.CDLL("ucrtbase").fflush(None)
        except Exception:
            pass
        os.dup2(orig_fd, 1)
        reader.join(timeout=10.0)
        os.close(orig_fd)
    return b"".join(chunks).decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Post-processing helpers
# ---------------------------------------------------------------------------


def _parabolic_min_s11_hz(freqs_hz: np.ndarray, s11: np.ndarray) -> tuple[float, int]:
    """Deck method: discrete minimum of 20*log10(|S11|) plus 3-point parabolic interpolation in dB."""
    s11_db = 20.0 * np.log10(np.maximum(np.abs(s11), 1.0e-30))
    idx = int(np.argmin(s11_db))
    if 0 < idx < len(freqs_hz) - 1:
        ym, y0, yp = float(s11_db[idx - 1]), float(s11_db[idx]), float(s11_db[idx + 1])
        denom = 2.0 * (ym - 2.0 * y0 + yp)
        if denom > 0.0:
            delta = (ym - yp) / denom
            return float(freqs_hz[idx]) + delta * float(freqs_hz[idx + 1] - freqs_hz[idx]), idx
    return float(freqs_hz[idx]), idx


def _parse_banner_versions(banner: str) -> tuple[str | None, str | None]:
    m_oems = re.search(r"openEMS\s+\S+\s+--\s+version\s+(v[^\s|]+)", banner)
    m_csx = re.search(r"CSXCAD\s+--\s+Version:\s+(v[^\s|]+)", banner)
    return (m_oems.group(1) if m_oems else None, m_csx.group(1) if m_csx else None)


def _parse_run_log(stdout_text: str) -> dict[str, Any]:
    """Read the facts openEMS printed: operator size, timestep, progress lines, end of run."""
    def _find(pattern: str, cast: Any) -> Any:
        match = re.search(pattern, stdout_text)
        return cast(match.group(1)) if match else None

    # Progress lines: "[@ 12s] Timestep: 1234 || Speed: 123.4 MC/s (1.2e-02 s/TS) || Energy: ~1.2e-10 (- 3.21dB)"
    progress = re.findall(
        r"Timestep:\s*(\d+)\s*\|\|\s*Speed:\s*([0-9.eE+-]+)\s*MC/s.*?Energy:\s*~?([0-9.eE+-]+)\s*\(-\s*([0-9.eE+-]+)\s*dB\)",
        stdout_text,
    )
    last = progress[-1] if progress else None
    speeds = [float(row[1]) for row in progress]
    return {
        "operator_cells_reported": _find(r"=\s*(\d+)\s*Cells", int),
        "timestep_s": _find(r"FDTD timestep is:\s*([0-9.eE+-]+)\s*s", float),
        "timestep_method": _find(r"Timestep method name\s*:\s*(\S+)", str),
        "excitation_length_ts": _find(r"Excitation signal length is:\s*(\d+)\s*timesteps", int),
        "voltage_excitations": _find(r"Voltage excitations\s*:\s*(\d+)", int),
        "lumped_rlc_active_cells": _find(r"Active cells\s*:\s*(\d+)", int),
        "pec_edges": _find(r"Number of PEC edges\s*:\s*(\d+)", int),
        # openEMS tries 1..n threads at the start and then prints the count it keeps
        "engine_threads": _find(r"Best performance found using\s*(\d+)\s*threads", int),
        "timesteps_run": _find(r"Time for\s+(\d+)\s+iterations", int),
        "solver_reported_run_time_s": _find(r"iterations with [0-9.eE+-]+ cells\s*:\s*([0-9.eE+-]+)\s*sec", float),
        "solver_reported_speed_mc_s": _find(r"Speed:\s*([0-9.eE+-]+)\s*MCells/s", float),
        "last_progress_timestep": int(last[0]) if last else None,
        "last_progress_energy": float(last[2]) if last else None,
        "last_progress_energy_decay_db": -float(last[3]) if last else None,
        "progress_speed_mc_s_min": min(speeds) if speeds else None,
        "progress_speed_mc_s_max": max(speeds) if speeds else None,
        "max_timesteps_warning": "Max. number of timesteps was reached" in stdout_text,
        "unused_primitive_warnings": re.findall(r"Warning: Unused primitive[^\r\n]*", stdout_text),
    }


# ---------------------------------------------------------------------------
# Main simulation driver
# ---------------------------------------------------------------------------


def run_simulation(deck_path: Path, mesh_level: str, workdir: Path, out_path: Path,
                   setup_only: bool = False) -> None:
    t_total_start = time.perf_counter()
    deck = json.loads(deck_path.read_text(encoding="utf-8"))

    oems_runs = [r for r in deck["runs"] if r.get("engine") == "openems"]
    if len(oems_runs) != 1:
        raise ValueError(f"expected 1 openems run in deck, found {len(oems_runs)}")
    run = oems_runs[0]
    lvl_matches = [m for m in run["mesh_levels"] if m.get("level") == mesh_level]
    if len(lvl_matches) != 1:
        raise ValueError(f"mesh level {mesh_level!r} not found in openems run")
    mesh_settings = lvl_matches[0]["mesh_settings"]

    geom = _by_name(deck["geometry"], "geometry")
    materials = _by_name(deck["materials"], "materials")
    ports = _by_name(deck["ports"], "ports")
    boundaries = _by_name(deck["boundaries"], "boundaries")
    probes = _by_name(deck["probes"], "probes")

    c0 = float(deck["constants"]["c0_m_s"])
    eta0 = float(deck["constants"]["eta0_ohm"])
    eps0 = 1.0 / (eta0 * c0)

    f_start_hz = float(run["f_start_hz"])
    f_stop_hz = float(run["f_stop_hz"])
    f_points = int(run["f_points"])
    freqs = np.linspace(f_start_hz, f_stop_hz, f_points)
    f_center_hz = 0.5 * (f_start_hz + f_stop_hz)

    # Deck entities of this run
    if len(run["boundary_refs"]) != 1:
        raise ValueError("expected exactly 1 boundary_ref in openems run")
    bc_spec = boundaries[run["boundary_refs"][0]]
    if bc_spec["kind"] != "pml":
        raise ValueError(f"expected pml boundary, got {bc_spec['kind']!r}")
    pml_layers = int(bc_spec["pml_layers"])

    if len(run["port_refs"]) != 1:
        raise ValueError("expected exactly 1 port_ref in openems run")
    port_spec = ports[run["port_refs"][0]]
    if port_spec["kind"] != "lumped_port":
        raise ValueError(f"expected lumped_port, got {port_spec['kind']!r}")

    if len(run["probe_refs"]) != 1:
        raise ValueError("expected exactly 1 probe_ref in openems run")
    probe_spec = probes[run["probe_refs"][0]]
    if probe_spec["kind"] != "nf2ff_box":
        raise ValueError(f"expected nf2ff_box probe, got {probe_spec['kind']!r}")

    # Geometry roles: the deck names of this case (run.geometry_refs).
    for required in ("air_box", "substrate", "ground_plane", "patch_conductor"):
        if required not in run["geometry_refs"]:
            raise ValueError(f"deck run does not reference geometry {required!r}")
    air_node = geom["air_box"]
    sub_node = geom["substrate"]
    gnd_node = geom["ground_plane"]
    patch_node = geom["patch_conductor"]

    air_min, air_max = _box_bounds_m(air_node)
    air_mat_spec = materials[air_node["material"]]
    if (float(air_mat_spec["eps_r"]), float(air_mat_spec["mu_r"]), float(air_mat_spec["sigma_s_m"]),
            float(air_mat_spec["tan_d"])) != (1.0, 1.0, 0.0, 0.0):
        raise ValueError("air_box must be vacuum (the FDTD background material)")
    sub_min, sub_max = _box_bounds_m(sub_node)
    sub_mat_spec = materials[sub_node["material"]]
    if sub_mat_spec["kind"] != "isotropic" or sub_mat_spec["dispersive_poles"]:
        raise ValueError("substrate must be a non-dispersive isotropic material")
    eps_r = float(sub_mat_spec["eps_r"])
    mu_r = float(sub_mat_spec["mu_r"])
    tan_d = float(sub_mat_spec["tan_d"])
    sigma_s = float(sub_mat_spec["sigma_s_m"])
    sub_kappa = sigma_s + 2.0 * math.pi * f_center_hz * eps0 * eps_r * tan_d
    sub_thickness = sub_max[2] - sub_min[2]

    gnd_sheet = evaluate_sheet_node(geom, gnd_node["name"])
    patch_sheet = evaluate_sheet_node(geom, patch_node["name"])
    if materials[gnd_node["material"]]["kind"] != "pec" or materials[patch_node["material"]]["kind"] != "pec":
        raise ValueError("ground_plane and patch_conductor must use pec material")

    # Excitation and end criterion (energy ratio: -50 dB -> 1e-5)
    gauss_f0_hz = f_center_hz
    gauss_fc_hz = GAUSS_FC_FALLBACK_FACTOR * (f_stop_hz - f_start_hz)
    end_criteria_db = float(mesh_settings["end_criteria_db"])
    end_criteria = 10.0 ** (end_criteria_db / 10.0)

    t_setup_start = time.perf_counter()
    FDTD = openEMS(NrTS=NR_TS_FALLBACK, EndCriteria=end_criteria)
    FDTD.SetGaussExcite(gauss_f0_hz, gauss_fc_hz)
    FDTD.SetBoundaryCond([f"PML_{pml_layers}"] * 6)

    CSX = ContinuousStructure()
    FDTD.SetCSX(CSX)
    mesh = CSX.GetGrid()
    mesh.SetDeltaUnit(1.0)  # deck coordinates are SI metres

    sub_prop = CSX.AddMaterial(sub_mat_spec["name"], epsilon=eps_r, mue=mu_r, kappa=sub_kappa)
    sub_prop.AddBox(start=sub_min, stop=sub_max, priority=int(sub_node["priority"]))

    gnd_prop = CSX.AddMetal(gnd_node["name"])
    for x0, y0, x1, y1 in gnd_sheet["rects"]:
        gnd_prop.AddBox(start=[x0, y0, gnd_sheet["z_m"]], stop=[x1, y1, gnd_sheet["z_m"]],
                        priority=int(gnd_node["priority"]))

    patch_prop = CSX.AddMetal(patch_node["name"])
    for x0, y0, x1, y1 in patch_sheet["rects"]:
        patch_prop.AddBox(start=[x0, y0, patch_sheet["z_m"]], stop=[x1, y1, patch_sheet["z_m"]],
                          priority=int(patch_node["priority"]))

    # Port data from the deck (the primitives are created once the mesh exists)
    port_bbox = port_spec["location"]["bbox_si"]
    port_min = [float(v) for v in port_bbox["min_m"]]
    port_max = [float(v) for v in port_bbox["max_m"]]
    dir_vec = [float(v) for v in port_spec["location"]["direction_si"]]
    nonzero_axes = [i for i, v in enumerate(dir_vec) if abs(v) > 0.0]
    if len(nonzero_axes) != 1 or dir_vec[nonzero_axes[0]] <= 0.0:
        raise ValueError(f"expected a port direction along one positive axis, got {dir_vec!r}")
    p_axis = nonzero_axes[0]
    p_dir = "xyz"[p_axis]
    if not port_max[p_axis] > port_min[p_axis]:
        raise ValueError("the port has no extent along its direction")
    z0_ohm = float(port_spec["z0_target_ohm"])
    excite_v = float(port_spec["voltage_v"])
    if float(port_spec.get("phase_deg", 0.0)) != 0.0:
        raise ValueError("a port phase other than 0 is not supported for the single-port pulse excitation")

    # ---- Mesh from the deck mesh_settings ---------------------------------
    eps_r_max = max(float(materials[m]["eps_r"]) for m in (sub_node["material"], air_node["material"]))
    lambda_min_medium_m = c0 / (f_stop_hz * math.sqrt(eps_r_max))
    max_cell_m = min(
        float(mesh_settings["max_cell_size_m"]),
        lambda_min_medium_m / float(mesh_settings["cells_per_wavelength"]),
    )
    min_cell_m = float(mesh_settings["min_cell_size_m"])

    # air_box is the physical domain
    mesh.AddLine("x", [air_min[0], air_max[0]])
    mesh.AddLine("y", [air_min[1], air_max[1]])
    mesh.AddLine("z", [air_min[2], air_max[2]])

    # Substrate thickness: equal cells; the sheets at z = 0 and z = h are on mesh lines
    n_z_sub = max(4, int(math.ceil(sub_thickness / (SUBSTRATE_Z_DIVISOR_FALLBACK * min_cell_m))))
    mesh.AddLine("z", np.linspace(sub_min[2], sub_max[2], n_z_sub + 1))

    # Port: only its extent along the port direction (ground plane to feed
    # line) gets explicit mesh lines. No mesh line is forced at the port's
    # transverse coordinates: they coincide with metal edges (feed-line sides,
    # feed-line end / ground edge), where the deck asks for the thirds rule,
    # and a line exactly on such an edge would defeat it.
    mesh.AddLine(p_dir, [port_min[p_axis], port_max[p_axis]])

    # Thirds rule at every metal edge in x and y: the edge lies at one third of
    # an edge cell of size edge_res (1/3 inside the metal, 2/3 outside).
    min_feature_gap = min(gnd_sheet["min_gap_m"], patch_sheet["min_gap_m"])
    edge_res_m = max(min_cell_m, min(EDGE_RES_MAX_CELL_FRACTION_FALLBACK * max_cell_m,
                                     EDGE_RES_MIN_CELLS_FALLBACK * min_cell_m,
                                     EDGE_RES_FEATURE_FRACTION_FALLBACK * min_feature_gap))
    thirds_rule = bool(mesh_settings.get("thirds_rule", False))
    for sheet in (gnd_sheet, patch_sheet):
        for axis, edges in (("x", sheet["x_edges"]), ("y", sheet["y_edges"])):
            for pos, inside_sign in edges:
                if thirds_rule:
                    mesh.AddLine(axis, [pos + inside_sign * edge_res_m / 3.0,
                                        pos - inside_sign * 2.0 * edge_res_m / 3.0])
                else:
                    mesh.AddLine(axis, [pos])

    mesh.SmoothMeshLines("all", max_cell_m, MESH_SMOOTH_RATIO_FALLBACK)

    # PML placement. The deck puts an 8-layer PML on the six outer faces of
    # air_box and an NF2FF box only 10 mm inside those faces. openEMS turns the
    # OUTERMOST n mesh cells into PML, so with air_box as the mesh extent the
    # NF2FF surface would lie inside the absorber. The PML cells are therefore
    # appended OUTSIDE air_box (n cells per side, each as large as the outermost
    # air cell on that side): air_box is the physical domain and its faces are
    # the air/PML interface.
    pml_cell_m: dict[str, list[float]] = {}
    for axis in "xyz":
        lines = np.sort(np.asarray(mesh.GetLines(axis), dtype=float))
        lo_cell = float(lines[1] - lines[0])
        hi_cell = float(lines[-1] - lines[-2])
        pml_cell_m[axis] = [lo_cell, hi_cell]
        mesh.AddLine(axis, [float(lines[0] - k * lo_cell) for k in range(1, pml_layers + 1)])
        mesh.AddLine(axis, [float(lines[-1] + k * hi_cell) for k in range(1, pml_layers + 1)])
        mesh.Sort(axis)

    x_lines = np.asarray(mesh.GetLines("x"), dtype=float)
    y_lines = np.asarray(mesh.GetLines("y"), dtype=float)
    z_lines = np.asarray(mesh.GetLines("z"), dtype=float)
    all_lines = (x_lines, y_lines, z_lines)
    dx, dy, dz = np.diff(x_lines), np.diff(y_lines), np.diff(z_lines)
    if min(float(np.min(dx)), float(np.min(dy)), float(np.min(dz))) <= 0.0:
        raise RuntimeError("mesh lines are not strictly increasing")

    def _snap(lines: np.ndarray, value: float) -> float:
        return float(lines[int(np.argmin(np.abs(lines - value)))])

    # Port primitives. The deck port is a sheet (zero extent along y in deck
    # 03). openEMS uses a zero-thickness excitation / resistor primitive only
    # when it lies exactly on a mesh plane, so each zero-extent coordinate is
    # moved to the nearest mesh line; the deck extent is kept on the other axes
    # (the field edges along p_dir at all mesh nodes inside it belong to the port).
    port_snapped_min = list(port_min)
    port_snapped_max = list(port_max)
    for axis_index in range(3):
        if port_min[axis_index] == port_max[axis_index]:
            port_snapped_min[axis_index] = port_snapped_max[axis_index] = _snap(
                all_lines[axis_index], port_min[axis_index])
    port_nodes = [
        [float(v) for v in lines if port_snapped_min[i] - 1e-12 <= v <= port_snapped_max[i] + 1e-12]
        for i, lines in enumerate(all_lines)
    ]
    if any(len(nodes) == 0 for nodes in port_nodes):
        raise RuntimeError("the port contains no mesh node on at least one axis")
    port = FDTD.AddLumpedPort(
        port_nr=1,
        R=z0_ohm,
        start=port_snapped_min,
        stop=port_snapped_max,
        p_dir=p_dir,
        excite=excite_v,
        priority=PORT_PRIORITY_FALLBACK,
    )

    # NF2FF box from the deck probe (openEMS snaps the recording planes to the mesh)
    nf2ff_bbox = probe_spec["bbox_si"]
    nf2ff_min = [float(v) for v in nf2ff_bbox["min_m"]]
    nf2ff_max = [float(v) for v in nf2ff_bbox["max_m"]]
    nf2ff_box = FDTD.CreateNF2FFBox(start=nf2ff_min, stop=nf2ff_max)
    nf2ff_snapped_min = [_snap(l, v) for l, v in zip(all_lines, nf2ff_min)]
    nf2ff_snapped_max = [_snap(l, v) for l, v in zip(all_lines, nf2ff_max)]
    t_setup_s = time.perf_counter() - t_setup_start

    mesh_facts: dict[str, Any] = {
        "delta_unit_m": 1.0,
        "line_counts": [int(len(x_lines)), int(len(y_lines)), int(len(z_lines))],
        "cell_count": int((len(x_lines) - 1) * (len(y_lines) - 1) * (len(z_lines) - 1)),
        "grid_node_count": int(len(x_lines) * len(y_lines) * len(z_lines)),
        "min_cell_size_m": float(min(np.min(dx), np.min(dy), np.min(dz))),
        "max_cell_size_m": float(max(np.max(dx), np.max(dy), np.max(dz))),
        "min_cell_per_axis_m": [float(np.min(dx)), float(np.min(dy)), float(np.min(dz))],
        "max_cell_per_axis_m": [float(np.max(dx)), float(np.max(dy)), float(np.max(dz))],
        "max_cell_target_m": max_cell_m,
        "lambda_min_medium_m": lambda_min_medium_m,
        "thirds_rule": thirds_rule,
        "edge_res_m": edge_res_m,
        "substrate_z_cells": n_z_sub,
        "smooth_ratio": MESH_SMOOTH_RATIO_FALLBACK,
        "pml_layers": pml_layers,
        "pml_placement": "outside air_box: pml_layers cells appended beyond each air_box face",
        "pml_cell_size_lo_hi_m": pml_cell_m,
        "mesh_extent_with_pml_m": {
            "min_m": [float(x_lines[0]), float(y_lines[0]), float(z_lines[0])],
            "max_m": [float(x_lines[-1]), float(y_lines[-1]), float(z_lines[-1])],
        },
        "pml_inner_bounds_m": {
            "min_m": [float(x_lines[pml_layers]), float(y_lines[pml_layers]), float(z_lines[pml_layers])],
            "max_m": [float(x_lines[-pml_layers - 1]), float(y_lines[-pml_layers - 1]),
                      float(z_lines[-pml_layers - 1])],
        },
        "x_lines_m": [float(v) for v in x_lines],
        "y_lines_m": [float(v) for v in y_lines],
        "z_lines_m": [float(v) for v in z_lines],
    }
    port_facts = {
        "deck_bbox_m": {"min_m": port_min, "max_m": port_max},
        "placed_at_m": {"min_m": port_snapped_min, "max_m": port_snapped_max},
        "mesh_nodes_in_port_m": port_nodes,
        "direction": p_dir,
        "resistance_ohm": z0_ohm,
        "excite_v": excite_v,
    }

    # ---- Run ---------------------------------------------------------------
    workdir.mkdir(parents=True, exist_ok=True)
    t_fdtd_start = time.perf_counter()
    stdout_text = _run_capturing_fd1(
        lambda: FDTD.Run(str(workdir), cleanup=True, setup_only=setup_only, verbose=1)
    )
    t_fdtd_s = time.perf_counter() - t_fdtd_start
    log_facts = _parse_run_log(stdout_text)
    mesh_facts["timestep_s"] = log_facts["timestep_s"]
    mesh_facts["operator_cells_reported"] = log_facts["operator_cells_reported"]

    banner_lines = []
    for line in stdout_text.splitlines():
        if line.startswith("Create FDTD operator"):
            break
        if line.strip().startswith(("-", "|", "Used external", "CSXCAD", "hdf5", "compiled against", "tinyxml",
                                    "fparser", "boost", "vtk")):
            banner_lines.append(line.rstrip())
    banner_text = "\n".join(banner_lines).strip()
    banner_oems_ver, banner_csx_ver = _parse_banner_versions(banner_text)
    solver_version = {
        "banner": banner_text,
        "banner_openems_version": banner_oems_ver,
        "banner_csxcad_version": banner_csx_ver,
        "openems_metadata_version": importlib.metadata.version("openEMS"),
        "csxcad_metadata_version": importlib.metadata.version("CSXCAD"),
        "openems_module_version": getattr(openEMS_pkg, "__version__", None),
        "csxcad_module_version": getattr(CSXCAD, "__version__", None),
        "python_version": sys.version.split()[0],
        "numpy_version": np.__version__,
    }

    if log_facts["voltage_excitations"] in (None, 0):
        raise RuntimeError("openEMS reports no voltage excitation: the port is not on the mesh")
    if log_facts["unused_primitive_warnings"]:
        raise RuntimeError(f"openEMS did not use a primitive: {log_facts['unused_primitive_warnings']}")

    if setup_only:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps({
            "setup_only": True, "mesh_level": mesh_level, "solver_version": solver_version,
            "mesh": mesh_facts, "port": port_facts, "log_facts": log_facts,
            "nf2ff_box_snapped_to_mesh_m": {"min_m": nf2ff_snapped_min, "max_m": nf2ff_snapped_max},
        }, indent=2) + "\n", encoding="utf-8")
        return

    end_criteria_reached = (not log_facts["max_timesteps_warning"]) and (
        log_facts["timesteps_run"] is not None and log_facts["timesteps_run"] < NR_TS_FALLBACK)

    # ---- Port post-processing on the deck sweep ---------------------------
    t_port_start = time.perf_counter()
    port.CalcPort(str(workdir), freqs, ref_impedance=z0_ohm)
    s11_sweep = np.asarray(port.uf_ref / port.uf_inc, dtype=complex)
    zin_sweep = np.asarray(port.uf_tot / port.if_tot, dtype=complex)
    p_acc_sweep = np.asarray(port.P_acc, dtype=float)
    p_inc_sweep = np.asarray(port.P_inc, dtype=float)
    port_time = np.asarray(port.u_time, dtype=float)
    port_ut = np.asarray(port.ut_tot, dtype=float)
    port_it = np.asarray(port.it_tot, dtype=float)

    f0_hz, f0_discrete_idx = _parabolic_min_s11_hz(freqs, s11_sweep)

    # Port powers at exactly f0, the frequency of the far-field transform
    port.CalcPort(str(workdir), np.array([f0_hz]), ref_impedance=z0_ohm)
    p_acc_f0 = float(port.P_acc[0])
    p_inc_f0 = float(port.P_inc[0])
    s11_f0 = complex(port.uf_ref[0] / port.uf_inc[0])
    if p_acc_f0 <= 0.0 or p_inc_f0 <= 0.0:
        raise RuntimeError(f"non-positive port power at f0 = {f0_hz}: P_acc = {p_acc_f0}, P_inc = {p_inc_f0}")
    t_port_s = time.perf_counter() - t_port_start

    # ---- NF2FF at f0 --------------------------------------------------------
    t_nf2ff_start = time.perf_counter()
    theta_deg = np.arange(THETA_START_DEG_FALLBACK, THETA_STOP_DEG_FALLBACK + 1e-9, THETA_STEP_DEG_FALLBACK)
    phi_deg = np.arange(PHI_START_DEG_FALLBACK, PHI_STOP_DEG_FALLBACK + 1e-9, PHI_STEP_DEG_FALLBACK)
    nf2ff_res = nf2ff_box.CalcNF2FF(str(workdir), f0_hz, theta_deg, phi_deg,
                                    center=NF2FF_CENTER_FALLBACK_M, read_cached=False)
    dmax_linear = float(nf2ff_res.Dmax[0])
    prad_w = float(nf2ff_res.Prad[0])
    e_norm = np.asarray(nf2ff_res.E_norm[0], dtype=float)  # (theta, phi), V/m at r = 1 m
    if e_norm.shape != (len(theta_deg), len(phi_deg)):
        raise RuntimeError(f"NF2FF field has shape {e_norm.shape}, expected (theta, phi)")
    e_norm_max = float(np.max(e_norm))
    if not (e_norm_max > 0.0 and prad_w > 0.0 and dmax_linear > 0.0):
        raise RuntimeError("NF2FF returned a zero field, power or directivity")
    i_theta, i_phi = np.unravel_index(int(np.argmax(e_norm)), e_norm.shape)

    directivity_linear = dmax_linear * (e_norm / e_norm_max) ** 2
    # Cross-check of Dmax: directivity from the far-field magnitude itself,
    # D = 4*pi*r^2 * |E|^2 / (2*eta0) / Prad with r = 1 m (the CalcNF2FF radius).
    dmax_from_field = 4.0 * math.pi * e_norm_max**2 / (2.0 * eta0) / prad_w
    radiation_efficiency = prad_w / p_acc_f0
    total_efficiency = prad_w / p_inc_f0
    gain_dbi = 10.0 * np.log10(np.maximum(directivity_linear * radiation_efficiency, GAIN_FLOOR_LINEAR))
    realized_gain_dbi = 10.0 * np.log10(np.maximum(directivity_linear * total_efficiency, GAIN_FLOOR_LINEAR))
    t_nf2ff_s = time.perf_counter() - t_nf2ff_start

    # Sizes of the solver's own files in the work directory (they are not kept)
    work_files = sorted(
        ({"name": child.name, "size_bytes": child.stat().st_size} for child in workdir.iterdir() if child.is_file()),
        key=lambda item: item["name"],
    )
    # The port voltage and current time series are the solver's primary output;
    # keep them decimated (every k-th sample) so the fixture stays small.
    keep_every = max(1, int(math.ceil(len(port_time) / 4000)))

    fallbacks = [
        {"name": "gauss_excite_fc_hz", "value": gauss_fc_hz,
         "reason": "Gaussian pulse 20 dB half-bandwidth is not in the deck; (f_stop - f_start) / 2."},
        {"name": "nr_ts_limit", "value": NR_TS_FALLBACK,
         "reason": "Timestep cap is not in the deck; large enough for the end criterion to stop the run."},
        {"name": "mesh_smooth_ratio", "value": MESH_SMOOTH_RATIO_FALLBACK,
         "reason": "Mesh grading ratio is not in the deck; openEMS tutorial value."},
        {"name": "substrate_z_cells", "value": n_z_sub,
         "reason": f"Cells across the substrate are not in the deck; max(4, ceil(h / ({SUBSTRATE_Z_DIVISOR_FALLBACK}"
                   " * min_cell_size_m)))."},
        {"name": "thirds_rule_edge_res_m", "value": edge_res_m,
         "reason": "The deck sets thirds_rule but no edge cell size; max(min_cell, min(0.5 * max_cell, "
                   "3 * min_cell, 0.6 * smallest feature))."},
        {"name": "port_priority", "value": PORT_PRIORITY_FALLBACK,
         "reason": "CSXCAD priority of the port primitives is not in the deck; above substrate and metal."},
        {"name": "port_placement", "value": {"min_m": port_snapped_min, "max_m": port_snapped_max},
         "reason": "No mesh line is forced at the port's transverse coordinates (they are metal edges under the "
                   "thirds rule); each zero-extent port coordinate is moved to the nearest mesh line."},
        {"name": "pml_placement", "value": "outside air_box",
         "reason": "The deck does not say whether the PML layers lie inside or outside air_box; they are "
                   "appended outside, because the deck's NF2FF box is only 10 mm inside the air_box faces."},
        {"name": "substrate_loss_model", "value": {"kappa_s_m": sub_kappa, "f_hz": f_center_hz},
         "reason": "FDTD has no constant-tan_d material; tan_d becomes a conductivity at the sweep centre."},
        {"name": "nf2ff_angular_grid_deg",
         "value": {"theta_start_deg": THETA_START_DEG_FALLBACK, "theta_stop_deg": THETA_STOP_DEG_FALLBACK,
                   "theta_step_deg": THETA_STEP_DEG_FALLBACK, "phi_start_deg": PHI_START_DEG_FALLBACK,
                   "phi_stop_deg": PHI_STOP_DEG_FALLBACK, "phi_step_deg": PHI_STEP_DEG_FALLBACK},
         "reason": "The far-field angular grid is not in the deck."},
        {"name": "nf2ff_phase_center_m", "value": NF2FF_CENTER_FALLBACK_M,
         "reason": "The NF2FF phase centre is not in the deck; origin."},
    ]

    raw_result = {
        "case_id": deck["case_id"],
        "engine": "openems",
        "mesh_level": mesh_level,
        "solver_version": solver_version,
        "freqs_hz": [float(f) for f in freqs],
        "z0_ohm": z0_ohm,
        "s11_re": [float(v.real) for v in s11_sweep],
        "s11_im": [float(v.imag) for v in s11_sweep],
        "zin_re_ohm": [float(v.real) for v in zin_sweep],
        "zin_im_ohm": [float(v.imag) for v in zin_sweep],
        "p_inc_w": [float(v) for v in p_inc_sweep],
        "p_acc_w": [float(v) for v in p_acc_sweep],
        "f0_hz": f0_hz,
        "f0_discrete_idx": f0_discrete_idx,
        "s11_at_f0": [s11_f0.real, s11_f0.imag],
        "s11_db_at_f0": 20.0 * math.log10(abs(s11_f0)),
        "p_inc_at_f0_w": p_inc_f0,
        "p_acc_at_f0_w": p_acc_f0,
        "dmax_linear": dmax_linear,
        "dmax_dbi": 10.0 * math.log10(dmax_linear),
        "dmax_from_field_linear": dmax_from_field,
        "prad_w": prad_w,
        "radiation_efficiency": radiation_efficiency,
        "total_efficiency": total_efficiency,
        "peak_direction_deg": {"theta": float(theta_deg[i_theta]), "phi": float(phi_deg[i_phi])},
        "theta_deg": [float(t) for t in theta_deg],
        "phi_deg": [float(p) for p in phi_deg],
        "nf2ff_radius_m": 1.0,
        "e_norm_v_m": [[float(v) for v in row] for row in e_norm],
        "gain_dbi": [[float(v) for v in row] for row in gain_dbi],
        "peak_gain_dbi": float(np.max(gain_dbi)),
        "peak_realized_gain_dbi": float(np.max(realized_gain_dbi)),
        "port_time_series": {
            "decimation": keep_every,
            "samples_total": int(len(port_time)),
            "time_s": [float(v) for v in port_time[::keep_every]],
            "voltage_v": [float(v) for v in port_ut[::keep_every]],
            "current_a": [float(v) for v in port_it[::keep_every]],
        },
        "mesh": mesh_facts,
        "port": port_facts,
        "nf2ff_box_snapped_to_mesh_m": {"min_m": nf2ff_snapped_min, "max_m": nf2ff_snapped_max},
        "geometry": {
            "substrate_box_m": {"min_m": sub_min, "max_m": sub_max},
            "substrate_eps_r": eps_r,
            "substrate_kappa_s_m": sub_kappa,
            "ground_plane_z_m": gnd_sheet["z_m"],
            "ground_plane_rects_m": [list(r) for r in gnd_sheet["rects"]],
            "patch_z_m": patch_sheet["z_m"],
            "patch_rects_m": [list(r) for r in patch_sheet["rects"]],
            "nf2ff_bbox_m": {"min_m": nf2ff_min, "max_m": nf2ff_max},
            "air_box_m": {"min_m": air_min, "max_m": air_max},
        },
        "simulation": {
            "boundary": [f"PML_{pml_layers}"] * 6,
            "nr_ts_limit": NR_TS_FALLBACK,
            "end_criteria_db": end_criteria_db,
            "end_criteria_linear": end_criteria,
            "end_criteria_reached": end_criteria_reached,
            "gauss_f0_hz": gauss_f0_hz,
            "gauss_fc_hz": gauss_fc_hz,
            **{key: log_facts[key] for key in (
                "timesteps_run", "excitation_length_ts", "timestep_method", "voltage_excitations",
                "lumped_rlc_active_cells", "pec_edges", "engine_threads", "solver_reported_run_time_s",
                "solver_reported_speed_mc_s", "last_progress_timestep", "last_progress_energy",
                "last_progress_energy_decay_db", "progress_speed_mc_s_min", "progress_speed_mc_s_max")},
            "simulated_time_s": (log_facts["timesteps_run"] * log_facts["timestep_s"]
                                 if log_facts["timesteps_run"] and log_facts["timestep_s"] else None),
        },
        "wall_times_s": {
            "setup_and_mesh": t_setup_s,
            "fdtd_run": t_fdtd_s,
            "postprocess_port": t_port_s,
            "postprocess_nf2ff": t_nf2ff_s,
            "total": time.perf_counter() - t_total_start,
        },
        "work_files": work_files,
        "fallbacks": fallbacks,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(raw_result, indent=1) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run openEMS FDTD for benchmark deck 03_patch.json.")
    parser.add_argument("--deck", type=Path, required=True)
    parser.add_argument("--mesh-level", choices=("base", "finer_1", "finer_2"), required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--setup-only", action="store_true",
                        help="build the mesh and the FDTD operator, write the mesh facts, do not time-step")
    args = parser.parse_args(argv)
    run_simulation(args.deck.resolve(), args.mesh_level, args.workdir.resolve(), args.out.resolve(),
                   setup_only=args.setup_only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
