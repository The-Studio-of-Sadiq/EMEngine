"""Reference case ``rf3d_patch_2g4``, engine openEMS: benchmark deck 03 solved by FDTD.

This module runs in the kernel interpreter and never imports openEMS or CSXCAD.
For every selected deck mesh level it launches the solver-side script
``tools/reference/solver_scripts/rf3d_patch_2g4_openems.py`` with the pinned
openEMS runtime (``runtimes/openems/venv``), reads the script's plain JSON raw
result, builds the contract payloads and computes the deck's measured quantities.

Mesh levels and run time
------------------------
The levels are run from the coarsest to the finest, one solver launch per level,
each with the per-launch time limit ``SOLVE_TIMEOUT_S`` (``--timeout-s`` replaces
it). The limit is set so that the deck's reporting level ``finer_2`` runs on the
recording host; it only stops a run that has gone wrong. FDTD time grows with
cells times timesteps, so before a level that follows a completed one is solved,
its mesh and timestep are built (``--setup-only``, a few seconds) and its FDTD
time is estimated from the speed and the simulated time measured on the
completed level; the estimate is recorded with the level. A level whose estimate
is above the limit is not solved; a level that runs into the limit is stopped.
Both are recorded under ``mesh_levels_not_completed`` with the mesh size and the
estimate, and levels after them are only set up. The reported level is the
finest level that completed; ``run.json`` says so
(``reported_level_is_deck_reported_level``).

The EMerge sub-run of the same case is the independent module
``rf3d_patch_2g4__emerge.py``. The cross-solver quantities (``f0_parity_rel_diff``,
``peak_gain_parity_diff_db``) are not computed here: ``generate.py`` rebuilds the
case summary ``fixtures/reference/rf3d_patch_2g4/run.json`` from the sub-runs on
disk and evaluates those deck rules there; while one engine is missing they are
``not_evaluated`` with the other engine's quantity listed under ``missing``.

Physics of the set-up (details and all fallback constants: the solver script)
-----------------------------------------------------------------------------
- Substrate box with the deck ``eps_r``; ``tan_d`` as a conductivity at the
  sweep centre. Ground plane and notched patch with feed line as zero-thickness
  PEC sheets, built from the deck's boolean tree.
- Port: openEMS lumped port (50 ohm resistor in parallel with a soft E-field
  source along +z between ground plane and feed line, over the feed-line width)
  at the substrate edge, moved in y to the nearest mesh plane.
- PML with the deck's layer count, appended outside ``air_box``.
- Gaussian pulse over the deck sweep, run until the deck's ``end_criteria_db``.

Quantities extracted
--------------------
- ``S11 = uf_ref / uf_inc`` of the lumped port, reference impedance = the port's
  ``z0_target_ohm``, at the deck's sweep points (DFT of the port voltage and
  current time series).
- ``f0_openems_hz``: discrete minimum of ``20*log10|S11|`` plus 3-point parabolic
  interpolation in dB, computed here from the stored S-parameter payload.
- ``gain_dbi``: IEEE gain ``D(theta, phi) * Prad / P_accepted`` at ``f0`` (no
  mismatch loss), from the openEMS NF2FF transform; ``efficiency`` is the
  radiation efficiency ``Prad / P_accepted``. The realized gain (relative to the
  incident power) is recorded per level for information.
"""

from __future__ import annotations

import json
import math
from typing import Any, Final, Mapping, Optional, Sequence

CASE_ID: Final[str] = "rf3d_patch_2g4"
ENGINE: Final[str] = "openems"
DECK_FILE: Final[str] = "03_patch.json"

# Pinned runtime (installed 2026-12-14): openEMS 0.37.0 + CSXCAD 0.7.0 from the
# official GitHub release zip. The three DLLs that do the work are hashed before
# the first launch and must equal the pinned values below (the hashes of the
# files installed from that zip). The zip is kept in runtimes/_downloads/; when
# it is on disk its checksum is compared with the pinned one as well.
OPENEMS_PYTHON: Final[str] = "runtimes/openems/venv/Scripts/python.exe"
OPENEMS_DLL_DIR: Final[str] = "runtimes/openems/openEMS"
OPENEMS_RELEASE_ZIP: Final[str] = "runtimes/_downloads/openEMS_x64_v0.37.0_msvc.zip"
OPENEMS_RELEASE_ZIP_SHA256: Final[str] = "e4f14fd6e9be7d0c1fd9c244768c21c1c2b62b8aa81f08253ebf6e06040cda5a"
OPENEMS_BINARY_SHA256: Final[dict[str, str]] = {
    "openEMS.dll": "ccb8cb6c649cffb403f6f9cfdc9b0817a9c7cea9576daff9d64c8b0fddc99bd2",
    "CSXCAD.dll": "1fe4f22605ea634095542625a378905765ae4c0b74b81acadf9cc9bc3e1bf591",
    "nf2ff.dll": "5960adced1286c312fc9e4304d1b1d3c0ca74c9abe6a0beae2ea16baaeaca015",
}
OPENEMS_HASHED_BINARIES: Final[tuple[str, ...]] = tuple(OPENEMS_BINARY_SHA256)
SOLVER_SCRIPT_NAME: Final[str] = "rf3d_patch_2g4_openems.py"

