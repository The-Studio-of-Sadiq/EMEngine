"""Reference case ``rf3d_patch_2g4``, engine EMerge: benchmark deck 03 solved by EMerge (FEM).

This module runs in the kernel interpreter and never imports a solver. It
launches ``tools/reference/solver_scripts/rf3d_patch_2g4_emerge.py`` inside the
EMerge runtime once per deck mesh level and turns that script's raw result into
the contract payloads. The physics of the set-up (geometry, port, boundary,
what is extracted and how) is documented at the top of the solver script.

Mesh levels and memory
----------------------
The levels are run from the coarsest to the finest. The solver script stops
itself on either of two conditions: (a) its own memory (the larger of working
set and private bytes) passes 80 % of the installed RAM (the plan's ceiling), or
(b) the whole machine has less than 300 MB of available memory for two seconds.
Condition (b) depends on what other programs hold at that moment, so a level
stopped by (b) is not shown to exceed the host: the recorded reason names the
condition and the measured memory. A level that is stopped that way, or that
runs into the time limit, is recorded under ``mesh_levels_not_completed``; finer
levels are then not solved, only meshed (``--mesh-only``), so that their size is
on record.

Before a level that follows a completed one is solved, it is meshed only
(``--mesh-only``; files ``mesh_only_result.json`` and ``mesh_only.log``) and the
memory of its solve is estimated: the memory the solver process held at the
completed level, scaled in proportion to the number of unknowns
(``estimate_memory_mb``). The memory of a sparse direct factorisation grows
faster than the number of unknowns, so the estimate is a low one. A level whose
estimate is above the 80 % ceiling is not solved (the guard would stop it); the
reason, the estimate and its inputs are recorded. The estimate is recorded for
the levels that are solved as well.

The reported level is the finest level that completed; ``run.json`` says so
(``reported_level_is_deck_reported_level``) and lists the other levels under
``mesh_levels_not_completed``.

Deviation from the deck
-----------------------
The deck's outer boundary is a PML; the solver script uses an absorbing boundary
condition. ``run.json`` lists this under ``details.deck_deviations`` and the case
summary repeats it; the effect on f0 and gain has not been measured.

Measured quantities (deck 03, this engine's ids only)
-----------------------------------------------------
- ``f0_emerge_hz``: discrete minimum of ``20*log10|S11|`` over the stored sweep
  and three-point parabolic interpolation in dB.
- ``peak_gain_emerge_dbi``: ``peak_gain_dbi`` of the stored radiation payload,
  which the solver script computed at its own ``f0`` (the same method applied to
  the unrounded S11). Gain is IEEE gain (relative to the accepted power).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Final, Optional

CASE_ID: Final[str] = "rf3d_patch_2g4"
ENGINE: Final[str] = "emerge"
DECK_FILE: Final[str] = "03_patch.json"

# Pinned runtime (installed 2026-12-14): EMerge 3.0.10 from PyPI with gmsh 4.15.2
# and sparta-solver 0.3.9 in a Python 3.12 virtual environment.
EMERGE_PYTHON: Final[str] = "runtimes/emerge/venv/Scripts/python.exe"
EMERGE_SITE_PACKAGES: Final[str] = "runtimes/emerge/venv/Lib/site-packages"
PINNED_VERSIONS: Final[dict[str, str]] = {
    "emerge_distribution": "3.0.10",
    "gmsh_distribution": "4.15.2",
    "sparta_solver_distribution": "0.3.9",
}
# The installed-files lists (RECORD) of the pinned distributions. A RECORD holds
# the expected hash of every installed file of its distribution, so its own
# SHA-256 pins that list of hashes, not the files on disk. Before the first
# launch (a) each RECORD is hashed and must equal the value below (taken from the
# runtime installed on 2026-12-14) and (b) every file a RECORD lists with a hash
# is re-hashed and must match (lib.check_record_files). The run record states the
# result of (a); (b) only stops the run.
DIST_RECORDS: Final[dict[str, str]] = {
    "emerge": "emerge-3.0.10.dist-info/RECORD",
    "gmsh": "gmsh-4.15.2.dist-info/RECORD",
    "sparta_solver": "sparta_solver-0.3.9.dist-info/RECORD",
}
DIST_RECORD_SHA256: Final[dict[str, str]] = {
    "emerge": "41bf740ecb0aac13ed3c6a28836db25680027ae6140742720f2ac16c50c935ac",
    "gmsh": "55a5dea422acbf6c87e2f71ee8f3f3163ae5e9b055225694d3f7fee1b57156a2",
    "sparta_solver": "92a5ee3ab157b17ee04043fe0232e506f2f1636882effefcca535728487a92cc",
}
SOLVER_SCRIPT_NAME: Final[str] = "rf3d_patch_2g4_emerge.py"
RAW_RESULT_FORMAT: Final[str] = "emengine.reference_raw.rf3d_patch_2g4_emerge/1"
EXIT_MEMORY_GUARD: Final[int] = 75  # exit code of the solver script's memory guard

DEFAULT_LEVELS: Final[tuple[str, ...]] = ("base", "finer_1", "finer_2")
SOLVE_TIMEOUT_S: Final[float] = 2400.0  # 40 minutes per level
MESH_ONLY_TIMEOUT_S: Final[float] = 600.0
# The solver script's f0 (unrounded S11) and the f0 recomputed from the stored
# 12-decimal payload must agree to this many hertz.
F0_CONSISTENCY_HZ: Final[float] = 1000.0


def f0_from_sparam(sparam: Any) -> float:
    """Deck method: discrete minimum of ``20*log10|S11|`` and 3-point parabolic interpolation in dB."""
    freqs = [float(value) for value in sparam.freqs_hz]
    level_db = [
        20.0 * math.log10(max(math.hypot(sparam.s_re[k][0][0], sparam.s_im[k][0][0]), 1.0e-300))
        for k in range(len(freqs))
    ]
    index = min(range(len(level_db)), key=level_db.__getitem__)
    if 0 < index < len(freqs) - 1:
        left, mid, right = level_db[index - 1], level_db[index], level_db[index + 1]
        curvature = left - 2.0 * mid + right
        if curvature > 0.0:
            step = 0.5 * (freqs[index + 1] - freqs[index - 1])
            return freqs[index] + 0.5 * (left - right) / curvature * step
    return freqs[index]


def measure(sparam: Any, radiation: Any) -> dict[str, float]:
    """The deck 03 quantities of this engine, from the stored payloads."""
    return {
        "f0_emerge_hz": f0_from_sparam(sparam),
        "peak_gain_emerge_dbi": float(radiation.peak_gain_dbi),
    }


def solver_version_string(versions: Any) -> str:
    """The ``solver_version`` of an EMerge run record; the WR-90 case module builds the same string."""
    return (f"EMerge {versions['emerge']} (gmsh {versions['gmsh_distribution']}, "
            f"sparta-solver {versions['sparta_solver_distribution']})")


def payloads_from_raw(lib: Any, raw: Any) -> tuple[Any, Any]:
    """Build ``(sparam, radiation)`` payload models from one ``raw/<level>/raw_result.json``.

    Pure function of the stored raw result: ``run_case`` writes what this
    returns, and ``tests/python/fixtures/test_reference.py`` calls it again on
    the stored raw file and compares the bytes of ``outputs/``.
    """
    sweep, far = raw["sweep"], raw["farfield"]
    sparam = lib.validate_payload("sparam", {
        "freqs_hz": sweep["freqs_hz"], "n_ports": 1, "z0_ohm": [raw["port"]["z0_ohm"]],
        "s_re": [[[value]] for value in sweep["s11_re"]],
        "s_im": [[[value]] for value in sweep["s11_im"]],
    })
    radiation = lib.validate_payload("radiation", {
        "freq_hz": far["freq_hz"], "theta_rad": far["theta_rad"], "phi_rad": far["phi_rad"],
        "gain_dbi": far["gain_dbi"],
        "peak_gain_dbi": max(max(row) for row in far["gain_dbi"]),
        "efficiency": far["radiation_efficiency"],
    })
    return sparam, radiation


def touchstone_comments(raw: Any, *, solver_version: str, level: str, deck_file: str, deck_hash: str) -> list[str]:
    """Comment lines of ``outputs/sparam.s1p``."""
    return [
        f"EMEngine reference fixture {CASE_ID} ({ENGINE}): {solver_version}, mesh level {level}",
        f"deck {deck_file} deck_hash {deck_hash}",
        f"S11 at the lumped port {raw['port']['name']}, reference impedance {raw['port']['z0_ohm']} ohm",
        f"sweep: {raw['sweep']['method']}; {len(raw['sweep']['solved_freqs_hz'])} frequencies solved",
    ]


GLB_EXTRAS: Final[dict[str, str]] = {
    "case_id": CASE_ID, "engine": ENGINE, "provenance": "reference", "units": "m", "up_axis": "Z",
    "content": "surface triangles of the tetrahedral FEM mesh",
}


def glb_primitives(raw: Any, level: str) -> list[dict[str, Any]]:
    """``mesh.glb`` primitives: the surface triangles of the FEM mesh stored in the raw result."""
    return [{
        "name": group["name"], "mode": "triangles",
        "positions": [tuple(point) for point in group["positions"]],
        "indices": group["indices"],
        "extras": {**group["extras"], "mesh_level": level, "triangle_count": len(group["indices"]) // 3},
    } for group in raw["surface_mesh_preview"]]


def deck_deviations(raw: Any) -> list[dict[str, Any]]:
    """The fallbacks of the raw result that replace something the deck does define."""
    return [
        {"id": item["id"], "deck": item["deck"], "used": item["used"],
         "effect_measured": bool(item.get("effect_measured", False)), "reason": item["reason"]}
        for item in raw["fallbacks"] if item.get("physical_deviation_from_deck")
    ]


def estimate_memory_mb(*, basis_memory_mb: float, basis_unknowns: int, unknowns: int) -> float:
    """Memory estimate of a level from a completed coarser one: proportional to the number of unknowns.

    ``basis_memory_mb`` is what the solver process held at the completed level
    (the guard's measure: the larger of working set and private bytes). The
    factors of a sparse direct solver grow faster than the number of unknowns,
    so this is a low estimate of the finer level's memory.
    """
    numbers = (float(basis_memory_mb), float(basis_unknowns), float(unknowns))
    if not all(math.isfinite(value) and value > 0.0 for value in numbers):
        raise ValueError("the memory estimate needs finite positive unknown counts and basis memory")
    return numbers[0] * numbers[2] / numbers[1]


def memory_estimate_record(basis: Any, pre_raw: Any) -> dict[str, Any]:
    """The recorded estimate of one level: inputs, result and the limits it is compared with."""
    unknowns = int(pre_raw["mesh"]["dof_from_mesh_counts"])
    memory = pre_raw["memory"]
    basis_memory_mb, basis_unknowns = float(basis["memory_mb"]), int(basis["unknowns"])
    ceiling_mb, installed_mb = float(memory["ram_ceiling_mb"]), float(memory["installed_ram_mb"])
    if not (math.isfinite(ceiling_mb) and math.isfinite(installed_mb) and 0.0 < ceiling_mb <= installed_mb):
        raise ValueError("the mesh-only result does not hold a usable RAM ceiling and installed RAM")
    estimate = estimate_memory_mb(
        basis_memory_mb=basis_memory_mb, basis_unknowns=basis_unknowns, unknowns=unknowns)
    return {
        "basis_level": basis["level"],
        "basis_memory_mb": basis_memory_mb,
        "basis_unknowns": basis_unknowns,
        "unknowns": unknowns,
        "estimated_memory_mb": estimate,
        "ram_ceiling_mb": ceiling_mb,
        "ram_ceiling_fraction": ceiling_mb / installed_mb,
        "installed_ram_mb": installed_mb,
        "above_ram_ceiling": bool(estimate > ceiling_mb),
        "above_installed_ram": bool(estimate > installed_mb),
        "method": "basis_memory_mb * unknowns / basis_unknowns; basis_memory_mb = max(peak working set, peak "
                  "private bytes) of the solver process at the basis level; a low estimate, because the factors "
                  "of a sparse direct solver grow faster than the number of unknowns",
    }


def memory_estimate_reason(estimate: Any) -> str:
    """The ``reason`` of a level that is not solved because its memory estimate is above the ceiling."""
    if not estimate["above_ram_ceiling"]:
        raise ValueError("the memory estimate is not above the RAM ceiling: the level is to be solved")
    limits = (f"the {estimate['ram_ceiling_mb']:.0f} MB ceiling of {100.0 * estimate['ram_ceiling_fraction']:.0f} % "
              "of the installed RAM")
    if estimate["above_installed_ram"]:
        limits += f" and above the installed RAM of {estimate['installed_ram_mb']:.0f} MB"
    return (
        f"not solved: the solver memory estimated for this level, {estimate['estimated_memory_mb']:.0f} MB, is "
        f"above {limits}. The estimate scales the {estimate['basis_memory_mb']:.0f} MB the solver process held "
        f"at {estimate['basis_level']} ({estimate['basis_unknowns']} unknowns) in proportion to the "
        f"{estimate['unknowns']} unknowns of this level, which is a low estimate for a sparse direct solver. "
        "It is an estimate: the level was not run, so its memory was not measured")


def _read_raw(path: Path) -> Optional[dict[str, Any]]:
    if not path.is_file():
        return None
    with path.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)
    if raw.get("raw_result_format") != RAW_RESULT_FORMAT:
        raise RuntimeError(f"{path.name}: unexpected raw_result_format {raw.get('raw_result_format')!r}")
    return raw


def run_case(ctx: Any) -> None:
    """Run deck 03 with EMerge at the selected mesh levels and write the run directory."""
    lib = ctx.lib
    run = ctx.deck_run()
    level_entries = ctx.select_levels(run, DEFAULT_LEVELS)

    interpreter = ctx.repo_root / EMERGE_PYTHON
    script = lib.SOLVER_SCRIPTS_DIR / SOLVER_SCRIPT_NAME
    for path in (interpreter, script):
        if not path.is_file():
            raise FileNotFoundError(path)
    site_packages = ctx.repo_root / EMERGE_SITE_PACKAGES
    record_hashes = lib.check_pinned_sha256(
        {name: site_packages / rel for name, rel in DIST_RECORDS.items()}, DIST_RECORD_SHA256,
        what="EMerge runtime distributions (RECORD files)")
    for rel in DIST_RECORDS.values():
        lib.check_record_files(site_packages, rel, what="EMerge runtime distributions")

    progress = ctx.progress(run["run_id"])
    levels: dict[str, dict[str, Any]] = {}
    payloads: dict[str, tuple[Any, Any]] = {}
    raws: dict[str, dict[str, Any]] = {}
    not_completed: dict[str, dict[str, Any]] = {}
    versions: Optional[dict[str, Any]] = None
    span = 0.9 / len(level_entries)
    # Memory basis for the estimate of the next level: the last level that completed.
    basis: Optional[dict[str, Any]] = None

    def launch(level: str, raw_dir: Path, *, mesh_only: bool, before_solve: bool = False) -> Any:
        # The script writes its result into the work directory (so that the recorded command line does not
        # contain the random name of the staging directory); it is copied into raw/<level>/ unchanged.
        # ``before_solve``: the mesh-only launch that sizes a level before it is solved; it has its own
        # work directory and file names, so that the solve of the same level does not overwrite them.
        work = ctx.work_dir / level / "mesh_only" if before_solve else ctx.work_dir / level
        stem = "mesh_only" if before_solve else "solver"
        result_name = "mesh_only_result.json" if before_solve else "raw_result.json"
        scratch_out = work / "raw_result.json"
        cmd = [interpreter, script, "--deck", ctx.repo_root / ctx.deck_file, "--mesh-level", level,
               "--workdir", work, "--out", scratch_out]
        if mesh_only:
            cmd.append("--mesh-only")
        result = ctx.run_solver(cmd, cwd=ctx.work_dir, log_path=raw_dir / f"{stem}.log", check=False,
                                timeout_s=MESH_ONLY_TIMEOUT_S if mesh_only else SOLVE_TIMEOUT_S)
        if scratch_out.is_file():
            lib.write_bytes(raw_dir / result_name, scratch_out.read_bytes())
        return result

    for step, level_entry in enumerate(level_entries):
        level = level_entry["level"]
        settings = level_entry["mesh_settings"]
        raw_dir = ctx.run_dir / "raw" / level
        raw_dir.mkdir(parents=True, exist_ok=True)
        raw_path, log_path = raw_dir / "raw_result.json", raw_dir / "solver.log"
        mesh_only = bool(not_completed)  # a coarser level did not fit: only record this level's size

        # ---- A level after a completed one: mesh it, estimate its memory, decide -------------
        sizing: dict[str, Any] = {}
        sizing_files: list[Path] = []
        if basis is not None and not mesh_only:
            progress.stage("mesh", "started", progress=round(step * span, 6),
                           message=f"EMerge mesh only, mesh level {level}")
            sized = launch(level, raw_dir, mesh_only=True, before_solve=True)
            pre_path, pre_log = raw_dir / "mesh_only_result.json", raw_dir / "mesh_only.log"
            pre_raw = _read_raw(pre_path)
            if sized.timed_out or sized.exit_code != 0 or pre_raw is None or pre_raw.get("status") != "mesh_only":
                raise RuntimeError(
                    f"EMerge mesh-only launch of level {level} failed (exit code {sized.exit_code}); see {pre_log}")
            sizing_files = [path for path in (pre_path, pre_log) if path.is_file()]
            for path in sizing_files:
                progress.artifact("log" if path is pre_log else "other", ctx.rel(path),
                                  sha256=lib.sha256_file(path), size_bytes=path.stat().st_size)
            estimate = memory_estimate_record(basis, pre_raw)
            sizing = {
                "memory_estimate": estimate,
                "setup_command_line": sized.command_display,
                "setup_wall_time_s": sized.wall_time_s,
                "setup_peak_rss_mb": sized.peak_rss_mb,
            }
            progress.metric("estimated_memory_mb", estimate["estimated_memory_mb"], unit="MB", step=step)
            progress.stage("mesh", "completed", progress=round((step + 0.05) * span, 6),
                           message=f"{pre_raw['mesh']['tets']} tetrahedra, {estimate['unknowns']} unknowns, "
                                   f"estimated solver memory {estimate['estimated_memory_mb']:.0f} MB")
            if estimate["above_ram_ceiling"]:
                reason = memory_estimate_reason(estimate)
                not_completed[level] = {
                    "reason": reason,
                    "mesh_settings": settings,
                    "mesh": pre_raw["mesh"],
                    **sizing,
                    "raw_files": [ctx.rel(path) for path in sizing_files],
                }
                progress.stage("solve", "completed", progress=round((step + 1) * span, 6),
                               message=f"mesh level {level}: {reason}")
                continue

        progress.stage("solve", "started", progress=round(step * span, 6),
                       message=f"EMerge mesh level {level}" + (" (mesh only)" if mesh_only else ""))
        solved = launch(level, raw_dir, mesh_only=mesh_only)
        raw = _read_raw(raw_path)
        status = raw.get("status") if raw is not None else None
        if raw is not None and versions is None and "versions" in raw:
            versions = dict(raw["versions"])
        if solved.peak_rss_mb is not None:
            progress.metric("ram_mb", solved.peak_rss_mb, unit="MB", step=step)
        progress.metric("wall_time_s", solved.wall_time_s, unit="s", step=step)
        kept = [path for path in (raw_path, log_path) if path.is_file()]
        for path in kept:
            progress.artifact("log" if path is log_path else "other", ctx.rel(path),
                              sha256=lib.sha256_file(path), size_bytes=path.stat().st_size)
        kept = sizing_files + kept  # the files of the mesh-only launch made before this solve

        if mesh_only or solved.timed_out or status != "completed" or solved.exit_code != 0:
            if mesh_only and status == "mesh_only" and solved.exit_code == 0:
                reason = "not solved: a coarser level did not complete; meshed only to record its size"
            elif solved.timed_out:
                reason = f"stopped at the time limit of the launch ({solved.wall_time_s:.0f} s)"
            elif status == "stopped_by_memory_guard" and solved.exit_code == EXIT_MEMORY_GUARD:
                reason = f"stopped by the solver script's memory guard: {raw['stop_reason']}"
                if "machine" in raw["stop_reason"]:
                    memory = raw["memory"]
                    reason += (
                        f" (less than {memory['system_available_floor_mb']:.0f} MB available on the whole "
                        f"machine; the solver process itself held {memory['peak_private_mb']:.0f} MB of private "
                        f"bytes, below the {memory['ram_ceiling_mb']:.0f} MB ceiling of 80 % of the installed "
                        "RAM, and other programs held the rest, so this stop does not show that the level "
                        "exceeds the host)")
            else:
                # Anything else is a defect of the set-up, not a resource limit: fail the run.
                raise RuntimeError(
                    f"EMerge mesh level {level}: exit code {solved.exit_code}, raw result status {status!r}; "
                    f"see {log_path}")
            not_completed[level] = {
                "reason": reason,
                "mesh_settings": settings,
                "mesh": (raw or {}).get("mesh"),
                "stopped_in_stage": (raw or {}).get("stopped_in_stage"),
                "memory_measured_by_solver_script": (raw or {}).get("memory"),
                **sizing,
                "command_line": solved.command_display,
                "exit_code": solved.exit_code,
                "timed_out": solved.timed_out,
                "wall_time_s": solved.wall_time_s,
                "peak_rss_mb": solved.peak_rss_mb,
                "peak_commit_mb": solved.peak_commit_mb,
                "raw_files": [ctx.rel(path) for path in kept],
            }
            progress.stage("solve", "completed", progress=round((step + 1) * span, 6),
                           message=f"mesh level {level}: {reason}")
            continue

        assert raw is not None
        if raw["mesh_level"] != level or raw["deck_hash"] != ctx.deck_hash or raw["mesh_settings"] != settings:
            raise RuntimeError(f"raw result of level {level} does not belong to this deck and level")
        sweep, far = raw["sweep"], raw["farfield"]
        sparam, radiation = payloads_from_raw(lib, raw)
        # Measure on what a consumer reads back: the canonical (12-decimal) form.
        stored_sparam = lib.validate_payload("sparam", lib.serialize.loads(lib.serialize.canonical_bytes(sparam)))
        stored_radiation = lib.validate_payload(
            "radiation", lib.serialize.loads(lib.serialize.canonical_bytes(radiation)))
        measured = measure(stored_sparam, stored_radiation)
        f0_difference = abs(measured["f0_emerge_hz"] - far["freq_hz"])
        if f0_difference > F0_CONSISTENCY_HZ:
            raise RuntimeError(
                f"level {level}: f0 from the stored payload ({measured['f0_emerge_hz']} Hz) and the far-field "
                f"frequency of the solver script ({far['freq_hz']} Hz) differ by {f0_difference} Hz")
        payloads[level] = (sparam, radiation)
        raws[level] = raw
        basis = {
            "level": level,
            "unknowns": int(raw["mesh"]["dof"]),
            "memory_mb": max(float(raw["memory"]["peak_rss_mb"]), float(raw["memory"]["peak_private_mb"])),
        }
        progress.metric("cell_count", raw["mesh"]["tets"], unit="tetrahedra", step=step)
        progress.metric("f0_emerge_hz", measured["f0_emerge_hz"], unit="Hz", step=step)
        progress.metric("peak_gain_emerge_dbi", measured["peak_gain_emerge_dbi"], unit="dBi", step=step)
        progress.stage("solve", "completed", progress=round((step + 1) * span, 6),
                       message=f"mesh level {level}: {raw['mesh']['tets']} tetrahedra, "
                               f"{len(sweep['solved_freqs_hz'])} frequencies solved")

        levels[level] = {
            "mesh_settings": settings,
            "mesh": raw["mesh"],
            "command_line": solved.command_display,
            "exit_code": solved.exit_code,
            "wall_time_s": solved.wall_time_s,
            "peak_rss_mb": solved.peak_rss_mb,
            "peak_commit_mb": solved.peak_commit_mb,
            "measured_quantities": measured,
            "raw_files": [ctx.rel(path) for path in kept],
            "memory_measured_by_solver_script": raw["memory"],
            # Mesh-only launch and memory estimate made before this level was solved (levels after the first).
            **sizing,
            "timings_s": raw["timings_s"],
            "sweep": {
                "method": sweep["method"],
                "solved_frequency_count": len(sweep["solved_freqs_hz"]),
                "solved_freqs_hz": sweep["solved_freqs_hz"],
                "model_max_abs_error_at_solved_samples": sweep["model_max_abs_error_at_solved_samples"],
            },
            "resonance": raw["resonance"],
            "farfield": {key: value for key, value in far.items()
                         if key not in ("theta_rad", "phi_rad", "gain_dbi")},
            "cross_checks": {
                "f0_stored_payload_minus_solver_script_hz": measured["f0_emerge_hz"] - far["freq_hz"],
                "p_radiated_pattern_integral_over_surface_flux":
                    None if far["p_radiated_from_pattern_w"] is None
                    else far["p_radiated_from_pattern_w"] / far["p_radiated_w"],
                "s11_db_at_f0_solved_minus_model":
                    far["s11_at_f0_db"] - raw["resonance"]["s11_min_db"],
            },
        }

    if not levels:
        raise RuntimeError(f"no mesh level completed: {json.dumps(not_completed, default=str)}")
    if versions is None:
        raise RuntimeError("the solver script did not report its versions")
    for key, pinned in PINNED_VERSIONS.items():
        if versions.get(key) != pinned:
            raise RuntimeError(f"runtime reports {key} = {versions.get(key)!r}, pinned is {pinned!r}")

    completed = [entry["level"] for entry in level_entries if entry["level"] in levels]
    reported = lib.REPORTED_LEVEL if lib.REPORTED_LEVEL in levels else completed[-1]
    progress.stage("postprocess", "started", message=f"Writing payloads of mesh level {reported}", progress=0.9)
    sparam, radiation = payloads[reported]
    raw = raws[reported]
    solver_version = solver_version_string(versions)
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
        comments=touchstone_comments(raw, solver_version=solver_version, level=reported,
                                     deck_file=ctx.deck_file, deck_hash=ctx.deck_hash),
    )
    outputs["touchstone"] = ctx.rel(out_dir / "sparam.s1p")
    progress.artifact("touchstone", outputs["touchstone"], sha256=digest, size_bytes=size)

    # mesh.glb: the surface triangles of the FEM mesh on the geometry faces, the port and the NF2FF surface.
    digest, size = lib.write_glb(ctx.run_dir / "mesh.glb", glb_primitives(raw, reported), extras=GLB_EXTRAS)
    outputs["mesh"] = "mesh.glb"
    progress.artifact("mesh", "mesh.glb", sha256=digest, size_bytes=size)
    progress.stage("postprocess", "completed", message="Payloads written", progress=1.0)

    totals = lib.run_totals(levels, not_completed)
    progress.complete("completed", 0, totals["wall_time_s"], totals["peak_rss_mb"])

    far = raw["farfield"]
    notes = [
        "DEVIATION FROM THE DECK. Outer boundary: the deck asks for a PML (8 layers) on the six air-box faces; "
        "this run uses EMerge's second-order absorbing boundary condition on those faces instead "
        "(details.deck_deviations and details.fallbacks, id radiation_boundary). The openEMS run of the same "
        "case uses a PML, so the two engines do not share the same truncation. No PML variant was run: the "
        "effect of the substitution on f0 and gain is not measured.",
        "S11 is the reflection coefficient of EMerge's LumpedPort (uniform field across the port rectangle, "
        f"source in series with Z0) referenced to the deck's z0_target_ohm = {raw['port']['z0_ohm']} ohm. With "
        "adaptive_sweep the deck grid is filled from EMerge's rational (AAA) model of the solved frequencies.",
        "gain_dbi is IEEE gain (4*pi*U / accepted power, no mismatch loss), computed from EMerge's "
        "Stratton-Chu far field of the deck's nf2ff_box surface at f0 (one extra solve exactly at f0); "
        "efficiency is the radiation efficiency (flux through that surface / accepted power). The deck text "
        "says 'realized/IEEE gain'; realized gain is recorded per level under mesh_levels.<level>.farfield.",
        "f0_emerge_hz is recomputed from the stored 12-decimal S11; radiation.freq_hz is the solver script's "
        "f0 from the unrounded S11 (difference per level under cross_checks).",
        "The far-field angular grid is not defined by the deck; a fixed fallback grid is used "
        "(details.fallbacks, id pattern_grid).",
        f"Linear solver: MKL PARDISO (sparse direct, mkl {versions.get('mkl_distribution')}) is selected "
        "instead of EMerge's automatic choice because "
        "it needs less memory (details.fallbacks, id linear_solver). Element sizes: EMerge sizes elements as "
        "wavelength / elements_per_wavelength in each material at the highest sweep frequency, and refines "
        "the port face to a quarter of its smaller side.",
    ]
    if reported != lib.REPORTED_LEVEL:
        notes.append(
            f"The deck's reported level {lib.REPORTED_LEVEL} was not solved; the payloads are those of "
            f"{reported}, the finest level that completed. See mesh_levels_not_completed for the measured "
            "memory and mesh sizes. The deck's convergence check needs finer_1 and finer_2, and the pass "
            "criteria are computed for information only (status evaluated_below_reported_level, passed null).")
    for level, entry in not_completed.items():
        notes.append(f"Mesh level {level}: {entry['reason']}.")

    ctx.write_run_record(
        deck_run_id=run["run_id"],
        solver_version=solver_version,
        solver_version_source="emerge.__version__ read by the solver script inside the EMerge runtime "
                              "during this run (raw/<level>/raw_result.json, versions)",
        runtime={
            "interpreter": lib.display_path(interpreter),
            "interpreter_sha256": lib.sha256_file(interpreter),
            "solver_script": lib.display_path(script),
            "solver_script_sha256": lib.sha256_file(script),
            "versions_reported_at_run_time": versions,
            "versions_pinned": dict(PINNED_VERSIONS),
            "versions_match_pinned": True,
            "distribution_record_files": {name: f"<repo>/{EMERGE_SITE_PACKAGES}/{rel}"
                                          for name, rel in DIST_RECORDS.items()},
            "distribution_record_sha256": record_hashes,
            "distribution_record_sha256_pinned": dict(DIST_RECORD_SHA256),
            "distribution_record_sha256_matches_pinned": True,
            "distribution_record_sha256_note": "SHA-256 of each distribution's installed-files list (RECORD), "
                                               "computed before the first launch and compared with the "
                                               "pinned value; a mismatch stops the run.",
            "linear_solver": {"em.solvers": "Pardiso", "library": "Intel MKL PARDISO",
                              "mkl_distribution": versions.get("mkl_distribution"),
                              "intel_openmp_distribution": versions.get("intel_openmp_distribution")},
            "source": "PyPI wheels in an isolated Python 3.12 virtual environment",
        },
        levels=levels,
        reported_level=reported,
        outputs=outputs,
        notes=notes,
        dropped_raw=[
            "EMerge keeps the FEM solution (field vectors per solved frequency) in memory only; nothing is "
            "written. The volume mesh is not stored either: raw_result.json holds the mesh counts and the "
            "surface triangles used for mesh.glb.",
            "Scratch files of EMerge and gmsh in the work directory (outside the fixture tree).",
        ],
        extra={
            "fallbacks": raw["fallbacks"],
            "deck_deviations": deck_deviations(raw),
            "levels_completed": completed,
            "geometry": raw["geometry"],
            "port": raw["port"],
            "radiation_definition": {
                "gain": "IEEE gain = 4*pi*U / P_accepted", "efficiency": "P_radiated / P_accepted",
                "p_accepted": "P_incident * (1 - |S11(f0)|^2)",
                "freq_hz": far["freq_hz"], "surface": far["surface"],
            },
            "memory_guard": {
                "ram_ceiling_fraction": raw["memory"]["ram_ceiling_fraction"],
                "installed_ram_mb": raw["memory"]["installed_ram_mb"],
                "ram_ceiling_mb": raw["memory"]["ram_ceiling_mb"],
                "system_available_floor_mb": raw["memory"]["system_available_floor_mb"],
                "stop_conditions": [
                    "process memory (larger of working set and private bytes) above ram_ceiling_mb",
                    "machine-wide available memory below system_available_floor_mb for 4 samples "
                    "(depends on the other programs running)",
                ],
                "source": "plan/design/execution-plan.md, 80 % RAM guard; enforced inside the solver script",
            },
        },
        levels_not_completed=not_completed,
    )
