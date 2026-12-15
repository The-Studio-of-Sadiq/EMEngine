"""Reference case ``rf3d_wr90_waveguide``: benchmark deck 02 solved by EMerge.

Physics of the set-up
---------------------
- Geometry: the deck's single ``box`` primitive ``wr90_vacuum_core`` (vacuum fill,
  ``eps_r = 1``, ``mu_r = 1``).
- Boundaries: ``wg_pec_walls`` (PEC on the four waveguide side walls); two
  ``waveport`` boundaries at ``z = 0`` and ``z = 0.05 m`` excited in the
  fundamental TE10 mode via EMerge's ``RectangularWaveguide`` port BC.
- Sweep: driven-frequency FEM sweep (``adaptive_sweep: false``) across 43
  points from 8.2 GHz to 12.4 GHz (100 MHz step) at second-order vector
  basis functions (``element_order = 2``).

- Ports: EMerge's ``RectangularWaveguide`` port is an analytic TE10 mode port
  (closed-form field pattern, propagation constant and wave impedance for the
  face size EMerge measures on the geometry), not a numerical eigenmode solve.
  Both ports use the same positive E-field direction (+y), so ``arg(S21)`` has
  no extra pi.
- Mesh: element size ``min(lambda0(f_stop) / elements_per_wavelength,
  max_element_size_m)``, no adaptive refinement. All solver work, including
  meshing, happens in ``solver_scripts/rf3d_wr90_waveguide_emerge.py``.

Quantities extracted
--------------------
- S-parameters ``S11, S21, S12, S22`` are the matrix EMerge reports, referred to
  the frequency-dependent TE10 wave impedance ``Z_TE10(f)``;
  ``SparamPayload.z0_ohm`` carries the ports' nominal ``z0_target_ohm`` (50.0 ohm).
- ``te10_cutoff_hz`` and ``s21_min_db`` are computed from the canonical
  re-read ``SparamPayload`` exactly as specified by each deck ``method``. The
  cutoff therefore comes from the phase the FEM field accumulates over the
  guide length, not from the analytic port mode.
- The field slice is ``|E|`` (peak amplitude, V/m) with port 1 excited at
  EMerge's 1 W mode power.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import statistics
import struct
from typing import Any, Final

CASE_ID: Final[str] = "rf3d_wr90_waveguide"
ENGINE: Final[str] = "emerge"
DECK_FILE: Final[str] = "02_wr90.json"

EMERGE_PYTHON: Final[str] = "runtimes/emerge/venv/Scripts/python.exe"
EMERGE_SITE_PACKAGES: Final[str] = "runtimes/emerge/venv/Lib/site-packages"
SOLVER_SCRIPT: Final[str] = "rf3d_wr90_waveguide_emerge.py"

DEFAULT_LEVELS: Final[tuple[str, ...]] = ("finer_1", "finer_2")
SOLVE_TIMEOUT_S: Final[float] = 2400.0

# Pinned runtime (installed 2026-12-14 from PyPI into runtimes/emerge/venv). The
# versions are read from the installed distributions by the solver script at
# run time; a different version stops the run.
PINNED_PACKAGES: Final[dict[str, str]] = {"emerge": "3.0.10", "gmsh": "4.15.2", "sparta-solver": "0.3.9"}
# The installed-files lists (RECORD) of the pinned distributions and their pinned
# SHA-256 (the same runtime and the same values as the EMerge patch case). A
# RECORD holds the expected hash of every installed file of its distribution, so
# its SHA-256 pins that list, not the files on disk. Before the first launch each
# RECORD is hashed (a mismatch stops the run; the run record states this result)
# and every file it lists with a hash is re-hashed (lib.check_record_files; a
# mismatch stops the run).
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

# The gmsh volume mesh of a level is kept under raw/ only up to this size.
MESH_FILE_KEEP_BYTES: Final[int] = 8 * 1024 * 1024

# _FACE_ID of the box sides in mesh.glb: the numbering of the contract fixture's
# face_map (fixtures/contract/rf3d_wr90_waveguide/expected/geometry_build.json).
FACE_ID_BY_SIDE: Final[dict[str, int]] = {"-x": 0, "+x": 1, "-y": 2, "+y": 3, "-z": 4, "+z": 5}

_ANSI: Final[re.Pattern[str]] = re.compile(r"\x1b\[[0-9;]*m")


# --------------------------------------------------------------------------
# Raw solver result -> payloads (pure functions; the rebuild test calls them again)
# --------------------------------------------------------------------------


def sparam_from_raw(lib: Any, raw: Any, *, z0_nominal: Any, f_points: int) -> Any:
    """Build the ``sparam`` payload model from one ``raw/<level>/raw_result.json``."""
    freqs = [float(f) for f in raw["freqs_hz"]]
    if len(freqs) != f_points:
        raise RuntimeError(f"EMerge returned {len(freqs)} frequencies, expected {f_points}")
    sp = raw["sparam"]
    s11_re, s11_im = sp["s11"]["re"], sp["s11"]["im"]
    s21_re, s21_im = sp["s21"]["re"], sp["s21"]["im"]
    s12_re, s12_im = sp["s12"]["re"], sp["s12"]["im"]
    s22_re, s22_im = sp["s22"]["re"], sp["s22"]["im"]
    return lib.validate_payload(
        "sparam",
        {
            "freqs_hz": freqs,
            "n_ports": 2,
            "z0_ohm": list(z0_nominal),
            "s_re": [[[s11_re[k], s12_re[k]], [s21_re[k], s22_re[k]]] for k in range(f_points)],
            "s_im": [[[s11_im[k], s12_im[k]], [s21_im[k], s22_im[k]]] for k in range(f_points)],
        },
    )


def field_slice_from_raw(lib: Any, raw: Any, *, data_f32_path: str) -> tuple[Any, list[float]]:
    """Build ``(field_slice payload model, float values for the .f32 file)`` from one raw result."""
    raw_slice = raw["field_slice"]
    raw_e_mag = [float(v) for v in raw_slice["e_mag_v_m"]]
    # Quantize min/max to float32 so FieldSlicePayload matches field_slice.f32 exactly.
    f32_vals = struct.unpack(f"<{len(raw_e_mag)}f", struct.pack(f"<{len(raw_e_mag)}f", *raw_e_mag))
    field_slice = lib.validate_payload(
        "field_slice",
        {
            "freq_hz": float(raw_slice["freq_hz"]),
            "nx": int(raw_slice["nx"]),
            "ny": int(raw_slice["ny"]),
            "origin_m": tuple(float(v) for v in raw_slice["origin_m"]),
            "u_axis_m": tuple(float(v) for v in raw_slice["u_axis_m"]),
            "v_axis_m": tuple(float(v) for v in raw_slice["v_axis_m"]),
            "min_val": float(min(f32_vals)),
            "max_val": float(max(f32_vals)),
            "data_f32_path": data_f32_path,
        },
    )
    return field_slice, raw_e_mag


def touchstone_comments(*, solver_version: str, level: str, deck_file: str, deck_hash: str) -> list[str]:
    """Comment lines of ``outputs/sparam.s2p``."""
    return [
        f"EMEngine reference fixture {CASE_ID}: {solver_version}, mesh level {level}",
        f"deck {deck_file} deck_hash {deck_hash}",
        "R <z0> is nominal z0_target_ohm; S-parameters are referred to the TE10 modal impedance Z_TE10(f)",
    ]


GLB_EXTRAS: Final[dict[str, str]] = {"case_id": CASE_ID, "provenance": "reference", "units": "m", "up_axis": "Z"}


def glb_primitives(raw: Any, *, geometry_name: str, material: str, level: str) -> list[dict[str, Any]]:
    """``mesh.glb`` primitives: the boundary triangulation stored in the raw result."""
    positions, indices, face_ids = _surface_mesh_for_glb(raw["surface_mesh"])
    return [
        {
            "name": geometry_name,
            "mode": "triangles",
            "positions": positions,
            "indices": indices,
            "face_ids": face_ids,
            "extras": {
                "kind": "surface_mesh",
                "material": material,
                "mesh_level": level,
                "face_ids": {str(FACE_ID_BY_SIDE[face["side"]]): {"side": face["side"], "role": face["role"]}
                             for face in raw["surface_mesh"]["faces"]},
            },
        }
    ]


# --------------------------------------------------------------------------
# Payloads -> the deck's measured quantities
# --------------------------------------------------------------------------


def _unwrap_phases(phases_rad: list[float]) -> list[float]:
    """Unwrap a phase sequence in radians with 2*pi adjustments."""
    if not phases_rad:
        return []
    unwrapped = [phases_rad[0]]
    for idx in range(1, len(phases_rad)):
        diff = phases_rad[idx] - phases_rad[idx - 1]
        while diff > math.pi:
            diff -= 2.0 * math.pi
        while diff <= -math.pi:
            diff += 2.0 * math.pi
        unwrapped.append(unwrapped[-1] + diff)
    return unwrapped


def measure(
    sparam: Any,
    *,
    wg_length_m: float,
    c0_m_s: float,
    f_anchor_hz: float,
) -> dict[str, float]:
    """Compute deck 02 ``measured_quantities`` from the canonical ``SparamPayload``."""
    freqs = [float(f) for f in sparam.freqs_hz]
    s21 = [complex(sparam.s_re[i][1][0], sparam.s_im[i][1][0]) for i in range(len(freqs))]

    raw_phases = [math.atan2(val.imag, val.real) for val in s21]
    unwrapped = _unwrap_phases(raw_phases)

    anchor_idx = freqs.index(f_anchor_hz)
    bl_anchor_raw = -unwrapped[anchor_idx]
    bl_anchor_mod = bl_anchor_raw % (2.0 * math.pi)
    if not (math.pi < bl_anchor_mod < 2.0 * math.pi):
        raise ValueError(
            f"cannot place beta({f_anchor_hz})*L in (pi, 2*pi): raw mod 2*pi = {bl_anchor_mod}"
        )
    branch_shift = bl_anchor_mod - bl_anchor_raw
    betas = [(-phi + branch_shift) / wg_length_m for phi in unwrapped]

    fc_values: list[float] = []
    for freq, beta in zip(freqs, betas):
        radicand = freq * freq - (beta * c0_m_s / (2.0 * math.pi)) ** 2
        if radicand < 0.0:
            raise ValueError(f"negative fc^2 radicand {radicand} at {freq} Hz")
        fc_values.append(math.sqrt(radicand))

    s21_db = [20.0 * math.log10(abs(val)) for val in s21]
    return {
        "te10_cutoff_hz": float(statistics.median(fc_values)),
        "s21_min_db": float(min(s21_db)),
    }


def cross_checks(sparam: Any) -> dict[str, float]:
    """Reciprocity, power balance and match of the stored S-matrix (information only, no criterion)."""
    worst_reciprocity = worst_balance = worst_s11 = worst_s22 = 0.0
    for re_m, im_m in zip(sparam.s_re, sparam.s_im):
        s11, s12 = complex(re_m[0][0], im_m[0][0]), complex(re_m[0][1], im_m[0][1])
        s21, s22 = complex(re_m[1][0], im_m[1][0]), complex(re_m[1][1], im_m[1][1])
        worst_reciprocity = max(worst_reciprocity, abs(s21 - s12))
        worst_balance = max(worst_balance, abs(abs(s11) ** 2 + abs(s21) ** 2 - 1.0),
                            abs(abs(s22) ** 2 + abs(s12) ** 2 - 1.0))
        worst_s11, worst_s22 = max(worst_s11, abs(s11)), max(worst_s22, abs(s22))
    return {
        "max_abs_s21_minus_s12": worst_reciprocity,
        "max_abs_power_balance_error": worst_balance,
        "max_abs_s11": worst_s11,
        "max_abs_s22": worst_s22,
    }


def _surface_mesh_for_glb(surface_mesh: dict[str, Any]) -> tuple[list[tuple[float, float, float]], list[int], list[int]]:
    """Split vertices shared between box sides so every triangle has one ``_FACE_ID`` (see FACE_ID_BY_SIDE)."""
    src_verts = surface_mesh["vertices_m"]
    face_id_of = [FACE_ID_BY_SIDE[face["side"]] for face in surface_mesh["faces"]]
    if sorted(face_id_of) != sorted(FACE_ID_BY_SIDE.values()):
        raise ValueError(f"the solver mesh does not have exactly the six box sides: {surface_mesh['faces']}")

    positions: list[tuple[float, float, float]] = []
    indices: list[int] = []
    face_ids: list[int] = []
    pair_map: dict[tuple[int, int], int] = {}
    for tri, face_index in zip(surface_mesh["triangles"], surface_mesh["triangle_face"]):
        face_id = face_id_of[int(face_index)]
        for vid in tri:
            key = (int(vid), face_id)
            mapped = pair_map.get(key)
            if mapped is None:
                mapped = len(positions)
                pair_map[key] = mapped
                v = src_verts[int(vid)]
                positions.append((float(v[0]), float(v[1]), float(v[2])))
                face_ids.append(face_id)
            indices.append(mapped)
    return positions, indices, face_ids


# --------------------------------------------------------------------------
# The case
# --------------------------------------------------------------------------


def run_case(ctx: Any) -> None:
    """Run deck 02 with EMerge at the selected mesh levels and write the run directory."""
    lib = ctx.lib
    deck = ctx.deck
    run = ctx.deck_run()
    if run["analysis_type"] != "driven_frequency":
        raise ValueError(f"unsupported analysis_type {run['analysis_type']!r}")
    if bool(run.get("adaptive_sweep", False)):
        raise ValueError("deck 02 expects adaptive_sweep=false")

    (geometry_name,) = run["geometry_refs"]
    (boundary_name,) = run["boundary_refs"]
    port1_name, port2_name = run["port_refs"]
    geo_node = lib.deck_named(deck, "geometry", geometry_name)
    bnd_node = lib.deck_named(deck, "boundaries", boundary_name)
    port1 = lib.deck_named(deck, "ports", port1_name)
    port2 = lib.deck_named(deck, "ports", port2_name)
    mat_node = lib.deck_named(deck, "materials", geo_node["material"])
    if geo_node["primitive_type"] != "box" or mat_node["kind"] != "isotropic" or bnd_node["kind"] != "pec":
        raise ValueError("deck 02 must be an isotropic-filled box with PEC side walls")
    if port1["kind"] != "waveport" or port2["kind"] != "waveport":
        raise ValueError("deck 02 ports must be waveports")

    wg_length_m = float(geo_node["params"]["size_z_m"])
    c0_m_s = float(deck["constants"]["c0_m_s"])
    f_start_hz = float(run["f_start_hz"])
    f_stop_hz = float(run["f_stop_hz"])
    f_points = int(run["f_points"])
    z0_nominal = [float(port1["z0_target_ohm"]), float(port2["z0_target_ohm"])]

    emerge_py = ctx.repo_root / EMERGE_PYTHON
    if not emerge_py.is_file():
        raise FileNotFoundError(f"EMerge runtime interpreter not found: {emerge_py}")
    emerge_py_sha256 = lib.sha256_file(emerge_py)
    site_packages = ctx.repo_root / EMERGE_SITE_PACKAGES
    record_hashes = lib.check_pinned_sha256(
        {name: site_packages / rel for name, rel in DIST_RECORDS.items()}, DIST_RECORD_SHA256,
        what="EMerge runtime distributions (RECORD files)")
    for rel in DIST_RECORDS.values():
        lib.check_record_files(site_packages, rel, what="EMerge runtime distributions")
    solver_script_path = lib.SOLVER_SCRIPTS_DIR / SOLVER_SCRIPT
    solver_script_sha256 = lib.sha256_file(solver_script_path)

    progress = ctx.progress(run["run_id"])
    level_entries = ctx.select_levels(run, DEFAULT_LEVELS)
    levels: dict[str, dict[str, Any]] = {}
    level_raw: dict[str, dict[str, Any]] = {}
    level_sparams: dict[str, Any] = {}

    solver_version: str | None = None
    emerge_version: str | None = None
    gmsh_version: str | None = None
    packages: dict[str, Any] = {}
    emerge_record_sha256: str | None = None
    dropped_raw: list[str] = []
    wg_a_m = float(deck["parameters"]["wg_width_a_m"])
    wg_b_m = float(deck["parameters"]["wg_height_b_m"])

    stage_span = 0.9 / len(level_entries)
    for step, level_entry in enumerate(level_entries):
        level = level_entry["level"]
        settings = level_entry["mesh_settings"]

        raw_dir = ctx.run_dir / "raw" / level
        raw_json_path = raw_dir / "raw_result.json"
        log_path = raw_dir / "solver.log"
        level_work_dir = ctx.work_dir / level
        level_work_dir.mkdir(parents=True, exist_ok=True)
        # The solver writes its result into the work directory and it is copied (byte for byte) into
        # raw/ afterwards: the recorded command line then holds no name of the temporary staging directory.
        work_json_path = level_work_dir / "raw_result.json"

        progress.stage(
            "solve",
            "started",
            message=f"Running EMerge for mesh level {level}",
            progress=round(step * stage_span, 6),
        )
        solved = ctx.run_solver(
            [
                emerge_py,
                solver_script_path,
                "--deck",
                ctx.repo_root / ctx.deck_file,
                "--mesh-level",
                level,
                "--workdir",
                level_work_dir,
                "--out",
                work_json_path,
            ],
            cwd=ctx.work_dir,
            timeout_s=SOLVE_TIMEOUT_S,
            log_path=log_path,
        )
        if not work_json_path.is_file():
            raise RuntimeError(f"EMerge solver script wrote no output JSON for mesh level {level}")
        raw_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(work_json_path, raw_json_path)

        raw = json.loads(raw_json_path.read_text(encoding="utf-8"))
        emerge_version = str(raw["solver"]["emerge_version"])
        gmsh_version = str(raw["solver"]["gmsh_version"])
        packages = dict(raw["solver"]["packages"])
        emerge_record_sha256 = raw["solver"]["emerge_record_sha256"]
        if emerge_record_sha256 != DIST_RECORD_SHA256["emerge"]:
            raise RuntimeError(
                f"the solver script saw emerge RECORD {emerge_record_sha256}, pinned {DIST_RECORD_SHA256['emerge']}")
        for dist, pinned in PINNED_PACKAGES.items():
            if packages.get(dist) != pinned:
                raise RuntimeError(f"runtime has {dist} {packages.get(dist)}, expected the pinned {pinned}")
        if emerge_version != packages["emerge"]:
            raise RuntimeError(f"emerge.__version__ {emerge_version} differs from its metadata {packages['emerge']}")
        log_text = _ANSI.sub("", log_path.read_text(encoding="utf-8", errors="replace"))
        # The linear solver EMerge names in its log for each frequency point, e.g. "SPARTA Solver (CPU, 0.3.9)".
        linear_solvers = sorted(set(re.findall(r"Calling (.+?)\.\s*$", log_text, flags=re.MULTILINE)))
        solver_version = (f"EMerge {emerge_version} (gmsh {gmsh_version}, "
                          f"sparta-solver {packages['sparta-solver']})")
        for port_key in ("port_1_dims_m", "port_2_dims_m"):
            width, height = raw["port_modes"][port_key]
            if abs(width - wg_a_m) > 1e-9 or abs(height - wg_b_m) > 1e-9:
                raise RuntimeError(f"EMerge measured {port_key} = {width} x {height} m, deck says {wg_a_m} x {wg_b_m}")

        raw_files = [ctx.rel(log_path), ctx.rel(raw_json_path)]
        mesh_src = level_work_dir / raw["mesh_file"]
        mesh_size = mesh_src.stat().st_size
        if mesh_size <= MESH_FILE_KEEP_BYTES:
            shutil.copyfile(mesh_src, raw_dir / mesh_src.name)
            raw_files.append(ctx.rel(raw_dir / mesh_src.name))
            progress.artifact("other", ctx.rel(raw_dir / mesh_src.name),
                              sha256=lib.sha256_file(raw_dir / mesh_src.name), size_bytes=mesh_size)
        else:
            dropped_raw.append(f"raw/{level}/{mesh_src.name}: gmsh volume mesh, {mesh_size} bytes "
                               f"(over the {MESH_FILE_KEEP_BYTES} byte limit of this case)")

        raw_bytes = raw_json_path.read_bytes()
        log_bytes = log_path.read_bytes() if log_path.is_file() else b""
        progress.metric("cell_count", float(raw["mesh"]["tets"]), unit="tets", step=step)
        progress.metric("wall_time_s", solved.wall_time_s, unit="s", step=step)
        if solved.peak_rss_mb is not None:
            progress.metric("ram_mb", solved.peak_rss_mb, unit="MB", step=step)
        progress.artifact("log", ctx.rel(log_path), sha256=lib.sha256_bytes(log_bytes), size_bytes=len(log_bytes))
        progress.artifact("other", ctx.rel(raw_json_path), sha256=lib.sha256_bytes(raw_bytes), size_bytes=len(raw_bytes))
        progress.stage(
            "solve",
            "completed",
            message=f"EMerge exit code {solved.exit_code} ({raw['mesh']['tets']} tets)",
            progress=round((step + 0.85) * stage_span, 6),
        )

        freqs = [float(f) for f in raw["freqs_hz"]]
        sparam = sparam_from_raw(lib, raw, z0_nominal=z0_nominal, f_points=f_points)
        # Measure on the canonical (12-decimal) payload that a consumer reads back.
        stored_sparam = lib.validate_payload("sparam", lib.serialize.loads(lib.serialize.canonical_bytes(sparam)))
        measured = measure(
            stored_sparam,
            wg_length_m=wg_length_m,
            c0_m_s=c0_m_s,
            f_anchor_hz=f_start_hz,
        )
        progress.metric("te10_cutoff_hz", measured["te10_cutoff_hz"], unit="Hz", step=step)
        progress.metric("s21_min_db", measured["s21_min_db"], unit="dB", step=step)

        level_raw[level] = raw
        level_sparams[level] = sparam
        levels[level] = {
            "mesh_settings": settings,
            "mesh": raw["mesh"],
            "command_line": solved.command_display,
            "exit_code": solved.exit_code,
            "wall_time_s": solved.wall_time_s,
            "peak_rss_mb": solved.peak_rss_mb,
            "peak_commit_mb": solved.peak_commit_mb,
            "measured_quantities": measured,
            "raw_files": raw_files,
            "linear_solvers_logged": linear_solvers,
            # What EMerge's analytic port reports at the first sweep point. Information only:
            # te10_cutoff_hz is NOT taken from here.
            "port_modes_reported": {
                "mode_type": raw["port_modes"]["mode_type"],
                "port_1_dims_m": raw["port_modes"]["port_1_dims_m"],
                "port_2_dims_m": raw["port_modes"]["port_2_dims_m"],
                "first_sweep_point_hz": freqs[0],
                "beta_first_point_rad_m": raw["port_modes"]["beta_rad_m"]["port_1"]["re"][0],
                "z0_modal_first_point_ohm": raw["port_modes"]["z0_modal_ohm"]["port_1"]["re"][0],
            },
            "cross_checks": cross_checks(stored_sparam),
        }

    assert solver_version is not None and emerge_version is not None and gmsh_version is not None

    reported = lib.REPORTED_LEVEL if lib.REPORTED_LEVEL in levels else level_entries[-1]["level"]
    progress.stage("postprocess", "started", message=f"Writing payloads of mesh level {reported}", progress=0.9)

    raw_rep = level_raw[reported]
    sparam_rep = level_sparams[reported]
    out_dir = ctx.run_dir / "outputs"
    outputs: dict[str, str] = {}

    stored_sparam, digest, size = lib.write_payload(out_dir / "sparam.json", "sparam", sparam_rep)
    outputs["sparam"] = ctx.rel(out_dir / "sparam.json")
    progress.artifact("sparam", outputs["sparam"], sha256=digest, size_bytes=size)

    digest, size = lib.write_touchstone(
        out_dir / "sparam.s2p",
        stored_sparam,
        comments=touchstone_comments(solver_version=solver_version, level=reported,
                                     deck_file=ctx.deck_file, deck_hash=ctx.deck_hash),
    )
    outputs["touchstone"] = ctx.rel(out_dir / "sparam.s2p")
    progress.artifact("touchstone", outputs["touchstone"], sha256=digest, size_bytes=size)

    f32_path = out_dir / "field_slice.f32"
    field_slice, raw_e_mag = field_slice_from_raw(lib, raw_rep, data_f32_path="outputs/field_slice.f32")
    digest, size = lib.write_f32(f32_path, raw_e_mag)
    outputs["field_slice_f32"] = ctx.rel(f32_path)
    if outputs["field_slice_f32"] != field_slice.data_f32_path:
        raise RuntimeError("the field slice payload does not name the .f32 file that was written")
    progress.artifact("field_slice", outputs["field_slice_f32"], sha256=digest, size_bytes=size)
    _, digest, size = lib.write_payload(out_dir / "field_slice.json", "field_slice", field_slice)
    outputs["field_slice"] = ctx.rel(out_dir / "field_slice.json")
    progress.artifact("field_slice", outputs["field_slice"], sha256=digest, size_bytes=size)

    digest, size = lib.write_glb(
        ctx.run_dir / "mesh.glb",
        glb_primitives(raw_rep, geometry_name=geometry_name, material=geo_node["material"], level=reported),
        extras=GLB_EXTRAS,
    )
    outputs["mesh"] = "mesh.glb"
    progress.artifact("mesh", "mesh.glb", sha256=digest, size_bytes=size)
    progress.stage("postprocess", "completed", message="Payloads written", progress=1.0)

    totals = lib.run_totals(levels)
    progress.complete("completed", 0, totals["wall_time_s"], totals["peak_rss_mb"])

    notes = [
        "S-parameters are referred to the frequency-dependent TE10 modal wave impedance Z_TE10(f) of EMerge's "
        f"RectangularWaveguide port; SparamPayload.z0_ohm and Touchstone R carry the deck's nominal "
        f"z0_target_ohm = {z0_nominal[0]} ohm.",
        "TE10 waveport excitation uses EMerge's default modal power normalization (power = 1.0 W) because the "
        "deck port fields voltage_v = 1.0 and z0_target_ohm = 50.0 are nominal only; both ports are aligned "
        "along the positive shorter transverse axis of port 1 bbox_si for consistent S21 phase.",
        "te10_cutoff_hz is computed from the canonical stored SparamPayload by unwrapping arg(S21), fixing the "
        "8.2 GHz branch so beta(8.2e9)*L lies in (pi, 2*pi), evaluating fc(f) = sqrt(f^2 - (beta*c0/(2*pi))^2), "
        "and taking the median across all 43 frequencies.",
        "The 2D |E| field slice (nx=64 along x, ny=48 along z, y=0) is a fallback grid not specified by the "
        "deck, sampled at the sweep frequency nearest the band centre with port 1 excited. Values are peak "
        "|E| in V/m for 1 W of incident TE10 power; row-major with x fastest.",
        "EMerge's RectangularWaveguide port is an analytic TE10 mode port: its propagation constant is the "
        "closed-form value for the face size measured on the geometry, with c0 = 299792458 m/s. "
        "te10_cutoff_hz is not read from the port; it comes from arg(S21) of the FEM solution.",
        "mesh.glb is the boundary triangulation of the solved tetrahedral mesh; _FACE_ID uses the contract "
        "fixture's box-side numbering (-x 0, +x 1, -y 2, +y 3, -z 4, +z 5); the role of each side is in the "
        "node extras.",
        "solver.log is the solver script's console output as written (it contains ANSI colour codes).",
    ]

    ctx.write_run_record(
        deck_run_id=run["run_id"],
        solver_version=solver_version,
        solver_version_source="emerge.__version__, gmsh.__version__ and the installed sparta-solver "
                              "distribution metadata, read by the solver script at run time; EMerge also "
                              "prints 'EMerge v<version>' and the linear solver name in raw/<level>/solver.log",
        runtime={
            "interpreter": lib.display_path(emerge_py),
            "interpreter_sha256": emerge_py_sha256,
            "solver_script": lib.display_path(solver_script_path),
            "solver_script_sha256": solver_script_sha256,
            "emerge_version": emerge_version,
            "gmsh_version": gmsh_version,
            "packages": packages,
            "packages_pinned": dict(PINNED_PACKAGES),
            "packages_match_pinned": True,
            "emerge_dist_record_sha256": emerge_record_sha256,
            "distribution_record_files": {name: f"<repo>/{EMERGE_SITE_PACKAGES}/{rel}"
                                          for name, rel in DIST_RECORDS.items()},
            "distribution_record_sha256": record_hashes,
            "distribution_record_sha256_pinned": dict(DIST_RECORD_SHA256),
            "distribution_record_sha256_matches_pinned": True,
            "install": "PyPI wheels in the isolated venv runtimes/emerge/venv (Python 3.12)",
        },
        levels=levels,
        reported_level=reported,
        outputs=outputs,
        notes=notes,
        dropped_raw=dropped_raw,
        extra={
            "sweep_hz": {
                "f_start_hz": f_start_hz,
                "f_stop_hz": f_stop_hz,
                "f_points": f_points,
                "adaptive_sweep": False,
            },
            "ports": [
                {"name": port1_name, "kind": port1["kind"], "z0_target_ohm": z0_nominal[0], "mode": "TE10"},
                {"name": port2_name, "kind": port2["kind"], "z0_target_ohm": z0_nominal[1], "mode": "TE10"},
            ],
            "fallbacks": raw_rep.get("fallbacks", []),
            # Machine-readable form of the first note: the contract has one real z0 per port and no
            # field for a frequency-dependent or modal reference impedance.
            "s_parameter_reference": {
                "normalisation": "TE10 modal wave impedance Z_TE10(f) of each waveport (frequency dependent)",
                "z0_ohm_in_payload_and_touchstone": z0_nominal,
                "z0_ohm_is_the_normalisation": False,
                "z0_modal_first_sweep_point_ohm": raw_rep["port_modes"]["z0_modal_ohm"]["port_1"]["re"][0],
            },
        },
    )