# The deck's convergence rule compares finer_1 and finer_2.
DEFAULT_LEVELS: Final[tuple[str, ...]] = ("finer_1", "finer_2")
# Per-launch time limit: 6 hours. It is a guard against a run that has gone
# wrong, NOT a budget that decides which mesh level is reported: the deck's
# reporting level finer_2 must run under it. The patch is a high-Q resonator:
# the deck's -50 dB end criterion needs about 23 ns of simulated time (measured
# at finer_1). On the recording host (4 cores, 8 logical CPUs) that is about 17
# to 20 minutes for finer_1 and was estimated at 53 to 66 minutes for finer_2;
# the wall times of the recorded run are in run.json. An earlier revision used a
# 40-minute limit here, which left finer_2 unsolved although nothing in the host
# prevented it (review of 2026-12-14, finding 0). ``--timeout-s`` replaces the
# limit for one invocation.
SOLVE_TIMEOUT_S: Final[float] = 21600.0
SETUP_ONLY_TIMEOUT_S: Final[float] = 600.0

# Dmax reported by openEMS nf2ff and the directivity recomputed from its own
# far-field magnitude and Prad must agree (same data, two code paths).
DMAX_CROSS_CHECK_REL: Final[float] = 1.0e-3


# --------------------------------------------------------------------------
# Payloads -> the deck's measured quantities
# --------------------------------------------------------------------------


def compute_f0_from_sparam(sparam: Any) -> tuple[float, int, float]:
    """Deck 03 method for ``f0``: return ``(f0_hz, discrete_index, s11_db_at_discrete_minimum)``.

    Discrete minimum of ``20*log10(|S11(f)|)`` over the sweep points, then 3-point
    parabolic interpolation in dB. If the minimum is the first or last sweep
    point (no resonance inside the sweep) the discrete point is returned.
    """
    freqs = [float(f) for f in sparam.freqs_hz]
    s11_db = [
        20.0 * math.log10(max(math.hypot(sparam.s_re[i][0][0], sparam.s_im[i][0][0]), 1.0e-30))
        for i in range(len(freqs))
    ]
    idx = min(range(len(s11_db)), key=s11_db.__getitem__)
    if 0 < idx < len(freqs) - 1:
        ym, y0, yp = s11_db[idx - 1], s11_db[idx], s11_db[idx + 1]
        denom = 2.0 * (ym - 2.0 * y0 + yp)
        if denom > 0.0:
            return freqs[idx] + (ym - yp) / denom * (freqs[idx + 1] - freqs[idx]), idx, y0
    return freqs[idx], idx, s11_db[idx]


def measure(sparam: Any, radiation: Any) -> dict[str, float]:
    """This engine's deck quantities from the stored payloads (only the openEMS ids)."""
    f0_hz, _, _ = compute_f0_from_sparam(sparam)
    # "Query radiation payload at f0_openems_hz": the far field was transformed at
    # the f0 the solver script found with the same method on unrounded S11.
    if abs(float(radiation.freq_hz) - f0_hz) > 1.0e-6 * f0_hz:
        raise ValueError(f"radiation payload freq_hz {radiation.freq_hz} is not the f0 of the S11 payload {f0_hz}")
    return {
        "f0_openems_hz": f0_hz,
        "peak_gain_openems_dbi": float(radiation.peak_gain_dbi),
    }


def payloads_from_raw(lib: Any, raw: Mapping[str, Any], *, run: Mapping[str, Any], z0: float) -> tuple[Any, Any]:
    """Build ``(sparam, radiation)`` payload models from one ``raw/<level>/raw_result.json``.

    Pure function of the stored raw result and the deck run: ``run_case`` writes
    what this returns, and ``tests/python/fixtures/test_reference.py`` calls it
    again on the stored raw file and compares the bytes of ``outputs/``.
    """
    if [float(v) for v in raw["freqs_hz"]][0] != float(run["f_start_hz"]) \
            or len(raw["freqs_hz"]) != int(run["f_points"]) or float(raw["z0_ohm"]) != z0:
        raise RuntimeError("the raw result does not hold the deck sweep and port impedance")
    sparam = lib.validate_payload("sparam", {
        "freqs_hz": raw["freqs_hz"], "n_ports": 1, "z0_ohm": [z0],
        "s_re": [[[float(v)]] for v in raw["s11_re"]],
        "s_im": [[[float(v)]] for v in raw["s11_im"]],
    })
    gain_dbi = [[float(v) for v in row] for row in raw["gain_dbi"]]
    radiation = lib.validate_payload("radiation", {
        "freq_hz": float(raw["f0_hz"]),
        "theta_rad": [math.radians(float(t)) for t in raw["theta_deg"]],
        "phi_rad": [math.radians(float(p)) for p in raw["phi_deg"]],
        "gain_dbi": gain_dbi,
        "peak_gain_dbi": max(max(row) for row in gain_dbi),
        "efficiency": float(raw["radiation_efficiency"]),
    })
    return sparam, radiation


