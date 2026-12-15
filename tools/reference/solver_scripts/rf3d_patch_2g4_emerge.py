"""EMerge solver-side script for benchmark deck 03 (case ``rf3d_patch_2g4``).

Runs INSIDE the EMerge runtime (``runtimes/emerge/venv/Scripts/python.exe``),
never with the current directory set to ``runtimes/``. It uses only the standard
library and that runtime's packages (emerge, gmsh, numpy, psutil) and never
imports ``emengine``.

    python rf3d_patch_2g4_emerge.py --deck <03_patch.json> --mesh-level <base|finer_1|finer_2>
                                    --workdir <dir> --out <raw_result.json> [--mesh-only]

``--mesh-only`` stops after meshing and writes the mesh counts and the number of
unknowns (the case module uses it to size a level before it is solved, and to
record the size of a level that is not solved). A memory guard stops the process
with exit code 75 when its memory (the larger of working set and private bytes)
passes 80 % of the installed RAM, or when the whole machine has less than
300 MB of available memory for four samples (two seconds); the raw result then
holds ``status = "stopped_by_memory_guard"``, the condition that fired
(``stop_reason``) and the measured memory. The second condition depends on what
other programs hold, so a stop by it does not show that the level exceeds the
machine.

Geometry, materials, port, sweep, mesh settings and the far-field (NF2FF)
surface come from the deck. One deck item is NOT applied: the outer boundary.
The deck asks for a PML on the air-box faces; this script closes the air box
with an absorbing boundary condition instead (``ABC_FALLBACK``). That is a
physical deviation from the deck, its effect on f0 and gain has not been
measured, and the raw result marks it (``fallbacks``, id ``radiation_boundary``,
``physical_deviation_from_deck``). Whatever else EMerge needs and the deck does
not define is a named ``*_FALLBACK`` constant below; each one that is used is
also written into the raw result (``fallbacks``).

Physics of the set-up
---------------------
- Units: SI throughout (the deck is SI; EMerge works in metres and hertz).
- Geometry: every deck ``box`` primitive with three non-zero sizes is an
  ``em.geo.Box``; a box with ``size_z_m == 0`` is a zero-thickness ``XYPlate``.
  Deck booleans (``cut``, ``union``) are OpenCASCADE cut/fuse. Sheets with the
  deck material of kind ``pec`` become PEC boundary conditions (EMerge does that
  for every surface object whose material is ``em.lib.PEC``).
- Materials: ``er = eps_r``, ``ur = mu_r``, ``tand = tan_d``, ``cond = sigma_s_m``.
- Port: the deck's ``lumped_port`` is an EMerge ``LumpedPort`` on the rectangle
  ``location.bbox_si`` (a vertical face on the substrate edge between ground
  plane and feed line). ``height`` is the extent along ``direction_si`` (the
  direction of the port voltage), ``width`` the extent across it, ``Z0`` the
  deck's ``z0_target_ohm``. EMerge models it as a source in series with Z0
  (sheet impedance ``Z0 * width / height``); S11 is referenced to Z0.
- Outer boundary: the deck asks for a PML (``pml_layers`` = 8, an FDTD cell
  count) on the six outer faces of the air box. This script applies EMerge's
  second-order absorbing boundary condition there instead; see
  ``ABC_FALLBACK``.
- Mesh: ``set_resolution(1 / elements_per_wavelength)`` (EMerge sizes elements
  as that fraction of the wavelength in each material at the highest sweep
  frequency), ``set_basis_space(element_order)``, no adaptive mesh refinement
  (``amr_max_passes`` must be 0).
- Sweep: with ``adaptive_sweep`` true, ``run_adaptive_sweep`` solves a subset of
  frequencies and fits a rational (AAA) model; the model is evaluated on the
  deck's ``f_points`` linear grid. Otherwise every grid point is solved.

Quantities extracted
--------------------
- ``S11`` (complex, port wave ratio b/a referenced to Z0) on the deck grid.
- ``f0``: discrete minimum of ``20*log10|S11|`` on that grid plus three-point
  parabolic interpolation in dB (the deck method).
- Far field: one extra solve exactly at ``f0``, then EMerge's Stratton-Chu
  transform of E and H on the six faces of the deck's ``nf2ff_box`` probe
  (meshed as a vacuum box inside the air box).
  ``U(theta, phi) = |E_ff|^2 / (2 * eta0)`` with ``E_ff`` the far field
  normalised to 1 m; ``P_rad`` = Poynting flux through the same surface;
  ``P_inc`` = EMerge's incident port power; ``P_acc = P_inc * (1 - |S11(f0)|^2)``.
  ``gain = 4*pi*U / P_acc`` (IEEE gain, no mismatch loss),
  ``realized gain = 4*pi*U / P_inc``, ``directivity = 4*pi*U / P_rad``,
  ``radiation efficiency = P_rad / P_acc``.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
import threading
import time
from pathlib import Path
from typing import Any

RAW_RESULT_FORMAT = "emengine.reference_raw.rf3d_patch_2g4_emerge/1"

# Exit code used when the memory guard stops the run (the raw result is still written).
EXIT_MEMORY_GUARD = 75

# plan/design/execution-plan.md (task 3-08): a solve may use at most 80 % of the
# machine's RAM. The guard below stops this process when its memory passes that
# share of the installed RAM. The measure is the larger of the working set (RSS)
# and the private (committed) bytes of this process: on a machine that is short
# of free RAM the working set stays small while the solver's memory is paged out,
# so the working set alone would never trip. The solver runs inside this
# process (threads, no child processes).
RAM_CEILING_FRACTION = 0.80
# Second guard condition: the whole machine is out of memory (other programs
# included). Stop instead of driving the machine into swap.
SYSTEM_AVAILABLE_FLOOR_MB = 300.0
MEMORY_SAMPLE_PERIOD_S = 0.5

# FALLBACK (deck 03 `boundaries[radiation_pml]`: kind "pml", pml_layers 8).
# EMerge 3.0.10 builds a PML as extra volumes outside the air box
# (em.geo.pmlbox) and needs a thickness, a grading exponent and a strength
# (deltamax) that the deck does not define; the deck's layer count is an FDTD
# cell count with no direct EMerge counterpart (the nearest one, N_mesh_layers,
# sets the PML element size to thickness / N_mesh_layers). Any PML also adds
# unknowns outside the air box. Measured on the 16 GB recording host on
# 2026-12-14 with the air box alone: finer_1 (520 146 unknowns) needs about
# 9.7 GB of private bytes, below the 80 % ceiling (13.0 GB), and whether it
# completed depended on how much memory other programs held at the time (one run
# completed; another was stopped by the guard's "machine out of available
# memory" condition at 8.4 GB). How much a PML adds was not measured.
# The script closes the air box with EMerge's absorbing boundary condition:
# second order, EMerge's default coefficient set "B", default radiation origin
# (0, 0, 0). This is a physical deviation from the deck. No PML variant was run,
# so the effect of this substitution on f0 and gain is not measured.
ABC_FALLBACK: dict[str, Any] = {"order": 2, "abctype": "B", "origin": None}

# FALLBACK: the deck port has `voltage_v` and `phase_deg`; EMerge's LumpedPort is
# driven by its available power. S11, gain and efficiency are ratios and do not
# depend on the drive level.
PORT_POWER_FALLBACK_W = 1.0

# FALLBACK: the deck says `adaptive_sweep: true` without sampler settings. These
# are the defaults of Microwave3D.run_adaptive_sweep in EMerge 3.0.10.
ADAPTIVE_SWEEP_FALLBACK: dict[str, Any] = {"n_initial": 5, "tol": 5.0e-3, "max_samples": 100}

# FALLBACK: the deck asks for a 3D pattern (post.nf2ff_3d_pattern) without an
# angular grid. Same grid as the reference dipole case: theta 0..180 deg in
# 1 deg steps, phi 0..360 deg in 5 deg steps (both ends included).
PATTERN_GRID_FALLBACK: dict[str, float] = {
    "theta_start_deg": 0.0, "theta_step_deg": 1.0, "theta_count": 181,
    "phi_start_deg": 0.0, "phi_step_deg": 5.0, "phi_count": 73,
}

# FALLBACK: the deck does not name a linear solver. EMerge 3.0.10 would pick its
# SPARTA direct solver; this script selects MKL PARDISO (also a sparse direct
# solver, shipped in the same runtime) because it needs less memory: at the base
# level 3.0 GB against 4.6 GB of private bytes, with f0 equal to 1e-5 Hz and
# gain to 1e-12 dB (measured 2026-12-14); at finer_1 SPARTA passed 14.2 GB in
# its first factorisation, above the 80 % ceiling of the 16 GB machine.
LINEAR_SOLVER_FALLBACK = "Pardiso"  # attribute of em.solvers

# FALLBACK (memory only, no effect on the equations): EMerge assembles the
# matrices of all frequencies of a batch before it solves them; one frequency
# per group keeps a single matrix in memory.
FREQUENCY_GROUPS_FALLBACK = 1

# FALLBACK: the deck defines `element_order` only. EMerge's second-order space
# exists as "mixed" (20 functions per tetrahedron, EMerge's default) and
# "complete" (30); the default is used.
BASIS_COMPLETE_FALLBACK = False

# Gains below this linear value are stored as this value (no -inf in the payload).
GAIN_LINEAR_FLOOR = 1.0e-20

# Geometric tolerance for picking mesh faces by their bounding box, metres.
FACE_PICK_TOL_M = 1.0e-5
# EMerge priority = PRIORITY_SCALE * (deck priority + 1), so that a probe box can
# sit between two deck priorities without changing the deck's order.
PRIORITY_SCALE = 10


class MemoryGuard:
    """Samples this process's memory and stops the process above the ceiling."""

    def __init__(self, out_path: Path, context: dict[str, Any]) -> None:
        import psutil

        self._psutil = psutil
        self._process = psutil.Process()
        self.total_mb = psutil.virtual_memory().total / 1048576.0
        self.ceiling_mb = RAM_CEILING_FRACTION * self.total_mb
        self.peak_rss_mb = 0.0
        self.peak_private_mb = 0.0
        self.min_system_available_mb = float("inf")
        self.stage = "start"
        self._out_path = out_path
        self._context = context
        self._stop = threading.Event()
        self._low_system_samples = 0
        self._thread = threading.Thread(target=self._loop, name="memory-guard", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def sample(self) -> None:
        info = self._process.memory_info()
        self.peak_rss_mb = max(self.peak_rss_mb, info.rss / 1048576.0)
        self.peak_private_mb = max(self.peak_private_mb, getattr(info, "private", info.vms) / 1048576.0)
        self.min_system_available_mb = min(
            self.min_system_available_mb, self._psutil.virtual_memory().available / 1048576.0)

    def summary(self) -> dict[str, Any]:
        return {
            "installed_ram_mb": self.total_mb,
            "ram_ceiling_fraction": RAM_CEILING_FRACTION,
            "ram_ceiling_mb": self.ceiling_mb,
            "peak_rss_mb": self.peak_rss_mb,
            "peak_private_mb": self.peak_private_mb,
            "min_system_available_mb": self.min_system_available_mb,
            "sample_period_s": MEMORY_SAMPLE_PERIOD_S,
            "ceiling_measure": "max(working set, private bytes) of the solver process",
            "system_available_floor_mb": SYSTEM_AVAILABLE_FLOOR_MB,
        }

    def _loop(self) -> None:
        while not self._stop.wait(MEMORY_SAMPLE_PERIOD_S):
            try:
                self.sample()
                available = self._psutil.virtual_memory().available / 1048576.0
            except Exception:  # the process is going away
                return
            reason = None
            if max(self.peak_rss_mb, self.peak_private_mb) > self.ceiling_mb:
                reason = "process memory (larger of working set and private bytes) above the RAM ceiling"
            elif available < SYSTEM_AVAILABLE_FLOOR_MB:
                self._low_system_samples += 1
                if self._low_system_samples >= 4:
                    reason = "machine out of available memory"
            else:
                self._low_system_samples = 0
            if reason is not None:
                result = dict(self._context)
                result.update({
                    "status": "stopped_by_memory_guard",
                    "stop_reason": reason,
                    "stopped_in_stage": self.stage,
                    "memory": self.summary(),
                })
                try:
                    _write_json(self._out_path, result)
                    sys.stderr.write(f"MEMORY GUARD: {reason} in stage {self.stage}: "
                                     f"{json.dumps(self.summary())}\n")
                    sys.stderr.flush()
                finally:
                    os._exit(EXIT_MEMORY_GUARD)


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, separators=(",", ":"), allow_nan=False)
        handle.write("\n")
    os.replace(temporary, path)


