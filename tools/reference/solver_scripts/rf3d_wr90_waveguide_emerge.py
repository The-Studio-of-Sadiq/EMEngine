"""Solver script for reference case ``rf3d_wr90_waveguide`` using EMerge.

Runs inside the EMerge runtime (``runtimes/emerge/venv/Scripts/python.exe``),
using only the Python standard library and the runtime's installed packages
(``emerge``, ``gmsh``, ``numpy``). Never imports ``emengine``.

Set-up (everything comes from the deck file):
- the deck ``box`` becomes one OCC box filled with the deck material;
- the two deck ``waveport`` faces (found by their ``bbox_si``) become EMerge
  ``RectangularWaveguide`` port boundaries, TE10. That port is an analytic mode
  port: its field pattern, propagation constant and wave impedance are the
  closed-form TE10 expressions for the face size EMerge measures on the
  geometry. It is not a numerical port eigenmode solve;
- every other face of the box is PEC (the deck's side walls);
- mesh size = min(lambda0(f_stop) / elements_per_wavelength, max_element_size_m),
  second-order elements, no adaptive refinement;
- one direct FEM solve per sweep frequency (no interpolating sweep).

The S-matrix is the one EMerge reports (power waves of the TE10 mode, so it is
referred to the TE10 wave impedance at each port). Nothing is post-processed
here; the deck's measured quantities are computed by the case module.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import sys
from typing import Any

import gmsh
import numpy as np


def _deck_named(deck: dict[str, Any], section: str, name: str) -> dict[str, Any]:
    matches = [entry for entry in deck[section] if entry.get("name") == name]
    if len(matches) != 1:
        raise ValueError(f"deck section {section!r} has {len(matches)} entries named {name!r}")
    return matches[0]


def _select_emerge_run(deck: dict[str, Any]) -> dict[str, Any]:
    matches = [run for run in deck["runs"] if run.get("engine") == "emerge"]
    if len(matches) != 1:
        raise ValueError(f"expected 1 emerge run in deck, found {len(matches)}")
    return matches[0]


def _select_mesh_settings(run: dict[str, Any], level: str) -> dict[str, Any]:
    matches = [entry["mesh_settings"] for entry in run["mesh_levels"] if entry.get("level") == level]
    if len(matches) != 1:
        raise ValueError(f"run {run.get('run_id')!r} has {len(matches)} entries for mesh level {level!r}")
    return matches[0]


def _find_faces_matching_bbox(
    bbox_si: dict[str, Any],
    *,
    tol_m: float = 1.0e-5,
) -> list[int]:
    """Return OCC 2D face tags whose bounding box matches ``bbox_si`` within ``tol_m``."""
    req_min = [float(v) for v in bbox_si["min_m"]]
    req_max = [float(v) for v in bbox_si["max_m"]]
    matched: list[int] = []
    for dim, tag in gmsh.model.getEntities(2):
        x0, y0, z0, x1, y1, z1 = gmsh.model.occ.getBoundingBox(dim, tag)
        got_min = (x0, y0, z0)
        got_max = (x1, y1, z1)
        if all(abs(g - r) <= tol_m for g, r in zip(got_min, req_min)) and all(
            abs(g - r) <= tol_m for g, r in zip(got_max, req_max)
        ):
            matched.append(int(tag))
    if len(matched) != 1:
        raise RuntimeError(
            f"{len(matched)} geometry faces matched port bbox_si min={req_min} max={req_max}; expected exactly 1"
        )
    return matched


def _te10_polarization_axis(bbox_si: dict[str, Any]) -> tuple[float, float, float]:
    """Return the positive unit vector along the shorter transverse edge of a rectangular port."""
    min_m = [float(v) for v in bbox_si["min_m"]]
    max_m = [float(v) for v in bbox_si["max_m"]]
    spans = [abs(hi - lo) for lo, hi in zip(min_m, max_m)]
    transverse = sorted((span, axis) for axis, span in enumerate(spans) if span > 1.0e-12)
    if len(transverse) != 2:
        raise ValueError(f"expected 2 transverse spans in rectangular port bbox_si, got {spans}")
    short_axis = transverse[0][1]
    vec = [0.0, 0.0, 0.0]
    vec[short_axis] = 1.0
    return (vec[0], vec[1], vec[2])


def _face_side(tag: int, box_min: list[float], box_max: list[float], tol_m: float = 1.0e-5) -> str:
    """Name the box side ("-x", "+x", "-y", "+y", "-z", "+z") an OCC face lies on."""
    x0, y0, z0, x1, y1, z1 = gmsh.model.occ.getBoundingBox(2, tag)
    lo, hi = (x0, y0, z0), (x1, y1, z1)
    sides = []
    for axis, name in enumerate("xyz"):
        if abs(hi[axis] - lo[axis]) <= 2.0 * tol_m:
            if abs(lo[axis] - box_min[axis]) <= tol_m:
                sides.append(f"-{name}")
            elif abs(lo[axis] - box_max[axis]) <= tol_m:
                sides.append(f"+{name}")
    if len(sides) != 1:
        raise RuntimeError(f"face {tag} is not on exactly one side of the box (sides {sides})")
    return sides[0]


def _extract_surface_mesh(
    mesh: Any,
    *,
    face_roles: dict[int, str],
    box_min: list[float],
    box_max: list[float],
) -> dict[str, Any]:
    """Boundary mesh as plain data: vertices, outward-oriented triangles, one geometry face per triangle.

    ``face_roles`` maps every OCC face tag of the box to its boundary role
    ("port_1", "port_2", "pec_wall"). ``triangle_face`` holds, per triangle, the
    index into ``faces``.
    """
    faces: list[dict[str, Any]] = []
    tri_ids: list[int] = []
    tri_face: list[int] = []
    seen: set[int] = set()
    for face_index, tag in enumerate(sorted(face_roles)):
        ids = [int(t) for t in mesh.get_triangles([tag])]
        if not ids:
            raise RuntimeError(f"geometry face {tag} has no mesh triangles")
        for tid in ids:
            if tid in seen:
                raise RuntimeError(f"surface triangle {tid} belongs to more than one geometry face")
            seen.add(tid)
        tri_ids.extend(ids)
        tri_face.extend([face_index] * len(ids))
        faces.append({"gmsh_face_tag": int(tag), "side": _face_side(tag, box_min, box_max),
                      "role": face_roles[tag], "triangle_count": len(ids)})

    tri_indices_arr = np.array(tri_ids, dtype=np.int64)
    outward_normals = mesh.outward_normals(tri_indices_arr, consistent=False)
    raw_tris = mesh.tris[:, tri_indices_arr]  # shape (3, n_surf)
    nodes = mesh.nodes  # shape (3, n_nodes)

    unique_node_ids = np.unique(raw_tris)
    node_remap = {int(old): new for new, old in enumerate(unique_node_ids.tolist())}
    vertices_m = [
        [float(nodes[0, nid]), float(nodes[1, nid]), float(nodes[2, nid])]
        for nid in unique_node_ids.tolist()
    ]

    triangles: list[list[int]] = []
    for k in range(raw_tris.shape[1]):
        i0, i1, i2 = int(raw_tris[0, k]), int(raw_tris[1, k]), int(raw_tris[2, k])
        cross = np.cross(nodes[:, i1] - nodes[:, i0], nodes[:, i2] - nodes[:, i0])
        if float(np.dot(cross, outward_normals[:, k])) < 0.0:
            i1, i2 = i2, i1
        triangles.append([node_remap[i0], node_remap[i1], node_remap[i2]])

    return {"vertices_m": vertices_m, "triangles": triangles, "triangle_face": tri_face, "faces": faces}


def _package_versions() -> dict[str, Any]:
    """Versions of the installed distributions the solve depends on, read from their metadata."""
    versions: dict[str, Any] = {}
    for dist in ("emerge", "gmsh", "sparta-solver", "numpy", "scipy", "mkl", "numba"):
        try:
            versions[dist] = importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            versions[dist] = None
    return versions


def _emerge_record_sha256() -> str | None:
    """SHA-256 of the RECORD file of the installed emerge distribution (lists every installed file hash)."""
    try:
        dist = importlib.metadata.distribution("emerge")
    except importlib.metadata.PackageNotFoundError:
        return None
    for entry in dist.files or []:
        if entry.name == "RECORD" and str(entry.parent).endswith(".dist-info"):
            return hashlib.sha256(Path(entry.locate()).read_bytes()).hexdigest()
    return None


def _complex_lists(arr: np.ndarray) -> dict[str, list[float]]:
    flat = np.asarray(arr, dtype=np.complex128).ravel()
    return {
        "re": [float(v.real) for v in flat],
        "im": [float(v.imag) for v in flat],
    }


def solve_wr90(deck_path: Path, mesh_level: str, workdir: Path, out_path: Path) -> None:
    workdir.mkdir(parents=True, exist_ok=True)
    # EMerge logs a few non-ASCII characters; a redirected Windows stream would be cp1252.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    # Keep any EMerge internal path rooted in workdir before importing/starting Simulation.
    os.environ["EMERGE_BASE_PATH"] = str(workdir.resolve())

    import emerge as em

    deck = json.loads(deck_path.read_text(encoding="utf-8"))
    run = _select_emerge_run(deck)
    if run.get("analysis_type") != "driven_frequency":
        raise ValueError(f"unsupported analysis_type {run.get('analysis_type')!r}")
    if bool(run.get("adaptive_sweep", False)):
        raise ValueError("deck specifies adaptive_sweep=true, expected false")

    mesh_settings = _select_mesh_settings(run, mesh_level)
    if int(mesh_settings.get("amr_max_passes", 0)) != 0:
        raise ValueError(f"expected amr_max_passes=0, got {mesh_settings.get('amr_max_passes')!r}")

    if len(run["geometry_refs"]) != 1:
        raise ValueError(f"expected 1 geometry_ref, got {run['geometry_refs']!r}")
    geo_node = _deck_named(deck, "geometry", run["geometry_refs"][0])
    if geo_node.get("kind") != "primitive" or geo_node.get("primitive_type") != "box":
        raise ValueError(f"expected box primitive geometry, got {geo_node!r}")

    mat_spec = _deck_named(deck, "materials", geo_node["material"])
    if mat_spec.get("kind") != "isotropic":
        raise ValueError(f"expected isotropic guide fill material, got {mat_spec!r}")

    if len(run["boundary_refs"]) != 1:
        raise ValueError(f"expected 1 boundary_ref, got {run['boundary_refs']!r}")
    bnd_spec = _deck_named(deck, "boundaries", run["boundary_refs"][0])
    if bnd_spec.get("kind") != "pec":
        raise ValueError(f"expected pec boundary, got {bnd_spec!r}")

    if len(run["port_refs"]) != 2:
        raise ValueError(f"expected 2 port_refs, got {run['port_refs']!r}")
    port_specs = [_deck_named(deck, "ports", name) for name in run["port_refs"]]
    for pspec in port_specs:
        if pspec.get("kind") != "waveport" or int(pspec.get("mode_count", 0)) != 1:
            raise ValueError(f"expected single-mode waveport, got {pspec!r}")

    params = geo_node["params"]
    sx = float(params["size_x_m"])
    sy = float(params["size_y_m"])
    sz = float(params["size_z_m"])
    cx = float(params["center_x_m"])
    cy = float(params["center_y_m"])
    cz = float(params["center_z_m"])

    eps_r = float(mat_spec["eps_r"])
    mu_r = float(mat_spec["mu_r"])
    tan_d = float(mat_spec["tan_d"])
    sigma_s_m = float(mat_spec["sigma_s_m"])

    f_start_hz = float(run["f_start_hz"])
    f_stop_hz = float(run["f_stop_hz"])
    f_points = int(run["f_points"])
    element_order = int(mesh_settings["element_order"])
    elements_per_wavelength = float(mesh_settings["elements_per_wavelength"])
    max_element_size_m = float(mesh_settings["max_element_size_m"])

    # FALLBACK: deck waveports specify voltage_v=1.0 and nominal z0_target_ohm=50.0,
    # not modal incident power; EMerge RectangularWaveguide normalizes TE10 modes to power=1.0 W.
    port_power_w = 1.0
    # FALLBACK: deck does not specify a 2D field slice plane/grid; sample |E| on y=cy
    # over [cx-sx/2, cx+sx/2] x [cz-sz/2, cz+sz/2] on a 64 x 48 grid at band centre, port 1 excited.
    slice_nx = 64
    slice_ny = 48

    fallbacks = [
        {
            "name": "port_power_w",
            "value": port_power_w,
            "deck_port_fields_not_used": [
                {"name": pspec["name"], "voltage_v": pspec.get("voltage_v"),
                 "phase_deg": pspec.get("phase_deg"), "z0_target_ohm": pspec.get("z0_target_ohm")}
                for pspec in port_specs
            ],
            "reason": (
                "Deck waveports provide voltage_v and nominal z0_target_ohm rather than modal power; "
                "EMerge RectangularWaveguide uses power = 1.0 W modal normalization."
            ),
        },
        {
            "name": "port_polarization_axis",
            "value": list(_te10_polarization_axis(port_specs[0]["location"]["bbox_si"])),
            "reason": (
                "Deck waveports do not declare a TE10 E-field polarity vector; both ports are aligned "
                "along the positive shorter transverse axis of port 1 bbox_si for consistent S21 phase."
            ),
        },
        {
            "name": "field_slice_grid",
            "value": {"plane": "y=center_y", "nx": slice_nx, "ny": slice_ny, "excited_port": 1},
            "reason": (
                "Deck probes is empty; |E| slice is sampled on y = center_y over [-a/2, a/2] x [0, L] "
                "on a 64 x 48 grid at the sweep point nearest the band centre with port 1 excited."
            ),
        },
    ]

    with em.Simulation(
        f"wr90_{mesh_level}",
        loglevel="INFO",
        save_file=False,
        load_file=False,
        write_log=False,
        reset_settings=True,
    ) as model:
        box = em.geo.Box(sx, sy, sz, (cx, cy, cz), alignment=em.CENTER, name=geo_node["name"])
        guide_mat = em.Material(er=eps_r, ur=mu_r, tand=tan_d, cond=sigma_s_m, name=mat_spec["name"])
        box.set_material(guide_mat)

        model.mw.set_basis_space(element_order=element_order)
        model.mw.set_resolution(1.0 / elements_per_wavelength)
        model.mesher.set_global_max_size(max_element_size_m)
        model.mw.set_frequency_range(f_start_hz, f_stop_hz, f_points)

        model.commit_geometry()
        model.generate_mesh()

        port1_tags = _find_faces_matching_bbox(port_specs[0]["location"]["bbox_si"])
        port2_tags = _find_faces_matching_bbox(port_specs[1]["location"]["bbox_si"])
        port1_sel = em.FaceSelection(port1_tags)
        port2_sel = em.FaceSelection(port2_tags)
        wall_sel = box.boundary() - port1_sel - port2_sel
        if not wall_sel.tags:
            raise RuntimeError("no PEC side wall faces remained after subtracting port faces")

        pol_vec = _te10_polarization_axis(port_specs[0]["location"]["bbox_si"])
        pol_axis = em.Axis(np.array(pol_vec, dtype=float))

        port1 = model.mw.bc.RectangularWaveguide(
            port1_sel,
            1,
            mode=(1, 0),
            mode_type="TE",
            er=eps_r,
            power=port_power_w,
        )
        port2 = model.mw.bc.RectangularWaveguide(
            port2_sel,
            2,
            mode=(1, 0),
            mode_type="TE",
            er=eps_r,
            power=port_power_w,
        )
        port1.align_modes(pol_axis)
        port2.align_modes(pol_axis)
        pec_walls = model.mw.bc.PEC(wall_sel)

        # Driven-frequency sweep (adaptive_sweep is false). frequency_groups=1 caps peak sparse-matrix RAM.
        data = model.mw.run_sweep(frequency_groups=1)
        grid = data.scalar.grid

        freqs_hz = [float(f) for f in np.asarray(grid.freq, dtype=np.float64).ravel()]
        s11 = grid.S(1, 1)
        s21 = grid.S(2, 1)
        s12 = grid.S(1, 2)
        s22 = grid.S(2, 2)

        beta_arr = np.asarray(grid.beta, dtype=np.complex128)
        z0_arr = np.asarray(grid.Z0, dtype=np.complex128)

        # E-field magnitude slice at the sweep point nearest the band centre on y = cy.
        band_center_hz = 0.5 * (f_start_hz + f_stop_hz)
        center_idx = min(range(len(freqs_hz)), key=lambda idx: abs(freqs_hz[idx] - band_center_hz))
        slice_freq_hz = freqs_hz[center_idx]

        field_entry = data.field.find(freq=slice_freq_hz)
        field_entry.excite_port(1)

        x_min, x_max = cx - sx / 2.0, cx + sx / 2.0
        z_min, z_max = cz - sz / 2.0, cz + sz / 2.0
        xs = np.linspace(x_min, x_max, slice_nx)
        zs = np.linspace(z_min, z_max, slice_ny)
        z_grid, x_grid = np.meshgrid(zs, xs, indexing="ij")  # shape (ny=48, nx=64)
        y_grid = np.full_like(x_grid, cy)

        eh = field_entry.interpolate(x_grid, y_grid, z_grid, usenan=True)
        e_mag = np.asarray(eh.normE, dtype=np.float64)
        if np.isnan(e_mag).any():
            eh = field_entry.interpolate(x_grid, y_grid, z_grid, usenan=False)
            e_mag = np.asarray(eh.normE, dtype=np.float64)
        if e_mag.shape != (slice_ny, slice_nx) or not np.all(np.isfinite(e_mag)):
            raise RuntimeError(
                f"invalid field slice shape={e_mag.shape}, finite={bool(np.all(np.isfinite(e_mag)))}"
            )

        face_roles: dict[int, str] = {}
        for role, tags in (("port_1", port1.tags), ("port_2", port2.tags), ("pec_wall", pec_walls.tags)):
            for tag in tags:
                if int(tag) in face_roles:
                    raise RuntimeError(f"geometry face {tag} has two boundary conditions")
                face_roles[int(tag)] = role
        all_faces = sorted(int(tag) for _, tag in gmsh.model.getEntities(2))
        if sorted(face_roles) != all_faces:
            raise RuntimeError(f"faces {all_faces} exist, boundary conditions cover {sorted(face_roles)}")
        surface_mesh = _extract_surface_mesh(
            model.mesh,
            face_roles=face_roles,
            box_min=[cx - sx / 2.0, cy - sy / 2.0, cz - sz / 2.0],
            box_max=[cx + sx / 2.0, cy + sy / 2.0, cz + sz / 2.0],
        )

        # The volume mesh EMerge solved on, in gmsh's own format (solver input).
        mesh_file = workdir / "mesh.msh"
        gmsh.write(str(mesh_file))

        payload: dict[str, Any] = {
            "solver": {
                "name": "emerge",
                "emerge_version": str(em.__version__),
                "gmsh_version": str(gmsh.__version__),
                "python_version": sys.version.split()[0],
                "packages": _package_versions(),
                "emerge_record_sha256": _emerge_record_sha256(),
            },
            "mesh_file": mesh_file.name,
            "mesh_level": mesh_level,
            "mesh_settings": mesh_settings,
            "mesh": {
                "nodes": int(model.mesh.n_nodes),
                "edges": int(model.mesh.n_edges),
                "tris": int(model.mesh.n_tris),
                "tets": int(model.mesh.n_tets),
                "degrees_of_freedom": int(model.mw.basis.n_field),
                "surface_tris": len(surface_mesh["triangles"]),
                # EMerge's rule (microwave_3d.get_discretizer, mesher._configure_mesh_size): wavelength in
                # the material at the highest sweep frequency, with its own c = 299792458 m/s, times the
                # resolution, capped by the global maximum size.
                "element_size_target_m": min(
                    299792458.0 / (f_stop_hz * float(np.sqrt(eps_r * mu_r))) / elements_per_wavelength,
                    max_element_size_m),
            },
            "freqs_hz": freqs_hz,
            "sparam": {
                "s11": _complex_lists(s11),
                "s21": _complex_lists(s21),
                "s12": _complex_lists(s12),
                "s22": _complex_lists(s22),
            },
            "port_modes": {
                "mode_type": "TE10",
                "port_1_dims_m": [float(v) for v in port1.dims],
                "port_2_dims_m": [float(v) for v in port2.dims],
                "beta_rad_m": {
                    "port_1": _complex_lists(beta_arr[:, 0]),
                    "port_2": _complex_lists(beta_arr[:, 1]),
                },
                "z0_modal_ohm": {
                    "port_1": _complex_lists(z0_arr[:, 0]),
                    "port_2": _complex_lists(z0_arr[:, 1]),
                },
            },
            "surface_mesh": surface_mesh,
            "field_slice": {
                "freq_hz": float(slice_freq_hz),
                "nx": slice_nx,
                "ny": slice_ny,
                "origin_m": [float(x_min), float(cy), float(z_min)],
                "u_axis_m": [float((x_max - x_min) / (slice_nx - 1)), 0.0, 0.0],
                "v_axis_m": [0.0, 0.0, float((z_max - z_min) / (slice_ny - 1))],
                "e_mag_v_m": [float(v) for v in e_mag.ravel(order="C")],
            },
            "fallbacks": fallbacks,
        }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run EMerge FEM solver for deck 02 WR-90 waveguide.")
    parser.add_argument("--deck", required=True, type=Path, help="Path to 02_wr90.json deck")
    parser.add_argument(
        "--mesh-level",
        required=True,
        choices=("base", "finer_1", "finer_2"),
        help="Deck mesh level to solve",
    )
    parser.add_argument("--workdir", required=True, type=Path, help="Scratch working directory")
    parser.add_argument("--out", required=True, type=Path, help="Output raw_result.json path")
    args = parser.parse_args()

    solve_wr90(args.deck, args.mesh_level, args.workdir, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