def touchstone_comments(*, solver_version: str, level: str, deck_file: str, deck_hash: str) -> list[str]:
    """Comment lines of ``outputs/sparam.s1p``."""
    return [
        f"EMEngine reference fixture {CASE_ID}: {solver_version}, mesh level {level}",
        f"deck {deck_file} deck_hash {deck_hash}",
        "S11 = uf_ref / uf_inc of the openEMS lumped port, reference impedance = port z0_target_ohm",
    ]


GLB_EXTRAS: Final[dict[str, str]] = {"case_id": CASE_ID, "provenance": "reference", "units": "m", "up_axis": "Z"}


def pattern_power(raw: Mapping[str, Any], eta0_ohm: float) -> float:
    """Radiated power from the far-field samples: integral of ``|E|^2 / (2*eta0) * r^2`` over the sphere.

    Trapezoidal rule on the uniform theta grid (0..180 deg) and the periodic phi
    grid (first sample repeated at 360 deg). openEMS computes its ``Prad`` from
    the near field on the NF2FF box, so the ratio of the two is a consistency
    check of the transform at this mesh level.
    """
    theta = [math.radians(float(v)) for v in raw["theta_deg"]]
    phi = [math.radians(float(v)) for v in raw["phi_deg"]]
    if abs(theta[0]) > 1e-9 or abs(theta[-1] - math.pi) > 1e-9 or abs(phi[-1] - phi[0] - 2.0 * math.pi) > 1e-9:
        raise ValueError("the far-field grid does not cover the full sphere")
    d_theta = theta[1] - theta[0]
    d_phi = phi[1] - phi[0]
    radius = float(raw["nf2ff_radius_m"])
    total = 0.0
    for i, row in enumerate(raw["e_norm_v_m"]):
        weight = (0.5 if i in (0, len(theta) - 1) else 1.0) * d_theta * math.sin(theta[i])
        total += weight * d_phi * sum(float(v) ** 2 for v in row[:-1])
    return total * radius**2 / (2.0 * eta0_ohm)


def _sci(value: float) -> str:
    """A number too small for the 12 decimals of canonical JSON, as text with 10 significant digits."""
    return format(float(value), ".9e")


# --------------------------------------------------------------------------
# mesh.glb: the FDTD grid and the metal sheets
# --------------------------------------------------------------------------


def _rect_sheet_primitive(name: str, rects: Sequence[Sequence[float]], z_m: float,
                          extras: Mapping[str, Any]) -> dict[str, Any]:
    positions: list[tuple[float, float, float]] = []
    indices: list[int] = []
    for x0, y0, x1, y1 in rects:
        base = len(positions)
        positions.extend([(float(x0), float(y0), float(z_m)), (float(x1), float(y0), float(z_m)),
                          (float(x1), float(y1), float(z_m)), (float(x0), float(y1), float(z_m))])
        indices.extend([base, base + 1, base + 2, base, base + 2, base + 3])
    return {"name": name, "mode": "triangles", "positions": positions, "indices": indices,
            "extras": dict(extras)}


def _grid_lines_primitive(name: str, xs: Sequence[float], ys: Sequence[float], zs: Sequence[float],
                          plane_z: float, plane_y: float, extras: Mapping[str, Any]) -> dict[str, Any]:
    """Mesh lines of the rectilinear FDTD grid on two cut planes: z = ``plane_z`` and y = ``plane_y``."""
    positions: list[tuple[float, float, float]] = []
    indices: list[int] = []

    def add_line(p0: tuple[float, float, float], p1: tuple[float, float, float]) -> None:
        base = len(positions)
        positions.extend((p0, p1))
        indices.extend((base, base + 1))

    x0, x1, y0, y1, z0, z1 = float(xs[0]), float(xs[-1]), float(ys[0]), float(ys[-1]), float(zs[0]), float(zs[-1])
    for x in xs:
        add_line((float(x), y0, plane_z), (float(x), y1, plane_z))
        add_line((float(x), plane_y, z0), (float(x), plane_y, z1))
    for y in ys:
        add_line((x0, float(y), plane_z), (x1, float(y), plane_z))
    for z in zs:
        add_line((x0, plane_y, float(z)), (x1, plane_y, float(z)))
    return {"name": name, "mode": "lines", "positions": positions, "indices": indices, "extras": dict(extras)}