def _named(deck: dict[str, Any], section: str, name: str) -> dict[str, Any]:
    matches = [entry for entry in deck[section] if entry.get("name") == name]
    if len(matches) != 1:
        raise ValueError(f"deck section {section!r} has {len(matches)} entries named {name!r}")
    return matches[0]


def _box_bounds(params: dict[str, float]) -> tuple[list[float], list[float]]:
    lo = [params[f"center_{a}_m"] - 0.5 * params[f"size_{a}_m"] for a in "xyz"]
    hi = [params[f"center_{a}_m"] + 0.5 * params[f"size_{a}_m"] for a in "xyz"]
    return lo, hi


def find_f0(freqs_hz: list[float], s11: list[complex]) -> dict[str, Any]:
    """Deck method: discrete minimum of 20*log10|S11| and 3-point parabolic interpolation in dB."""
    level_db = [20.0 * math.log10(max(abs(value), 1.0e-300)) for value in s11]
    index = min(range(len(level_db)), key=level_db.__getitem__)
    info: dict[str, Any] = {
        "discrete_min_index": index,
        "discrete_min_freq_hz": freqs_hz[index],
        "discrete_min_s11_db": level_db[index],
        "interpolated": False,
        "f0_hz": freqs_hz[index],
        "s11_min_db": level_db[index],
        "minimum_at_sweep_edge": index in (0, len(level_db) - 1),
    }
    if 0 < index < len(level_db) - 1:
        left, mid, right = level_db[index - 1], level_db[index], level_db[index + 1]
        curvature = left - 2.0 * mid + right
        if curvature > 0.0:
            offset = 0.5 * (left - right) / curvature  # in grid steps, within [-0.5, 0.5]
            step = 0.5 * (freqs_hz[index + 1] - freqs_hz[index - 1])
            info.update({
                "interpolated": True,
                "offset_grid_steps": offset,
                "f0_hz": freqs_hz[index] + offset * step,
                "s11_min_db": mid - 0.125 * (left - right) ** 2 / curvature,
            })
    return info