def build_glb_primitives(raw: Mapping[str, Any], mesh_level: str) -> list[dict[str, Any]]:
    mesh, geom = raw["mesh"], raw["geometry"]
    return [
        _grid_lines_primitive(
            "fdtd_grid", mesh["x_lines_m"], mesh["y_lines_m"], mesh["z_lines_m"],
            plane_z=float(geom["patch_z_m"]), plane_y=0.0,
            extras={"kind": "rectilinear_grid_cut_planes", "mesh_level": mesh_level,
                    "planes": "z = patch plane, y = 0", "line_counts": mesh["line_counts"],
                    "cell_count": mesh["cell_count"], "pml_layers_per_side": mesh["pml_layers"]},
        ),
        _rect_sheet_primitive("ground_plane", geom["ground_plane_rects_m"], geom["ground_plane_z_m"],
                              extras={"kind": "pec_sheet", "material": "pec", "mesh_level": mesh_level}),
        _rect_sheet_primitive("patch_conductor", geom["patch_rects_m"], geom["patch_z_m"],
                              extras={"kind": "pec_sheet", "material": "pec", "mesh_level": mesh_level}),
    ]


# --------------------------------------------------------------------------
# The case
# --------------------------------------------------------------------------


def run_case(ctx: Any) -> None:
    """Run deck 03 with openEMS at the selected mesh levels and write the run directory."""
    lib = ctx.lib
    deck = ctx.deck
    run = ctx.deck_run()
    if run["analysis_type"] != "time_domain_broadband":
        raise ValueError(f"unsupported analysis_type {run['analysis_type']!r}")
    (port_name,) = run["port_refs"]
    port = lib.deck_named(deck, "ports", port_name)
    z0 = float(port["z0_target_ohm"])
    eta0 = float(deck["constants"]["eta0_ohm"])

    python_exe = ctx.repo_root / OPENEMS_PYTHON
    solver_script = lib.SOLVER_SCRIPTS_DIR / SOLVER_SCRIPT_NAME
    dll_dir = ctx.repo_root / OPENEMS_DLL_DIR
    for path in (python_exe, solver_script, *(dll_dir / name for name in OPENEMS_HASHED_BINARIES)):
        if not path.is_file():
            raise FileNotFoundError(f"openEMS runtime file not found: {path}")
    binary_hashes = lib.check_pinned_sha256(
        {name: dll_dir / name for name in OPENEMS_HASHED_BINARIES}, OPENEMS_BINARY_SHA256,
        what="openEMS runtime binaries")
    release_zip = lib.check_archive_sha256(
        ctx.repo_root / OPENEMS_RELEASE_ZIP, OPENEMS_RELEASE_ZIP_SHA256, what="openEMS release zip")

    progress = ctx.progress(run["run_id"])
    level_entries = ctx.select_levels(run, DEFAULT_LEVELS)
    levels: dict[str, dict[str, Any]] = {}
    payloads: dict[str, tuple[Any, Any, dict[str, Any]]] = {}
    dropped_raw: list[str] = []
    versions: dict[str, Any] = {}
    not_completed: dict[str, dict[str, Any]] = {}
    time_limit_s = float(ctx.timeout_s) if ctx.timeout_s is not None else SOLVE_TIMEOUT_S
    # Speed basis for the estimate of the next level: the last level that completed.
    basis: Optional[dict[str, Any]] = None

    def launch(level: str, raw_dir: Any, *, setup_only: bool) -> Any:
        name = "setup_result.json" if setup_only else "raw_result.json"
        cmd = [python_exe, solver_script, "--deck", ctx.repo_root / ctx.deck_file, "--mesh-level", level,
               "--workdir", ctx.work_dir / level / ("setup" if setup_only else "run"), "--out", raw_dir / name]
        if setup_only:
            cmd.append("--setup-only")
        return ctx.run_solver(
            cmd, cwd=ctx.work_dir, check=False,
            timeout_s=SETUP_ONLY_TIMEOUT_S if setup_only else SOLVE_TIMEOUT_S,
            log_path=raw_dir / ("setup.log" if setup_only else "solver.log"),
        )

    def kept_files(raw_dir: Any) -> list[Any]:
        return sorted(path for path in raw_dir.iterdir() if path.is_file())

    for step, level_entry in enumerate(level_entries):
        level = level_entry["level"]
        settings = level_entry["mesh_settings"]
        stage_span = 0.9 / len(level_entries)

        raw_dir = ctx.run_dir / "raw" / level
        raw_dir.mkdir(parents=True, exist_ok=True)
        raw_json_path = raw_dir / "raw_result.json"
        log_path = raw_dir / "solver.log"

        # ---- Levels after the first: set up, estimate, decide ----------------
        reason: Optional[str] = None
        setup_record: dict[str, Any] = {}
        if basis is not None or not_completed:
            progress.stage("mesh", "started", message=f"openEMS set-up only, mesh level {level}",
                           progress=round(step * stage_span, 6))
            setup_run = launch(level, raw_dir, setup_only=True)
            setup_path = raw_dir / "setup_result.json"
            if setup_run.timed_out or setup_run.exit_code != 0 or not setup_path.is_file():
                raise RuntimeError(
                    f"openEMS set-up of mesh level {level} failed (exit code {setup_run.exit_code}); "
                    f"see {raw_dir / 'setup.log'}")
            setup = json.loads(setup_path.read_text(encoding="utf-8"))
            cells, timestep_s = int(setup["mesh"]["cell_count"]), float(setup["mesh"]["timestep_s"])
            setup_record = {
                "mesh": {
                    **{key: value for key, value in setup["mesh"].items()
                       if key not in ("x_lines_m", "y_lines_m", "z_lines_m", "timestep_s")},
                    "timestep_ps": timestep_s * 1.0e12,
                },
                "setup_command_line": setup_run.command_display,
                "setup_wall_time_s": setup_run.wall_time_s,
                "setup_peak_rss_mb": setup_run.peak_rss_mb,
            }
            progress.metric("cell_count", cells, unit="cells", step=step)
            progress.stage("mesh", "completed", message=f"{cells} cells, timestep {timestep_s * 1e12:.4f} ps",
                           progress=round((step + 0.05) * stage_span, 6))
            if basis is not None:
                # Same pulse and end criterion, so about the same simulated time; the
                # number of timesteps scales with 1 / timestep and the cost of one
                # timestep with the number of cells.
                timesteps = math.ceil(basis["simulated_time_s"] / timestep_s)
                estimate_s = timesteps * cells / basis["cell_steps_per_s"]
                setup_record["estimate"] = {
                    "basis_level": basis["level"],
                    "basis_cell_timesteps_per_s": basis["cell_steps_per_s"],
                    "basis_simulated_time_ns": basis["simulated_time_s"] * 1.0e9,
                    "estimated_timesteps": timesteps,
                    "estimated_fdtd_wall_time_s": estimate_s,
                    "time_limit_s": time_limit_s,
                    "method": "ceil(basis simulated time / timestep) * cells / (basis cells * basis timesteps "
                              "/ basis FDTD wall time)",
                }
                progress.metric("estimated_fdtd_wall_time_s", estimate_s, unit="s", step=step)
                if estimate_s > time_limit_s:
                    reason = (
                        f"not solved: the estimated FDTD time of {estimate_s:.0f} s ({cells} cells, about "
                        f"{timesteps} timesteps, at the {basis['cell_steps_per_s'] / 1e6:.1f} million cell-timesteps "
                        f"per second measured at {basis['level']}) is above the per-launch time limit of "
                        f"{time_limit_s:.0f} s (a time limit of the run, not a limit of the host)")
            if reason is None and not_completed:
                reason = "not solved: a coarser level did not complete; set up only to record its size"

        if reason is None:
            progress.stage("solve", "started", message=f"openEMS FDTD, mesh level {level}",
                           progress=round((step + 0.05) * stage_span, 6))
            solved = launch(level, raw_dir, setup_only=False)
            if solved.timed_out:
                reason = (f"stopped at the per-launch time limit ({solved.wall_time_s:.0f} s) before the "
                          "solver script had finished (the launch was ended; it left no result)")
                setup_record.update({
                    "command_line": solved.command_display, "exit_code": solved.exit_code,
                    "timed_out": True, "wall_time_s": solved.wall_time_s,
                    "peak_rss_mb": solved.peak_rss_mb, "peak_commit_mb": solved.peak_commit_mb,
                })
            elif solved.exit_code != 0 or not raw_json_path.is_file():
                # Anything else is a defect of the set-up, not a resource limit: fail the run.
                raise RuntimeError(
                    f"openEMS mesh level {level}: exit code {solved.exit_code}; see {log_path}")

        if reason is not None:
            files = kept_files(raw_dir)
            for path in files:
                progress.artifact("log" if path.suffix == ".log" else "other", ctx.rel(path),
                                  sha256=lib.sha256_file(path), size_bytes=path.stat().st_size)
            not_completed[level] = {"reason": reason, "mesh_settings": settings, **setup_record,
                                    "raw_files": [ctx.rel(path) for path in files]}
            progress.stage("solve", "completed", message=f"mesh level {level}: {reason}",
                           progress=round((step + 1) * stage_span, 6))
            continue

        raw_bytes = raw_json_path.read_bytes()
        raw = json.loads(raw_bytes.decode("utf-8"))
        if raw["case_id"] != CASE_ID or raw["mesh_level"] != level:
            raise RuntimeError("the raw result does not belong to this case and mesh level")
        sim, mesh = raw["simulation"], raw["mesh"]
        if sim["timesteps_run"] and sim["simulated_time_s"] and raw["wall_times_s"]["fdtd_run"] > 0.0:
            basis = {
                "level": level,
                "simulated_time_s": float(sim["simulated_time_s"]),
                "cell_steps_per_s": mesh["cell_count"] * sim["timesteps_run"] / raw["wall_times_s"]["fdtd_run"],
            }

        versions = raw["solver_version"]
        if not versions.get("banner_openems_version"):
            raise RuntimeError("openEMS did not print its version banner")

        progress.metric("cell_count", mesh["cell_count"], unit="cells", step=step)
        if sim["timesteps_run"] is not None:
            progress.metric("timesteps", sim["timesteps_run"], unit="steps", step=step)
        if sim["last_progress_energy_decay_db"] is not None:
            progress.metric("energy_decay_db", sim["last_progress_energy_decay_db"], unit="dB", step=step)
        progress.metric("wall_time_s", solved.wall_time_s, unit="s", step=step)
        if solved.peak_rss_mb is not None:
            progress.metric("ram_mb", solved.peak_rss_mb, unit="MB", step=step)
        raw_files = []
        for path in kept_files(raw_dir):
            progress.artifact("log" if path.suffix == ".log" else "other", ctx.rel(path),
                              sha256=lib.sha256_file(path), size_bytes=path.stat().st_size)
            raw_files.append(ctx.rel(path))
        progress.stage("solve", "completed",
                       message=f"exit code {solved.exit_code}, {sim['timesteps_run']} timesteps, "
                               f"end criterion reached: {sim['end_criteria_reached']}",
                       progress=round((step + 0.9) * stage_span, 6))

        sparam, radiation = payloads_from_raw(lib, raw, run=run, z0=z0)
        # Measure on what a consumer reads back: the canonical (12-decimal) form.
        stored_sparam = lib.validate_payload("sparam", lib.serialize.loads(lib.serialize.canonical_bytes(sparam)))
        stored_radiation = lib.validate_payload(
            "radiation", lib.serialize.loads(lib.serialize.canonical_bytes(radiation)))
        measured = measure(stored_sparam, stored_radiation)
        f0_hz, f0_index, s11_min_db = compute_f0_from_sparam(stored_sparam)
        progress.metric("f0_openems_hz", measured["f0_openems_hz"], unit="Hz", step=step)
        progress.metric("peak_gain_openems_dbi", measured["peak_gain_openems_dbi"], unit="dBi", step=step)

        dmax_rel_diff = abs(raw["dmax_from_field_linear"] - raw["dmax_linear"]) / raw["dmax_linear"]
        pattern_over_prad = pattern_power(raw, eta0) / float(raw["prad_w"])
        if dmax_rel_diff > DMAX_CROSS_CHECK_REL:
            raise RuntimeError(
                f"openEMS Dmax {raw['dmax_linear']} differs from the directivity of its own far field "
                f"{raw['dmax_from_field_linear']} (level {level})")

        payloads[level] = (sparam, radiation, raw)
        dropped_raw.extend(
            f"{level}: {item['name']} ({item['size_bytes']} bytes) - openEMS work file, not kept"
            for item in raw["work_files"]
        )
        levels[level] = {
            "mesh_settings": settings,
            "mesh": {
                **{key: value for key, value in mesh.items()
                   if key not in ("x_lines_m", "y_lines_m", "z_lines_m", "timestep_s")},
                "timestep_ps": mesh["timestep_s"] * 1.0e12,
            },
            "command_line": solved.command_display,
            "exit_code": solved.exit_code,
            "wall_time_s": solved.wall_time_s,
            "peak_rss_mb": solved.peak_rss_mb,
            "peak_commit_mb": solved.peak_commit_mb,
            "measured_quantities": measured,
            "raw_files": raw_files,
            "simulation": {
                **{key: value for key, value in sim.items()
                   if key not in ("simulated_time_s", "last_progress_energy")},
                "simulated_time_ns": sim["simulated_time_s"] * 1.0e9,
            },
            "solver_wall_times_s": raw["wall_times_s"],
            "port": raw["port"],
            "nf2ff_box_snapped_to_mesh_m": raw["nf2ff_box_snapped_to_mesh_m"],
            "resonance": {
                "f0_hz": f0_hz,
                "f0_solver_script_hz": raw["f0_hz"],
                "discrete_minimum_index": f0_index,
                "discrete_minimum_hz": stored_sparam.freqs_hz[f0_index],
                "s11_db_at_discrete_minimum": s11_min_db,
                "s11_db_at_f0": raw["s11_db_at_f0"],
                "zin_re_ohm_at_discrete_minimum": raw["zin_re_ohm"][f0_index],
                "zin_im_ohm_at_discrete_minimum": raw["zin_im_ohm"][f0_index],
            },
            "far_field": {
                "freq_hz": raw["f0_hz"],
                "dmax_dbi": raw["dmax_dbi"],
                # Spectral values of the Gaussian pulse at f0 (W s^2), far below the 12
                # decimals of canonical JSON: kept as text. Only their ratios are used.
                "prad_text": _sci(raw["prad_w"]),
                "p_accepted_text": _sci(raw["p_acc_at_f0_w"]),
                "p_incident_text": _sci(raw["p_inc_at_f0_w"]),
                "radiation_efficiency": raw["radiation_efficiency"],
                "total_efficiency": raw["total_efficiency"],
                "peak_gain_dbi": raw["peak_gain_dbi"],
                "peak_realized_gain_dbi": raw["peak_realized_gain_dbi"],
                "peak_direction_deg": raw["peak_direction_deg"],
            },
            # Set-up launch and run-time estimate made before this level was solved (levels after the first).
            **{key: value for key, value in setup_record.items() if key != "mesh"},
            "cross_checks": {
                "dmax_vs_far_field_rel_diff": dmax_rel_diff,
                "dmax_vs_far_field_limit": DMAX_CROSS_CHECK_REL,
                # Recorded, not enforced: far-field pattern integral / near-field Prad of openEMS.
                "pattern_integral_over_prad": pattern_over_prad,
            },
        }

    if not levels:
        raise RuntimeError(f"no mesh level completed: {json.dumps(not_completed, default=str)}")
    completed = [entry["level"] for entry in level_entries if entry["level"] in levels]
    reported = lib.REPORTED_LEVEL if lib.REPORTED_LEVEL in levels else completed[-1]
    progress.stage("postprocess", "started", message=f"Writing payloads of mesh level {reported}", progress=0.9)
    sparam, radiation, reported_raw = payloads[reported]
    solver_version = (f"openEMS {versions['banner_openems_version']} "
                      f"(CSXCAD {versions['banner_csxcad_version']})")
    out_dir = ctx.run_dir / "outputs"
    outputs: dict[str, str] = {}
    stored_sparam, digest, size = lib.write_payload(out_dir / "sparam.json", "sparam", sparam)
    outputs["sparam"] = ctx.rel(out_dir / "sparam.json")
    progress.artifact("sparam", outputs["sparam"], sha256=digest, size_bytes=size)
    _, digest, size = lib.write_payload(out_dir / "radiation.json", "radiation", radiation)
    outputs["radiation"] = ctx.rel(out_dir / "radiation.json")
    progress.artifact("radiation", outputs["radiation"], sha256=digest, size_bytes=size)
    digest, size = lib.write_touchstone(
        out_dir / "sparam.s1p", stored_sparam,
        comments=touchstone_comments(solver_version=solver_version, level=reported,
                                     deck_file=ctx.deck_file, deck_hash=ctx.deck_hash),
    )
    outputs["touchstone"] = ctx.rel(out_dir / "sparam.s1p")
    progress.artifact("touchstone", outputs["touchstone"], sha256=digest, size_bytes=size)
    digest, size = lib.write_glb(
        ctx.run_dir / "mesh.glb", build_glb_primitives(reported_raw, reported), extras=GLB_EXTRAS,
    )
    outputs["mesh"] = "mesh.glb"
    progress.artifact("mesh", "mesh.glb", sha256=digest, size_bytes=size)
    progress.stage("postprocess", "completed", message="Payloads written", progress=1.0)

    totals = lib.run_totals(levels, not_completed)
    progress.complete("completed", 0, totals["wall_time_s"], totals["peak_rss_mb"])

    geometry = reported_raw["geometry"]
    notes = [
        "S11 is uf_ref / uf_inc of the openEMS lumped port (DFT of the port voltage and current time series at "
        f"the deck sweep points), referenced to the deck port z0_target_ohm = {z0} ohm.",
        "f0_openems_hz is computed from the stored sparam.json by the deck method (discrete |S11| dB minimum "
        "plus 3-point parabolic interpolation in dB). The far field is transformed at the f0 the solver "
        "script found with the same method before the 12-decimal rounding of the payload.",
        "gain_dbi is IEEE gain, directivity * Prad / P_accepted (no mismatch loss), from the openEMS NF2FF "
        "transform at f0; efficiency is Prad / P_accepted. The deck calls the quantity 'realized/IEEE gain'; "
        "the realized gain (relative to incident power) is in mesh_levels.<level>.far_field.",
        "PML: the deck's 8 layers are appended outside air_box (the air_box faces are the air/PML interface), "
        "because openEMS turns the outermost mesh cells into PML and the deck's NF2FF box is only 10 mm "
        "inside the air_box faces. The deck does not say on which side of the faces the PML lies.",
        "Port: the deck's lumped port is a vertical sheet at y = -0.05 m (the substrate edge). It is placed on "
        "the nearest mesh plane (mesh_levels.<level>.port.placed_at_m), because no mesh line is forced on a "
        "metal edge under the thirds rule and openEMS needs a zero-thickness port on a mesh plane.",
        "Substrate loss: tan_d is modelled as the conductivity kappa = 2*pi*f*eps0*eps_r*tan_d at the sweep "
        f"centre frequency ({geometry['substrate_kappa_s_m']:.6e} S/m).",
        "Directivity uses the radiated power openEMS integrates on the NF2FF box (near field). The integral of "
        "the far-field pattern over the sphere divided by that power is recorded per level "
        "(cross_checks.pattern_integral_over_prad); its distance from 1 measures the consistency of the "
        "near-to-far-field transform on that mesh.",
        "Repeatability: openEMS tests the end criterion only at its progress checkpoints, whose spacing depends "
        "on the measured speed, so the number of timesteps differs from run to run; repeated runs of one mesh "
        "level differ in the last digits (observed on the recording host: up to about 400 Hz in f0 and "
        "0.012 dB in peak gain).",
        "Values the deck does not define are fallback constants of the solver script, listed in "
        "details.fallbacks: Gaussian pulse bandwidth, timestep cap, mesh grading ratio, cells across the "
        "substrate, thirds-rule edge cell size, port priority, far-field angular grid, NF2FF phase centre.",
    ]
    if reported != lib.REPORTED_LEVEL:
        notes.append(
            f"The reported mesh level is {reported}, not the deck's reporting level {lib.REPORTED_LEVEL}; "
            "the pass criteria are computed on it for information only (status evaluated_below_reported_level, "
            "passed null) and the convergence check could not be made.")
    for level, entry in not_completed.items():
        notes.append(f"Mesh level {level}: {entry['reason']}.")
    for level, entry in levels.items():
        if not entry["simulation"]["end_criteria_reached"]:
            notes.append(f"Mesh level {level}: the run stopped at the timestep cap before the deck's end criterion.")

    ctx.write_run_record(
        deck_run_id=run["run_id"],
        solver_version=solver_version,
        solver_version_source="version banner printed by openEMS (WelcomeScreen) on stdout during the FDTD run",
        runtime={
            "interpreter": lib.display_path(python_exe),
            "interpreter_sha256": lib.sha256_file(python_exe),
            "solver_script": lib.display_path(solver_script),
            "solver_script_sha256": lib.sha256_file(solver_script),
            "binary_dir": lib.display_path(dll_dir),
            "binary_sha256": binary_hashes,
            "binary_sha256_pinned": dict(OPENEMS_BINARY_SHA256),
            "binary_sha256_matches_pinned": True,
            "release_zip_sha256_declared": OPENEMS_RELEASE_ZIP_SHA256,
            "release_zip_sha256_verified_at_run_time": release_zip["verified_at_run_time"],
            "release_zip_check": release_zip,
            "banner": versions["banner"],
            "python_package_versions": {
                "openEMS": versions["openems_metadata_version"],
                "CSXCAD": versions["csxcad_metadata_version"],
                "numpy": versions["numpy_version"],
                "python": versions["python_version"],
            },
        },
        levels=levels,
        reported_level=reported,
        outputs=outputs,
        notes=notes,
        dropped_raw=dropped_raw,
        extra={
            "geometry": geometry,
            "fallbacks": reported_raw["fallbacks"],
            "port": {"name": port_name, "kind": port["kind"], "z0_ohm": z0, "voltage_v": port["voltage_v"]},
            "sweep": {"f_start_hz": run["f_start_hz"], "f_stop_hz": run["f_stop_hz"], "f_points": run["f_points"]},
            "pattern_grid_deg": {"theta": [reported_raw["theta_deg"][0], reported_raw["theta_deg"][-1],
                                           len(reported_raw["theta_deg"])],
                                 "phi": [reported_raw["phi_deg"][0], reported_raw["phi_deg"][-1],
                                         len(reported_raw["phi_deg"])],
                                 "format": "[first, last, count]",
                                 "source": "fallback constant in the solver script; not in the deck"},
            "gain_definition": "IEEE gain = directivity * Prad / P_accepted",
            "levels_completed": completed,
            "time_limit": {
                "per_launch_time_limit_s": time_limit_s,
                "source": "--timeout-s" if ctx.timeout_s is not None else "SOLVE_TIMEOUT_S of the case module",
                "kind": "guard against a run that has gone wrong; a time limit of the run, not a limit of the host",
            },
        },
        levels_not_completed=not_completed,
    )