def solve_case(deck_path: Path, mesh_level: str, workdir: Path, out_path: Path, mesh_only: bool = False) -> int:
    started = time.perf_counter()
    workdir.mkdir(parents=True, exist_ok=True)
    os.chdir(workdir)  # EMerge and gmsh write their scratch files into the current directory

    with deck_path.open("r", encoding="utf-8") as handle:
        deck = json.load(handle)
    runs = [entry for entry in deck["runs"] if entry["engine"] == "emerge"]
    if len(runs) != 1:
        raise ValueError(f"deck has {len(runs)} runs for engine 'emerge'")
    run = runs[0]
    levels = [entry for entry in run["mesh_levels"] if entry["level"] == mesh_level]
    if len(levels) != 1:
        raise ValueError(f"mesh level {mesh_level!r} is not in the deck run {run['run_id']!r}")
    mesh_settings = levels[0]["mesh_settings"]

    context: dict[str, Any] = {
        "raw_result_format": RAW_RESULT_FORMAT,
        "case_id": deck["case_id"],
        "deck_run_id": run["run_id"],
        "deck_hash": deck["deck_hash"],
        "mesh_level": mesh_level,
        "mesh_settings": mesh_settings,
    }
    guard = MemoryGuard(out_path, context)
    guard.start()
    # EMerge logs non-ASCII characters; a redirected Windows stream is cp1252 by default.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")

    import emerge as em
    import gmsh
    import numpy as np

    from importlib import metadata

    def distribution_version(name: str) -> str | None:
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            return None

    context["versions"] = {
        "emerge": str(em.__version__),  # what the package itself reports
        "emerge_distribution": distribution_version("emerge"),
        "gmsh_api": str(gmsh.__version__),
        "gmsh_distribution": distribution_version("gmsh"),
        "sparta_solver_distribution": distribution_version("sparta-solver"),
        "numpy": str(np.__version__),
        "scipy_distribution": distribution_version("scipy"),
        # MKL PARDISO is the linear solver of this script (LINEAR_SOLVER_FALLBACK).
        "mkl_distribution": distribution_version("mkl"),
        "intel_openmp_distribution": distribution_version("intel-openmp"),
        "python": platform.python_version(),
    }
    fallbacks: list[dict[str, Any]] = []
    timings: dict[str, float] = {}
    eta0 = float(deck["constants"]["eta0_ohm"])
    c0 = float(deck["constants"]["c0_m_s"])

    if run["analysis_type"] != "driven_frequency":
        raise ValueError(f"unsupported analysis_type {run['analysis_type']!r}")
    if int(mesh_settings["amr_max_passes"]) != 0:
        raise ValueError("this script runs fixed meshes only (amr_max_passes must be 0)")

    guard.stage = "geometry"
    stage_started = time.perf_counter()
    model = em.Simulation(f"{deck['case_id']}_{mesh_level}", loglevel="INFO",
                          load_file=False, save_file=False, write_log=False)
    context["versions"]["gmsh_library"] = str(gmsh.option.getString("General.Version"))
    model.set_solver(getattr(em.solvers, LINEAR_SOLVER_FALLBACK))
    fallbacks.append({
        "id": "linear_solver", "deck": None,
        "used": {"em.solvers": LINEAR_SOLVER_FALLBACK, "frequency_groups": FREQUENCY_GROUPS_FALLBACK},
        "reason": "The deck does not name a linear solver. MKL PARDISO is selected instead of EMerge's automatic "
                  "choice (SPARTA) because it needs less memory; both are sparse direct solvers of the same "
                  "system. One frequency per assembly group keeps one matrix in memory.",
    })

    # ---- materials -------------------------------------------------------
    def material_of(name: str) -> Any:
        entry = _named(deck, "materials", name)
        if entry["kind"] == "pec":
            return em.lib.PEC
        if entry["kind"] != "isotropic" or entry["dispersive_poles"]:
            raise ValueError(f"unsupported material {name!r}")
        return em.Material(er=float(entry["eps_r"]), ur=float(entry["mu_r"]), tand=float(entry["tan_d"]),
                           cond=float(entry["sigma_s_m"]), name=name)

    # ---- geometry (deck primitives and booleans) ---------------------------
    built: dict[str, Any] = {}

    def build(name: str) -> Any:
        if name in built:
            return built[name]
        node = _named(deck, "geometry", name)
        if node["kind"] == "primitive":
            if node["primitive_type"] != "box":
                raise ValueError(f"unsupported primitive_type {node['primitive_type']!r} ({name})")
            params = node["params"]
            center = (params["center_x_m"], params["center_y_m"], params["center_z_m"])
            size = (params["size_x_m"], params["size_y_m"], params["size_z_m"])
            if all(value > 0.0 for value in size):
                shape = em.geo.Box(size[0], size[1], size[2], position=center,
                                   alignment=em.geo.Alignment.CENTER, name=name)
            elif size[0] > 0.0 and size[1] > 0.0 and size[2] == 0.0:
                shape = em.geo.XYPlate(size[0], size[1], position=center,
                                       alignment=em.geo.Alignment.CENTER, name=name)
            else:
                raise ValueError(f"unsupported box sizes {size} ({name})")
        elif node["kind"] == "boolean":
            target = build(node["target"])
            tools = [build(tool) for tool in node["tools"]]
            if node["operation"] == "cut":
                shape = target
                for tool in tools:
                    shape = em.geo.subtract(shape, tool, remove_object=True, remove_tool=True)
            elif node["operation"] == "union":
                shape = em.geo.unite(target, *tools)
            else:
                raise ValueError(f"unsupported boolean operation {node['operation']!r} ({name})")
        else:
            raise ValueError(f"unsupported geometry kind {node['kind']!r} ({name})")
        if node.get("material") is not None:
            shape.set_material(material_of(node["material"]))
        shape.prio_set(PRIORITY_SCALE * (int(node["priority"]) + 1))
        built[name] = shape
        return shape

    for name in run["geometry_refs"]:
        build(name)

    # The computational domain is the volume primitive that contains all others.
    volume_names = [name for name in run["geometry_refs"]
                    if _named(deck, "geometry", name)["kind"] == "primitive"
                    and _named(deck, "geometry", name)["params"]["size_z_m"] > 0.0]
    bounds = {name: _box_bounds(_named(deck, "geometry", name)["params"]) for name in volume_names}
    domain_name = max(volume_names, key=lambda n: math.prod(h - l for l, h in zip(*bounds[n])))
    domain_lo, domain_hi = bounds[domain_name]
    for name in volume_names:
        lo, hi = bounds[name]
        if any(l < dl - 1e-12 or h > dh + 1e-12 for l, h, dl, dh in zip(lo, hi, domain_lo, domain_hi)):
            raise ValueError(f"geometry {name!r} is not inside the domain volume {domain_name!r}")
    domain_priority = int(_named(deck, "geometry", domain_name)["priority"])

    # ---- NF2FF probe: a vacuum box inside the domain whose faces get meshed ---
    (probe_name,) = run["probe_refs"]
    probe = _named(deck, "probes", probe_name)
    if probe["kind"] != "nf2ff_box":
        raise ValueError(f"unsupported probe kind {probe['kind']!r}")
    probe_lo = [float(v) for v in probe["bbox_si"]["min_m"]]
    probe_hi = [float(v) for v in probe["bbox_si"]["max_m"]]
    if any(not (dl < l < h < dh) for l, h, dl, dh in zip(probe_lo, probe_hi, domain_lo, domain_hi)):
        raise ValueError("the nf2ff box must lie strictly inside the domain volume")
    probe_box = em.geo.Box(*(h - l for l, h in zip(probe_lo, probe_hi)), position=tuple(probe_lo),
                           alignment=em.geo.Alignment.CORNER, name=probe_name)
    probe_box.set_material(material_of(_named(deck, "geometry", domain_name)["material"]))
    probe_box.prio_set(PRIORITY_SCALE * (domain_priority + 1) + PRIORITY_SCALE // 2)

    # ---- port face ---------------------------------------------------------
    (port_name,) = run["port_refs"]
    port = _named(deck, "ports", port_name)
    if port["kind"] != "lumped_port" or int(port["mode_count"]) != 1:
        raise ValueError(f"unsupported port {port_name!r}")
    port_lo = [float(v) for v in port["location"]["bbox_si"]["min_m"]]
    port_hi = [float(v) for v in port["location"]["bbox_si"]["max_m"]]
    extent = [h - l for l, h in zip(port_lo, port_hi)]
    direction = [float(v) for v in port["location"]["direction_si"]]
    flat_axes = [axis for axis in range(3) if extent[axis] == 0.0]
    voltage_axes = [axis for axis in range(3) if direction[axis] != 0.0]
    if len(flat_axes) != 1 or len(voltage_axes) != 1 or voltage_axes[0] == flat_axes[0]:
        raise ValueError("the lumped port must be an axis-aligned rectangle with an in-plane axis direction")
    voltage_axis = voltage_axes[0]
    (width_axis,) = [axis for axis in range(3) if axis not in (flat_axes[0], voltage_axis)]
    port_height = extent[voltage_axis]
    port_width = extent[width_axis]
    u_vector = [0.0, 0.0, 0.0]
    v_vector = [0.0, 0.0, 0.0]
    u_vector[width_axis] = port_width
    v_vector[voltage_axis] = port_height
    port_plate = em.geo.Plate(tuple(port_lo), tuple(u_vector), tuple(v_vector), name=port_name)
    port_z0 = float(port["z0_target_ohm"])

    model.commit_geometry()
    timings["geometry_s"] = time.perf_counter() - stage_started

    # ---- face selections by bounding box (checked by area) -------------------
    from emerge._emerge.selection import FaceSelection

    def faces_in(lo: list[float], hi: list[float]) -> list[int]:
        tol = FACE_PICK_TOL_M
        found = gmsh.model.getEntitiesInBoundingBox(lo[0] - tol, lo[1] - tol, lo[2] - tol,
                                                    hi[0] + tol, hi[1] + tol, hi[2] + tol, 2)
        return sorted(int(tag) for _, tag in found)

    def box_faces(lo: list[float], hi: list[float], what: str) -> tuple[list[int], dict[str, Any]]:
        tags: list[int] = []
        report: dict[str, Any] = {}
        for axis, axis_name in enumerate("xyz"):
            for side, value in (("min", lo[axis]), ("max", hi[axis])):
                face_lo, face_hi = list(lo), list(hi)
                face_lo[axis] = face_hi[axis] = value
                face_tags = faces_in(face_lo, face_hi)
                area = sum(gmsh.model.occ.getMass(2, tag) for tag in face_tags)
                expected = math.prod(hi[a] - lo[a] for a in range(3) if a != axis)
                if not face_tags or abs(area - expected) > 1e-6 * expected:
                    raise RuntimeError(f"{what} face {axis_name}_{side}: found area {area}, expected {expected}")
                report[f"{axis_name}_{side}"] = {"face_tags": face_tags, "area_m2": area}
                tags.extend(face_tags)
        if len(set(tags)) != len(tags):
            raise RuntimeError(f"{what}: a face was selected twice")
        return tags, report

    gmsh.model.occ.synchronize()
    outer_tags, outer_report = box_faces(domain_lo, domain_hi, "outer boundary")
    probe_tags, probe_report = box_faces(probe_lo, probe_hi, "nf2ff box")
    port_tags = faces_in(port_lo, port_hi)
    port_area = sum(gmsh.model.occ.getMass(2, tag) for tag in port_tags)
    if not port_tags or abs(port_area - port_width * port_height) > 1e-6 * port_width * port_height:
        raise RuntimeError(f"port face: found area {port_area}, expected {port_width * port_height}")
    all_exterior = sorted(int(tag) for _, tag in gmsh.model.getBoundary(gmsh.model.getEntities(3), True, False))
    if sorted(outer_tags) != all_exterior:
        raise RuntimeError("the outer boundary of the mesh is not exactly the six faces of the domain volume")

    # ---- boundary conditions --------------------------------------------------
    (boundary_name,) = run["boundary_refs"]
    boundary = _named(deck, "boundaries", boundary_name)
    if domain_name not in str(boundary["applies_to"]):
        raise ValueError(f"boundary {boundary_name!r} does not name the domain volume {domain_name!r}")
    if boundary["kind"] != "pml":
        raise ValueError(f"unsupported boundary kind {boundary['kind']!r}")
    model.mw.bc.AbsorbingBoundary(FaceSelection(outer_tags), order=ABC_FALLBACK["order"],
                                  abctype=ABC_FALLBACK["abctype"])
    fallbacks.append({
        "id": "radiation_boundary",
        "deck": {"kind": boundary["kind"], "pml_layers": boundary["pml_layers"]},
        "used": {"emerge_bc": "AbsorbingBoundary", **ABC_FALLBACK, "face_tags": outer_tags},
        "physical_deviation_from_deck": True,
        "effect_measured": False,
        "reason": "EMerge builds a PML as extra volumes (em.geo.pmlbox) that need a thickness, grading "
                  "exponent and strength the deck does not define, and the deck's layer count is an FDTD cell "
                  "count. The air box is closed with EMerge's second-order absorbing boundary condition "
                  "instead. No PML variant was run; the effect of the substitution is not measured.",
    })
    lumped = model.mw.bc.LumpedPort(
        FaceSelection(port_tags), 1, width=port_width, height=port_height,
        direction=tuple(direction), power=PORT_POWER_FALLBACK_W, Z0=port_z0)
    fallbacks.append({
        "id": "port_drive",
        "deck": {"voltage_v": port["voltage_v"], "phase_deg": port["phase_deg"]},
        "used": {"power_w": PORT_POWER_FALLBACK_W},
        "reason": "EMerge drives a lumped port by available power; all extracted quantities are ratios.",
    })

    # ---- sweep and mesh settings -------------------------------------------
    f_start, f_stop, f_points = float(run["f_start_hz"]), float(run["f_stop_hz"]), int(run["f_points"])
    grid_hz = [f_start + k * (f_stop - f_start) / (f_points - 1) for k in range(f_points)]
    elements_per_wavelength = float(mesh_settings["elements_per_wavelength"])
    model.mw.set_basis_space(element_order=int(mesh_settings["element_order"]), complete=BASIS_COMPLETE_FALLBACK)
    fallbacks.append({
        "id": "basis_space",
        "deck": {"element_order": mesh_settings["element_order"]},
        "used": {"complete": BASIS_COMPLETE_FALLBACK},
        "reason": "The deck gives the order only; EMerge's default (mixed order) second-order space is used.",
    })
    model.mw.set_resolution(1.0 / elements_per_wavelength)
    model.mw.set_frequency_range(f_start, f_stop, f_points)

    guard.stage = "mesh"
    stage_started = time.perf_counter()
    model.generate_mesh()
    timings["mesh_s"] = time.perf_counter() - stage_started
    mesh = model.mesh
    mesh_facts: dict[str, Any] = {
        "tets": int(mesh.n_tets), "tris": int(mesh.n_tris), "edges": int(mesh.n_edges),
        "nodes": int(mesh.n_nodes),
        "max_element_size_air_m": c0 / f_stop / elements_per_wavelength,
        "domain_volume": domain_name,
    }
    if int(mesh_settings["element_order"]) == 2 and not BASIS_COMPLETE_FALLBACK:
        # Second-order mixed space: two unknowns per edge and two per face (before boundary conditions).
        mesh_facts["dof_from_mesh_counts"] = 2 * (int(mesh.n_edges) + int(mesh.n_tris))
    context["mesh"] = mesh_facts
    print(f"[rf3d_patch_2g4_emerge] mesh {mesh_level}: {mesh_facts}", flush=True)
    if mesh_only:
        guard.sample()
        guard.stop()
        timings["total_s"] = time.perf_counter() - started
        result = dict(context)
        result.update({"status": "mesh_only", "timings_s": timings, "memory": guard.summary()})
        _write_json(out_path, result)
        return 0

    # ---- surface triangles for the mesh preview ---------------------------------
    def surface_group(name: str, tags: list[int], extras: dict[str, Any]) -> dict[str, Any]:
        triangle_ids = np.asarray(mesh.get_triangles(list(tags)), dtype=np.int64)
        corners = np.asarray(mesh.tris)[:, triangle_ids]
        used, inverse = np.unique(corners.T.reshape(-1), return_inverse=True)
        positions = np.asarray(mesh.nodes)[:, used].T
        extras = {**extras, "area_m2": float(sum(gmsh.model.occ.getMass(2, int(tag)) for tag in tags))}
        return {
            "name": name, "face_tags": [int(tag) for tag in tags], "extras": extras,
            "positions": [[round(float(c), 9) for c in row] for row in positions.tolist()],
            "indices": [int(i) for i in inverse.tolist()],
        }

    preview: list[dict[str, Any]] = []
    for name in run["geometry_refs"]:
        node = _named(deck, "geometry", name)
        shape = built[name]
        if name == domain_name:
            tags, kind = list(outer_tags), "domain_outer_faces"
        elif shape.dim == 2:
            tags, kind = [int(tag) for tag in shape.tags], "sheet"
        else:
            lo, hi = bounds[name]
            tags, kind = box_faces(lo, hi, name)[0], "volume_faces"
        preview.append(surface_group(name, tags, {"kind": kind, "material": node.get("material")}))
    preview.append(surface_group(port_name, port_tags, {"kind": "lumped_port", "z0_ohm": port_z0}))
    preview.append(surface_group(probe_name, probe_tags, {"kind": "nf2ff_surface"}))

    # ---- frequency sweep --------------------------------------------------------
    guard.stage = "sweep"
    stage_started = time.perf_counter()
    scratch = str(workdir / "EMergeSparse")
    if run["adaptive_sweep"]:
        data = model.mw.run_adaptive_sweep(harddisc_path=scratch, frequency_groups=FREQUENCY_GROUPS_FALLBACK,
                                           **ADAPTIVE_SWEEP_FALLBACK)
        fallbacks.append({
            "id": "adaptive_sweep_settings",
            "deck": {"adaptive_sweep": True},
            "used": dict(ADAPTIVE_SWEEP_FALLBACK),
            "reason": "The deck does not define the sampler; EMerge's defaults are used.",
        })
        sweep_method = "run_adaptive_sweep, AAA rational model evaluated on the deck grid (model_S)"
    else:
        data = model.mw.run_sweep(harddisc_path=scratch, frequency_groups=FREQUENCY_GROUPS_FALLBACK)
        sweep_method = "run_sweep, every deck grid point solved"
    timings["sweep_s"] = time.perf_counter() - stage_started

    entries = list(data.scalar.iter())
    solved = sorted(((float(entry.freq), complex(entry.S(1, 1))) for entry in entries), key=lambda item: item[0])
    solved_hz = [item[0] for item in solved]
    solved_s11 = [item[1] for item in solved]
    if run["adaptive_sweep"]:
        s11_grid = [complex(v) for v in np.asarray(data.scalar.grid.model_S(1, 1, np.asarray(grid_hz))).ravel()]
        # The model must reproduce the solved samples (they are its support points).
        at_samples = np.asarray(data.scalar.grid.model_S(1, 1, np.asarray(solved_hz))).ravel()
        model_error = float(np.max(np.abs(at_samples - np.asarray(solved_s11))))
    else:
        if len(solved_hz) != f_points or max(abs(a - b) for a, b in zip(solved_hz, grid_hz)) > 1.0:
            raise RuntimeError("the solved frequencies are not the deck grid")
        s11_grid = solved_s11
        model_error = 0.0
    if len(s11_grid) != f_points:
        raise RuntimeError(f"the sweep returned {len(s11_grid)} points, expected {f_points}")
    resonance = find_f0(grid_hz, s11_grid)
    f0 = float(resonance["f0_hz"])
    print(f"[rf3d_patch_2g4_emerge] {len(solved_hz)} frequencies solved; f0 = {f0:.6e} Hz, "
          f"S11 min = {resonance['s11_min_db']:.3f} dB", flush=True)

    reports: list[dict[str, Any]] = []
    for sim_entry in data.sim.iterate():
        for report in getattr(sim_entry, "reports", None) or []:
            reports.append({
                "ndof": int(report.ndof), "ndof_solve": int(report.ndof_solve),
                "nnz": int(report.nnz), "nnz_solve": int(report.nnz_solve),
                "solver": str(report.solver), "simtime_s": float(report.simtime),
                "exit_code": int(report.exit_code),
            })
    if reports:
        mesh_facts.update({"dof": reports[0]["ndof"], "dof_solved": reports[0]["ndof_solve"],
                           "matrix_nnz_solved": reports[0]["nnz_solve"], "linear_solver": reports[0]["solver"]})

    # ---- one solve at f0, then the far field -------------------------------------
    guard.stage = "solve_f0"
    stage_started = time.perf_counter()
    count_before = len(entries)
    model.mw.set_frequency([f0])
    data = model.mw.run_sweep(harddisc_path=scratch, frequency_groups=FREQUENCY_GROUPS_FALLBACK)
    timings["f0_solve_s"] = time.perf_counter() - stage_started
    new_entries = list(data.scalar.iter())[count_before:]
    if len(new_entries) != 1 or abs(float(new_entries[0].freq) - f0) > 1e-3:
        raise RuntimeError("the solve at f0 did not add exactly one data entry at f0")
    s11_f0 = complex(new_entries[0].S(1, 1))
    field = data.field.find(freq=f0)
    if abs(float(field.freq) - f0) > 1e-3:
        raise RuntimeError(f"field data at {field.freq} Hz, expected f0 = {f0} Hz")

    guard.stage = "farfield"
    stage_started = time.perf_counter()
    grid = PATTERN_GRID_FALLBACK
    n_theta, n_phi = int(grid["theta_count"]), int(grid["phi_count"])
    theta = np.deg2rad(grid["theta_start_deg"] + grid["theta_step_deg"] * np.arange(n_theta))
    phi = np.deg2rad(grid["phi_start_deg"] + grid["phi_step_deg"] * np.arange(n_phi))
    probe_center = tuple(0.5 * (l + h) for l, h in zip(probe_lo, probe_hi))
    far = field.farfield_3d(FaceSelection(probe_tags), theta, phi, origin=probe_center)
    timings["farfield_s"] = time.perf_counter() - stage_started
    fallbacks.append({
        "id": "pattern_grid", "deck": {"nf2ff_3d_pattern": deck["post"]["nf2ff_3d_pattern"]},
        "used": dict(grid), "reason": "The deck does not define the angular sampling of the pattern.",
    })
    e_far = np.asarray(far._E)
    if e_far.shape != (3, n_theta, n_phi):
        raise RuntimeError(f"far field has shape {e_far.shape}, expected {(3, n_theta, n_phi)}")
    intensity = np.sum(np.abs(e_far) ** 2, axis=0) / (2.0 * eta0)  # W/sr, E normalised to 1 m
    p_inc = float(far.Pinc)
    p_rad = float(far.Ptot)
    p_acc = p_inc * (1.0 - abs(s11_f0) ** 2)
    if not (p_inc > 0.0 and p_acc > 0.0 and p_rad > 0.0):
        raise RuntimeError(f"non-positive power: incident {p_inc}, accepted {p_acc}, radiated {p_rad}")

    def to_db(linear: Any) -> Any:
        return 10.0 * np.log10(np.maximum(linear, GAIN_LINEAR_FLOOR))

    gain_db = to_db(4.0 * math.pi * intensity / p_acc)
    realized_db = to_db(4.0 * math.pi * intensity / p_inc)
    directivity_db = to_db(4.0 * math.pi * intensity / p_rad)
    peak = np.unravel_index(int(np.argmax(gain_db)), gain_db.shape)
    # Cross-check: the pattern integrated over the sphere against the surface flux.
    # Trapezoid in phi (phi 0 and 360 deg are both in the grid).
    # Each theta sample stands for the band between the midpoints to its neighbours;
    # its weight is the exact integral of sin(theta) over that band.
    band_edges = np.concatenate(([theta[0]], 0.5 * (theta[1:] + theta[:-1]), [theta[-1]]))
    weights_theta = np.cos(band_edges[:-1]) - np.cos(band_edges[1:])
    phi_span = float(phi[-1] - phi[0])
    weights_phi = np.gradient(phi)
    weights_phi[0] = weights_phi[-1] = 0.5 * (phi[1] - phi[0])
    p_rad_pattern = float(np.sum(intensity * weights_theta[:, None] * weights_phi[None, :]))
    full_sphere = abs(phi_span - 2.0 * math.pi) < 1e-9 and abs(theta[-1] - math.pi) < 1e-9 and theta[0] == 0.0

    guard.sample()
    guard.stop()
    timings["total_s"] = time.perf_counter() - started
    result = dict(context)
    result.update({
        "status": "completed",
        "constants": {"c0_m_s": c0, "eta0_ohm": eta0},
        "geometry": {
            "domain_volume": domain_name, "domain_min_m": domain_lo, "domain_max_m": domain_hi,
            "outer_faces": outer_report,
            "nf2ff_box": {"name": probe_name, "min_m": probe_lo, "max_m": probe_hi, "faces": probe_report},
        },
        "port": {
            "name": port_name, "emerge_bc": "LumpedPort", "port_number": 1, "face_tags": port_tags,
            "min_m": port_lo, "max_m": port_hi, "area_m2": port_area,
            "width_m": port_width, "height_m": port_height, "voltage_direction": direction,
            "z0_ohm": port_z0, "power_w": PORT_POWER_FALLBACK_W,
            "sheet_impedance_ohm_per_square": float(np.real(lumped.surfZ)),
        },
        "mesh": mesh_facts,
        "sweep": {
            "method": sweep_method, "adaptive_sweep": bool(run["adaptive_sweep"]),
            "freqs_hz": grid_hz,
            "s11_re": [value.real for value in s11_grid], "s11_im": [value.imag for value in s11_grid],
            "solved_freqs_hz": solved_hz,
            "solved_s11_re": [value.real for value in solved_s11],
            "solved_s11_im": [value.imag for value in solved_s11],
            "model_max_abs_error_at_solved_samples": model_error,
            "solver_reports": reports,
        },
        "resonance": resonance,
        "farfield": {
            "freq_hz": f0, "surface": probe_name, "origin_m": list(probe_center),
            "s11_at_f0_re": s11_f0.real, "s11_at_f0_im": s11_f0.imag,
            "s11_at_f0_db": 20.0 * math.log10(abs(s11_f0)),
            "p_incident_w": p_inc, "p_accepted_w": p_acc, "p_radiated_w": p_rad,
            "p_radiated_from_pattern_w": p_rad_pattern if full_sphere else None,
            "radiation_efficiency": p_rad / p_acc,
            "total_efficiency": p_rad / p_inc,
            "theta_rad": [float(v) for v in theta], "phi_rad": [float(v) for v in phi],
            "gain_dbi": [[float(v) for v in row] for row in gain_db],
            "peak_gain_dbi": float(np.max(gain_db)),
            "peak_realized_gain_dbi": float(np.max(realized_db)),
            "peak_directivity_dbi": float(np.max(directivity_db)),
            "peak_theta_rad": float(theta[peak[0]]), "peak_phi_rad": float(phi[peak[1]]),
            "gain_floor_dbi": 10.0 * math.log10(GAIN_LINEAR_FLOOR),
        },
        "surface_mesh_preview": preview,
        "fallbacks": fallbacks,
        "timings_s": timings,
        "memory": guard.summary(),
    })
    _write_json(out_path, result)
    print(f"[rf3d_patch_2g4_emerge] done: f0 = {f0:.6e} Hz, peak gain = {result['farfield']['peak_gain_dbi']:.3f} dBi, "
          f"efficiency = {p_rad / p_acc:.4f}, peak RSS = {guard.peak_rss_mb:.0f} MB", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--deck", required=True, type=Path)
    parser.add_argument("--mesh-level", required=True)
    parser.add_argument("--workdir", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--mesh-only", action="store_true",
                        help="build the geometry and the mesh, write the mesh counts, do not solve")
    args = parser.parse_args(argv)
    return solve_case(args.deck.resolve(), args.mesh_level, args.workdir.resolve(), args.out.resolve(),
                      mesh_only=args.mesh_only)


if __name__ == "__main__":
    raise SystemExit(main())
