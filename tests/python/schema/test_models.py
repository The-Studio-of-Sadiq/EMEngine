"""Tests for EMEngine Pydantic v2 schema contracts (v1.0.1)."""

from __future__ import annotations

import itertools
import json
import re
import shutil
import subprocess
import types
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, Literal, Union, get_args, get_origin
from uuid import UUID

import pydantic
import pytest
from jsonschema import Draft202012Validator
from pydantic import TypeAdapter, ValidationError
from pydantic.fields import FieldInfo
from pydantic.types import UuidVersion

import emengine
from emengine.schema import models, serialize
from emengine.schema.models import (
    MESH_SETTINGS_TABLE,
    PRIMITIVE_PARAM_TABLE,
    SCHEMA_VERSION,
    BooleanNode,
    BoundarySpec,
    BoundingBoxSI,
    ExcitationBoundarySetup,
    FaceMap,
    GeometryDAG,
    GeometryNode,
    ImportCadNode,
    ImportEdaNode,
    MaterialLibrary,
    MaterialSpec,
    PackageManifest,
    ParameterEntry,
    ParameterTable,
    PoleSpec,
    PortSpec,
    PostProcessConfig,
    PrimitiveNode,
    ProbeSpec,
    ProjectManifest,
    RunMetadata,
    SolverConfig,
    StackupLayer,
    StackupSpec,
    TopologicalRef,
    TransformNode,
    UnitsDisplayConfig,
    VoxelPhantomNode,
)

UTC_NOW = datetime(2026, 12, 13, 12, 0, 0, tzinfo=timezone.utc)


def uuid7(n: int = 0) -> UUID:
    """Build a deterministic valid RFC 4122 version-7 UUID by bit manipulation."""
    unix_ts_ms = (0x0193A8B20000 + n) & ((1 << 48) - 1)
    rand_a = n & 0x0FFF
    rand_b = (0x123456789ABCDEF0 + n) & ((1 << 62) - 1)
    value = (
        (unix_ts_ms << 80)
        | (0x7 << 76)
        | (rand_a << 64)
        | (0b10 << 62)
        | rand_b
    )
    return UUID(int=value)


def _sample_topo_ref(n: int = 1) -> TopologicalRef:
    return TopologicalRef(
        node_id=uuid7(n),
        selector_kind="semantic_tag",
        semantic_tag=f"port_face_{n}",
        centroid_si=(0.0, 0.0, 0.001),
        normal_si=(0.0, 0.0, 1.0),
        area_si=1e-6,
    )


def _all_primitive_nodes() -> list[PrimitiveNode]:
    return [
        PrimitiveNode(
            id=uuid7(10),
            name="box_1",
            material_id=uuid7(100),
            primitive_type="box",
            params={
                "size_x_m": 0.02,
                "size_y_m": 0.01,
                "size_z_m": 0.0016,
                "center_x_m": 0.0,
            },
        ),
        PrimitiveNode(
            id=uuid7(11),
            name="cyl_1",
            primitive_type="cylinder",
            params={"radius_m": 0.005, "height_m": 0.01, "center_z_m": -0.005},
        ),
        PrimitiveNode(
            id=uuid7(12),
            name="cone_1",
            primitive_type="cone",
            params={
                "radius_bottom_m": 0.008,
                "radius_top_m": 0.002,
                "height_m": 0.015,
            },
        ),
        PrimitiveNode(
            id=uuid7(13),
            name="sphere_1",
            primitive_type="sphere",
            params={"radius_m": 0.01},
        ),
        PrimitiveNode(
            id=uuid7(14),
            name="wire_1",
            primitive_type="wire_segment",
            params={
                "start_x_m": 0.0,
                "start_y_m": 0.0,
                "start_z_m": -0.05,
                "end_x_m": 0.0,
                "end_y_m": 0.0,
                "end_z_m": 0.05,
                "radius_m": 0.0005,
            },
        ),
        PrimitiveNode(
            id=uuid7(15),
            name="poly_1",
            primitive_type="polygon_extrude",
            params={
                "height_m": 0.002,
                "z_base_m": 0.0,
                "x0_m": 0.0,
                "y0_m": 0.0,
                "x1_m": 0.01,
                "y1_m": 0.0,
                "x2_m": 0.005,
                "y2_m": 0.01,
            },
        ),
    ]


def _all_geometry_nodes() -> list[GeometryNode]:
    return [
        _all_primitive_nodes()[0],
        BooleanNode(
            id=uuid7(20),
            name="bool_1",
            operation="cut",
            target_id=uuid7(10),
            tool_ids=[uuid7(11), uuid7(12)],
        ),
        TransformNode(
            id=uuid7(21),
            name="xform_1",
            target_id=uuid7(20),
            transform_type="translate",
            translation_m=(0.01, "0.02", 0.0),
        ),
        ImportCadNode(
            id=uuid7(22),
            name="cad_1",
            format="step",
            file_rel_path="imports/housing.step",
            scale_to_m=0.001,
        ),
        ImportEdaNode(
            id=uuid7(23),
            name="eda_1",
            format="kicad_pcb",
            file_rel_path="imports/board.kicad_pcb",
            stackup_ref="01_Geometry/stackup.json",
        ),
        VoxelPhantomNode(
            id=uuid7(24),
            name="phantom_1",
            format="nifti",
            file_rel_path="phantoms/head.nii",
            voxel_pitch_m=(0.002, 0.002, 0.002),
            tissue_material_map={1: uuid7(101), 2: uuid7(102)},
        ),
    ]


def _all_valid_instances() -> list[pydantic.BaseModel]:
    topo = _sample_topo_ref(1)
    geom_nodes = _all_geometry_nodes()
    param = ParameterEntry(
        id=uuid7(2),
        name="patch_w",
        expression="30 mm",
        evaluated_si=0.03,
        display_unit="mm",
        description="Patch width",
    )
    pole = PoleSpec(delta_eps=25.0, tau_s=1e-11, alpha=0.1)
    material = MaterialSpec(
        id=uuid7(3),
        name="FR4",
        kind="isotropic",
        eps_r=4.4,
        tan_d=0.02,
        dispersive_poles=[pole],
    )
    layer = StackupLayer(
        id=uuid7(4),
        name="TopCopper",
        kind="conductor",
        thickness_m=3.5e-5,
        z_bottom_m=0.0016,
        material_id=uuid7(3),
        source_layer_name="F.Cu",
    )
    port = PortSpec(
        id=uuid7(5),
        name="P1",
        kind="waveport",
        target=topo,
    )
    boundary = BoundarySpec(
        id=uuid7(6),
        name="PML_Outer",
        kind="pml",
        assigned_faces=[topo],
    )
    probe = ProbeSpec(
        id=uuid7(7),
        name="NF2FF",
        kind="nf2ff_box",
        bbox_si=BoundingBoxSI(min_m=(-0.1, -0.1, -0.1), max_m=(0.1, 0.1, 0.1)),
    )

    return [
        UnitsDisplayConfig(),
        ProjectManifest(
            project_id=uuid7(1),
            name="patch_antenna",
            domain_profile="rf_3d",
            active_solver="emerge",
            created_at=UTC_NOW,
        ),
        param,
        ParameterTable(parameters=[param]),
        BoundingBoxSI(min_m=(0.0, 0.0, 0.0), max_m=(0.1, 0.1, 0.1)),
        topo,
        *_all_primitive_nodes(),
        *geom_nodes[1:],
        GeometryDAG(nodes=geom_nodes),
        pole,
        material,
        MaterialLibrary(materials=[material]),
        layer,
        StackupSpec(layers=[layer]),
        port,
        boundary,
        probe,
        ExcitationBoundarySetup(
            ports=[port],
            boundaries=[boundary],
            probes=[probe],
        ),
        SolverConfig(
            engine="emerge",
            analysis_type="driven_frequency",
            f_start_hz=1e9,
            f_stop_hz=5e9,
            f_points=201,
            mesh_settings={
                "max_element_size_m": 0.005,
                "element_order": 2,
                "curvature_refinement": True,
            },
            hardware={"threads": 8, "gpu_backend": "vulkan", "ssh_profile_id": None},
        ),
        PostProcessConfig(sar_averaging="ieee_1528_1g"),
        RunMetadata(
            run_id="run_001",
            timestamp=UTC_NOW,
            solver_engine="emerge",
            solver_version="2.1.0",
            platform="win32-x86_64",
            mesh_settings_hash="abc123",
            status="completed",
            wall_time_s=12.5,
            peak_rss_mb=512.0,
            exit_code=0,
        ),
        PackageManifest(
            package_id="pkg_patch",
            version="1.0.0",
            name="Microstrip Patch",
            kind="parametric_model",
            author="EMEngine",
            sha256="0" * 64,
            ed25519_sig="a" * 128,
            description="Reference microstrip patch package",
        ),
    ]


def test_uuid7_helper_produces_valid_rfc4122_v7() -> None:
    u0 = uuid7(0)
    u1 = uuid7(42)
    assert u0.version == 7
    assert u0.variant == uuid.RFC_4122
    assert u1.version == 7
    assert u0 != u1


@pytest.mark.parametrize(
    "inst",
    _all_valid_instances(),
    ids=lambda m: f"{type(m).__name__}:{getattr(m, 'primitive_type', getattr(m, 'name', ''))}",
)
def test_every_model_round_trips_json_and_python(inst: pydantic.BaseModel) -> None:
    dumped = inst.model_dump(mode="json")
    assert json.loads(json.dumps(dumped)) == dumped
    assert type(inst).model_validate(dumped) == inst
    assert type(inst).model_validate_json(inst.model_dump_json()) == inst


def test_geometry_node_union_round_trips_preserving_concrete_classes() -> None:
    adapter = TypeAdapter(GeometryNode)
    nodes = _all_geometry_nodes()
    for node in nodes:
        dumped = node.model_dump(mode="json")
        revalidated = adapter.validate_python(dumped)
        assert type(revalidated) is type(node)
        assert revalidated == node

    dag = GeometryDAG(nodes=nodes)
    dag_revalidated = GeometryDAG.model_validate_json(dag.model_dump_json())
    assert dag_revalidated == dag
    assert [type(n) for n in dag_revalidated.nodes] == [type(n) for n in nodes]


def test_solver_config_default_hardware_round_trips_with_none_ssh_profile() -> None:
    cfg = SolverConfig(
        engine="emerge",
        analysis_type="driven_frequency",
        f_start_hz=1e9,
        f_stop_hz=2e9,
        f_points=51,
    )
    assert cfg.hardware == {
        "threads": 0,
        "gpu_backend": "auto",
        "ssh_profile_id": None,
    }
    dumped = cfg.model_dump(mode="json")
    revalidated = SolverConfig.model_validate(dumped)
    assert revalidated == cfg
    assert revalidated.hardware["ssh_profile_id"] is None


def test_int_key_maps_json_vs_python_dump_and_revalidation() -> None:
    phantom = VoxelPhantomNode(
        id=uuid7(30),
        name="head",
        format="raw",
        file_rel_path="phantoms/head.raw",
        voxel_pitch_m=(0.001, 0.001, 0.001),
        tissue_material_map={"1": uuid7(101), 2: uuid7(102)},
    )
    json_dump = phantom.model_dump(mode="json")
    assert set(json_dump["tissue_material_map"].keys()) == {"1", "2"}
    assert all(isinstance(k, str) for k in json_dump["tissue_material_map"].keys())

    py_dump = phantom.model_dump()
    assert set(py_dump["tissue_material_map"].keys()) == {1, 2}
    assert all(isinstance(k, int) for k in py_dump["tissue_material_map"].keys())

    revalidated = VoxelPhantomNode.model_validate(json_dump)
    assert set(revalidated.tissue_material_map.keys()) == {1, 2}
    assert all(isinstance(k, int) for k in revalidated.tissue_material_map.keys())

    face_adapter = TypeAdapter(FaceMap)
    face_map = face_adapter.validate_python(
        {"1": _sample_topo_ref(1).model_dump(), 2: _sample_topo_ref(2).model_dump()}
    )
    face_json = face_adapter.dump_python(face_map, mode="json")
    assert set(face_json.keys()) == {"1", "2"}
    assert all(isinstance(k, str) for k in face_json.keys())

    face_py = face_adapter.dump_python(face_map)
    assert set(face_py.keys()) == {1, 2}
    assert all(isinstance(k, int) for k in face_py.keys())

    face_revalidated = face_adapter.validate_python(face_json)
    assert set(face_revalidated.keys()) == {1, 2}
    assert all(isinstance(k, int) for k in face_revalidated.keys())


@pytest.mark.parametrize("bad_val", [1.5, [1, 2], {"nested": 1}])
def test_cd001_solver_hardware_rejects_fractional_float_list_and_dict(
    bad_val: Any,
) -> None:
    with pytest.raises(ValidationError) as exc_info:
        SolverConfig(
            engine="emerge",
            analysis_type="driven_frequency",
            f_start_hz=1e9,
            f_stop_hz=2e9,
            f_points=11,
            hardware={"threads": bad_val},
        )
    assert "hardware" in str(exc_info.value)


@pytest.mark.parametrize("bad_key", ["1.0", "abc", "01", " 1", "+1", "-0", 1.5, True])
def test_cd002_face_map_rejects_non_canonical_keys(bad_key: Any) -> None:
    adapter = TypeAdapter(FaceMap)
    with pytest.raises(ValidationError) as exc_info:
        adapter.validate_python({bad_key: _sample_topo_ref(1).model_dump()})
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["type"] == "value_error"
    assert errors[0]["loc"] == ()


def test_cd002_int_key_json_pattern_agrees_with_normalizer() -> None:
    import re

    pattern = re.compile(models.INT_KEY_JSON_PATTERN)
    for key in ("0", "7", "-3", "120"):
        assert pattern.search(key) is not None
        assert models.normalize_int_keys({key: "v"}) == {int(key): "v"}
    for key in ("-0", "01", "+1", "1.0", " 1", "", "abc"):
        assert pattern.search(key) is None
        with pytest.raises(ValueError):
            models.normalize_int_keys({key: "v"})


def test_default_solver_config_does_not_mark_mesh_settings_as_set() -> None:
    cfg = SolverConfig(
        engine="nec2c",
        analysis_type="driven_frequency",
        f_start_hz=1e8,
        f_stop_hz=2e8,
        f_points=11,
    )
    assert "mesh_settings" not in cfg.model_fields_set
    assert cfg.mesh_settings == {}


def test_plane_wave_port_and_geometric_signature_ref_round_trip() -> None:
    port = PortSpec(
        id=uuid7(53),
        name="pw",
        kind="plane_wave",
        target=TopologicalRef(
            node_id=uuid7(54),
            selector_kind="geometric_signature",
            centroid_si=(0.0, 0.0, 0.1),
            normal_si=(0.0, 0.0, -1.0),
            area_si=0.01,
        ),
        incidence_direction_si=(0.0, 0.0, -1.0),
        polarization_si=(1.0, 0.0, 0.0),
    )
    dumped = port.model_dump(mode="json")
    assert dumped["incidence_direction_si"] == [0.0, 0.0, -1.0]
    assert dumped["polarization_si"] == [1.0, 0.0, 0.0]
    assert json.loads(json.dumps(dumped)) == dumped
    assert PortSpec.model_validate(dumped) == port


def test_cd002_face_map_rejects_duplicate_normalized_keys() -> None:
    adapter = TypeAdapter(FaceMap)
    with pytest.raises(ValidationError) as exc_info:
        adapter.validate_python(
            {
                1: _sample_topo_ref(1).model_dump(),
                "1": _sample_topo_ref(2).model_dump(),
            }
        )
    assert "Duplicate integer key" in str(exc_info.value)


@pytest.mark.parametrize("bad_key", ["01", "x"])
def test_cd003_voxel_phantom_rejects_invalid_tissue_map_keys(bad_key: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        VoxelPhantomNode(
            id=uuid7(31),
            name="head",
            format="nifti",
            file_rel_path="phantoms/head.nii",
            voxel_pitch_m=(0.002, 0.002, 0.002),
            tissue_material_map={bad_key: uuid7(101)},
        )
    assert "tissue_material_map" in str(exc_info.value)


def test_cd004_box_param_rejections_and_expression_acceptance() -> None:
    # Missing size_z_m
    with pytest.raises(ValidationError) as exc_missing:
        PrimitiveNode(
            id=uuid7(40),
            name="b",
            primitive_type="box",
            params={"size_x_m": 0.1, "size_y_m": 0.1},
        )
    assert "size_z_m" in str(exc_missing.value)

    # Misspelled key
    with pytest.raises(ValidationError) as exc_typo:
        PrimitiveNode(
            id=uuid7(40),
            name="b",
            primitive_type="box",
            params={"size_x_m": 0.1, "size_y_m": 0.1, "size_z_m": 0.1, "widht_m": 0.1},
        )
    assert "widht_m" in str(exc_typo.value)

    # Boolean value rejected (must not coerce True -> 1.0)
    with pytest.raises(ValidationError) as exc_bool:
        PrimitiveNode(
            id=uuid7(40),
            name="b",
            primitive_type="box",
            params={"size_x_m": True, "size_y_m": 0.1, "size_z_m": 0.1},
        )
    assert "boolean" in str(exc_bool.value)

    # Empty / whitespace string rejected
    for empty_expr in ("", "   "):
        with pytest.raises(ValidationError) as exc_empty:
            PrimitiveNode(
                id=uuid7(40),
                name="b",
                primitive_type="box",
                params={"size_x_m": empty_expr, "size_y_m": 0.1, "size_z_m": 0.1},
            )
        assert "non-empty" in str(exc_empty.value)

    # Indexed vertex key rejected on box
    with pytest.raises(ValidationError) as exc_idx_on_box:
        PrimitiveNode(
            id=uuid7(40),
            name="b",
            primitive_type="box",
            params={"size_x_m": 0.1, "size_y_m": 0.1, "size_z_m": 0.1, "x0_m": 0.0},
        )
    assert "x0_m" in str(exc_idx_on_box.value)

    # Expression string accepted without evaluation
    ok_box = PrimitiveNode(
        id=uuid7(40),
        name="b",
        primitive_type="box",
        params={"size_x_m": "10 mm", "size_y_m": 0.1, "size_z_m": 0.05},
    )
    assert ok_box.params["size_x_m"] == "10 mm"


def test_cd004_polygon_extrude_vertex_validation() -> None:
    # Gap in indices: 0, 1, 3
    with pytest.raises(ValidationError) as exc_gap:
        PrimitiveNode(
            id=uuid7(41),
            name="poly",
            primitive_type="polygon_extrude",
            params={
                "height_m": 0.01,
                "x0_m": 0.0,
                "y0_m": 0.0,
                "x1_m": 0.1,
                "y1_m": 0.0,
                "x3_m": 0.0,
                "y3_m": 0.1,
            },
        )
    assert "contiguous" in str(exc_gap.value)

    # Only 2 vertices (< 3)
    with pytest.raises(ValidationError) as exc_few:
        PrimitiveNode(
            id=uuid7(41),
            name="poly",
            primitive_type="polygon_extrude",
            params={
                "height_m": 0.01,
                "x0_m": 0.0,
                "y0_m": 0.0,
                "x1_m": 0.1,
                "y1_m": 0.0,
            },
        )
    assert "3 vertices" in str(exc_few.value)

    # Lone x2_m without y2_m
    with pytest.raises(ValidationError) as exc_lone:
        PrimitiveNode(
            id=uuid7(41),
            name="poly",
            primitive_type="polygon_extrude",
            params={
                "height_m": 0.01,
                "x0_m": 0.0,
                "y0_m": 0.0,
                "x1_m": 0.1,
                "y1_m": 0.0,
                "x2_m": 0.05,
            },
        )
    assert "x2_m" in str(exc_lone.value)


@pytest.mark.parametrize(
    ("primitive_type", "incomplete_params", "missing_key"),
    [
        ("box", {"size_x_m": 0.1, "size_y_m": 0.1}, "size_z_m"),
        ("cylinder", {"radius_m": 0.01}, "height_m"),
        ("cone", {"radius_bottom_m": 0.01, "height_m": 0.02}, "radius_top_m"),
        ("sphere", {"center_x_m": 0.0}, "radius_m"),
        (
            "wire_segment",
            {
                "start_x_m": 0.0,
                "start_y_m": 0.0,
                "start_z_m": 0.0,
                "end_x_m": 0.1,
                "end_y_m": 0.0,
                "end_z_m": 0.0,
            },
            "radius_m",
        ),
        (
            "polygon_extrude",
            {
                "x0_m": 0.0,
                "y0_m": 0.0,
                "x1_m": 0.1,
                "y1_m": 0.0,
                "x2_m": 0.0,
                "y2_m": 0.1,
            },
            "height_m",
        ),
    ],
)
def test_cd004_missing_required_param_for_every_primitive_type(
    primitive_type: str, incomplete_params: dict[str, float], missing_key: str
) -> None:
    assert primitive_type in PRIMITIVE_PARAM_TABLE
    with pytest.raises(ValidationError) as exc_info:
        PrimitiveNode(
            id=uuid7(42),
            name="prim",
            primitive_type=primitive_type,  # type: ignore[arg-type]
            params=incomplete_params,
        )
    assert missing_key in str(exc_info.value)


@pytest.mark.parametrize("engine", list(MESH_SETTINGS_TABLE.keys()))
def test_cd005_unknown_mesh_setting_rejected_per_engine(engine: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        SolverConfig(
            engine=engine,  # type: ignore[arg-type]
            analysis_type="driven_frequency",
            f_start_hz=1e9,
            f_stop_hz=2e9,
            f_points=11,
            mesh_settings={"bogus_mesh_key": 1.0},
        )
    msg = str(exc_info.value)
    assert "bogus_mesh_key" in msg
    assert engine in msg


def test_cd005_openems_only_key_rejected_on_emerge() -> None:
    with pytest.raises(ValidationError) as exc_info:
        SolverConfig(
            engine="emerge",
            analysis_type="driven_frequency",
            f_start_hz=1e9,
            f_stop_hz=2e9,
            f_points=11,
            mesh_settings={"cells_per_wavelength": 20.0},
        )
    msg = str(exc_info.value)
    assert "cells_per_wavelength" in msg
    assert "emerge" in msg


@pytest.mark.parametrize(
    ("engine", "bad_settings", "expected_key"),
    [
        ("emerge", {"max_element_size_m": "0.005"}, "max_element_size_m"),
        ("emerge", {"element_order": 2.5}, "element_order"),
        ("emerge", {"max_element_size_m": True}, "max_element_size_m"),
        ("emerge", {"curvature_refinement": 1}, "curvature_refinement"),
        ("openems", {"coordinate_system": 1}, "coordinate_system"),
    ],
)
def test_cd005_mesh_settings_wrong_raw_types_rejected(
    engine: str, bad_settings: dict[str, Any], expected_key: str
) -> None:
    with pytest.raises(ValidationError) as exc_info:
        SolverConfig(
            engine=engine,  # type: ignore[arg-type]
            analysis_type="driven_frequency",
            f_start_hz=1e9,
            f_stop_hz=2e9,
            f_points=11,
            mesh_settings=bad_settings,
        )
    assert expected_key in str(exc_info.value)


def test_cd005_int_normalized_to_float_for_float_mesh_setting() -> None:
    cfg = SolverConfig(
        engine="emerge",
        analysis_type="driven_frequency",
        f_start_hz=1e9,
        f_stop_hz=2e9,
        f_points=11,
        mesh_settings={"elements_per_wavelength": 2},
    )
    val = cfg.mesh_settings["elements_per_wavelength"]
    assert type(val) is float
    assert val == 2.0


@pytest.mark.parametrize(
    ("kwargs", "expected_missing"),
    [
        (
            {"polarization_si": (1.0, 0.0, 0.0)},
            ("incidence_direction_si",),
        ),
        (
            {"incidence_direction_si": (0.0, 0.0, -1.0)},
            ("polarization_si",),
        ),
        (
            {},
            ("incidence_direction_si", "polarization_si"),
        ),
    ],
)
def test_cd006_plane_wave_requires_incidence_and_polarization(
    kwargs: dict[str, Any], expected_missing: tuple[str, ...]
) -> None:
    with pytest.raises(ValidationError) as exc_info:
        PortSpec(
            id=uuid7(50),
            name="pw",
            kind="plane_wave",
            target=_sample_topo_ref(1),
            **kwargs,
        )
    msg = str(exc_info.value)
    for field_name in expected_missing:
        assert field_name in msg


def test_cd006_lumped_port_without_plane_wave_vectors_and_plane_wave_with_both() -> None:
    lumped = PortSpec(
        id=uuid7(51),
        name="lp",
        kind="lumped_port",
        target=_sample_topo_ref(1),
    )
    assert lumped.incidence_direction_si is None
    assert lumped.polarization_si is None

    pw = PortSpec(
        id=uuid7(52),
        name="pw",
        kind="plane_wave",
        target=_sample_topo_ref(2),
        incidence_direction_si=(0.0, 0.0, -1.0),
        polarization_si=(1.0, 0.0, 0.0),
    )
    assert pw.incidence_direction_si == (0.0, 0.0, -1.0)
    assert pw.polarization_si == (1.0, 0.0, 0.0)


def test_cd007_run_metadata_required_fields_and_optional_hash() -> None:
    base = {
        "run_id": "run_002",
        "timestamp": UTC_NOW,
        "solver_engine": "openems",
        "solver_version": "0.0.36",
        "platform": "win32-x86_64",
        "status": "completed",
        "wall_time_s": 5.0,
        "peak_rss_mb": 128.0,
        "exit_code": 0,
    }
    ok = RunMetadata(**base)
    assert ok.mesh_settings_hash is None

    for missing_field in ("solver_version", "platform"):
        bad = dict(base)
        bad.pop(missing_field)
        with pytest.raises(ValidationError) as exc_info:
            RunMetadata(**bad)
        assert missing_field in str(exc_info.value)


def test_cd008_topological_ref_semantic_tag_validation() -> None:
    for bad_tag in (None, "", "   "):
        with pytest.raises(ValidationError) as exc_info:
            TopologicalRef(
                node_id=uuid7(60),
                selector_kind="semantic_tag",
                semantic_tag=bad_tag,
                centroid_si=(0.0, 0.0, 0.0),
                normal_si=(0.0, 0.0, 1.0),
                area_si=1e-4,
            )
        assert "semantic_tag" in str(exc_info.value)

    ok_geom_sig = TopologicalRef(
        node_id=uuid7(61),
        selector_kind="geometric_signature",
        semantic_tag=None,
        centroid_si=(0.0, 0.0, 0.0),
        normal_si=(0.0, 0.0, 1.0),
        area_si=1e-4,
    )
    assert ok_geom_sig.semantic_tag is None


def test_geometry_node_discriminated_union_errors() -> None:
    adapter = TypeAdapter(GeometryNode)

    with pytest.raises(ValidationError) as exc_invalid:
        adapter.validate_python(
            {
                "id": str(uuid7(70)),
                "name": "bad_node",
                "kind": "mesh_blob",
            }
        )
    assert exc_invalid.value.errors()[0]["type"] == "union_tag_invalid"

    with pytest.raises(ValidationError) as exc_missing:
        adapter.validate_python(
            {
                "id": str(uuid7(71)),
                "name": "missing_kind",
            }
        )
    assert exc_missing.value.errors()[0]["type"] == "union_tag_not_found"


def test_extra_fields_forbidden_on_multiple_models() -> None:
    with pytest.raises(ValidationError) as exc_units:
        UnitsDisplayConfig(unknown_unit="km")  # type: ignore[call-arg]
    assert exc_units.value.errors()[0]["type"] == "extra_forbidden"

    with pytest.raises(ValidationError) as exc_pole:
        PoleSpec(delta_eps=1.0, tau_s=1e-12, unexpected=123)  # type: ignore[call-arg]
    assert exc_pole.value.errors()[0]["type"] == "extra_forbidden"

    with pytest.raises(ValidationError) as exc_manifest:
        ProjectManifest(
            project_id=uuid7(72),
            name="p",
            domain_profile="rf_3d",
            active_solver="emerge",
            created_at=UTC_NOW,
            extra_key=True,  # type: ignore[call-arg]
        )
    assert exc_manifest.value.errors()[0]["type"] == "extra_forbidden"


def test_uuid_v4_rejected_for_id_and_reference_fields() -> None:
    v4 = uuid.UUID("550e8400-e29b-41d4-a716-446655440000")
    assert v4.version == 4

    with pytest.raises(ValidationError) as exc_id:
        MaterialSpec(id=v4, name="copper", kind="pec")
    assert exc_id.value.errors()[0]["loc"] == ("id",)

    with pytest.raises(ValidationError) as exc_ref:
        StackupLayer(
            id=uuid7(80),
            name="L1",
            kind="dielectric",
            thickness_m=0.001,
            z_bottom_m=0.0,
            material_id=v4,
        )
    assert exc_ref.value.errors()[0]["loc"] == ("material_id",)


def test_schema_version_constant_defaults_and_rejects_1_0_0() -> None:
    assert SCHEMA_VERSION is emengine.SCHEMA_VERSION
    assert SCHEMA_VERSION == "1.0.1"

    manifest = ProjectManifest(
        project_id=uuid7(81),
        name="p",
        domain_profile="rf_3d",
        active_solver="emerge",
        created_at=UTC_NOW,
    )
    assert manifest.schema_version == "1.0.1"
    assert ParameterTable().schema_version == "1.0.1"
    assert GeometryDAG().schema_version == "1.0.1"
    assert MaterialLibrary().schema_version == "1.0.1"
    assert StackupSpec(layers=[]).schema_version == "1.0.1"
    assert ExcitationBoundarySetup().schema_version == "1.0.1"
    assert (
        SolverConfig(
            engine="emerge",
            analysis_type="driven_frequency",
            f_start_hz=1e9,
            f_stop_hz=2e9,
            f_points=10,
        ).schema_version
        == "1.0.1"
    )
    assert PostProcessConfig().schema_version == "1.0.1"

    with pytest.raises(ValidationError) as exc_manifest:
        ProjectManifest(
            schema_version="1.0.0",  # type: ignore[arg-type]
            project_id=uuid7(82),
            name="p",
            domain_profile="rf_3d",
            active_solver="emerge",
            created_at=UTC_NOW,
        )
    assert exc_manifest.value.errors()[0]["loc"] == ("schema_version",)

    with pytest.raises(ValidationError) as exc_dag:
        GeometryDAG(schema_version="1.0.0")  # type: ignore[arg-type]
    assert exc_dag.value.errors()[0]["loc"] == ("schema_version",)


def test_naive_datetime_rejected() -> None:
    naive = datetime(2026, 12, 13, 12, 0, 0)
    with pytest.raises(ValidationError) as exc_manifest:
        ProjectManifest(
            project_id=uuid7(83),
            name="p",
            domain_profile="rf_3d",
            active_solver="emerge",
            created_at=naive,
        )
    assert exc_manifest.value.errors()[0]["loc"] == ("created_at",)

    with pytest.raises(ValidationError) as exc_run:
        RunMetadata(
            run_id="r1",
            timestamp=naive,
            solver_engine="emerge",
            solver_version="2.0",
            platform="linux-x86_64",
            status="completed",
            wall_time_s=1.0,
            peak_rss_mb=10.0,
            exit_code=0,
        )
    assert exc_run.value.errors()[0]["loc"] == ("timestamp",)


@pytest.mark.parametrize("bad_float", [float("nan"), float("inf"), float("-inf")])
def test_nan_and_inf_rejected(bad_float: float) -> None:
    with pytest.raises(ValidationError) as exc_info:
        PoleSpec(delta_eps=bad_float, tau_s=1e-12)
    assert exc_info.value.errors()[0]["loc"] == ("delta_eps",)


@pytest.mark.parametrize(
    "bad_path",
    [
        "C:/x.step",
        "/abs/x.step",
        "../x.step",
        "a/../x.step",
        "a\\b.step",
        "",
        "./x.step",
        "~/x.step",
        "a//b.step",
        "a\x00b.step",
    ],
)
def test_project_rel_path_rejects_unsafe_paths(bad_path: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        ImportCadNode(
            id=uuid7(90),
            name="cad",
            format="step",
            file_rel_path=bad_path,
        )
    assert exc_info.value.errors()[0]["loc"] == ("file_rel_path",)


def test_project_rel_path_accepts_valid_relative_path() -> None:
    node = ImportCadNode(
        id=uuid7(91),
        name="cad",
        format="step",
        file_rel_path="imports/part.step",
    )
    assert node.file_rel_path == "imports/part.step"


def test_json_schemas_for_int_key_maps_and_geometry_dag() -> None:
    voxel_schema = VoxelPhantomNode.model_json_schema()
    tissue_prop = voxel_schema["properties"]["tissue_material_map"]
    assert tissue_prop["type"] == "object"
    # CD-056: every exported pattern ends in ``$(?!\n)``; tissue labels keep the signed rule.
    assert tissue_prop["propertyNames"] == {"pattern": "^(0|-?[1-9][0-9]*)$(?!\\n)"}
    assert "additionalProperties" in tissue_prop

    face_schema = TypeAdapter(FaceMap).json_schema()
    assert face_schema["type"] == "object"
    # CD-052: face ids are glTF ``_FACE_ID`` values (UNSIGNED_INT), so no minus sign.
    assert face_schema["propertyNames"] == {"pattern": "^(0|[1-9][0-9]*)$(?!\\n)"}
    assert "$ref" in face_schema["additionalProperties"]

    dag_schema = GeometryDAG.model_json_schema()
    nodes_items = dag_schema["properties"]["nodes"]["items"]
    assert nodes_items["discriminator"]["propertyName"] == "kind"


def test_models_source_hygiene_no_solver_imports_or_eval_exec() -> None:
    source = Path(models.__file__).read_text(encoding="utf-8")
    forbidden_import_tokens = (
        "emerge",
        "gmsh",
        "openems",
        "nec2c",
        "palace",
        "CSXCAD",
        "ctypes",
        "importlib",
    )
    for line in source.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("import ", "from ")):
            for token in forbidden_import_tokens:
                assert token not in stripped, (
                    f"Forbidden import token {token!r} found in line: {line!r}"
                )
    assert "eval(" not in source
    assert "exec(" not in source


# ---------------------------------------------------------------------------
# 1R interim review (2026-12-14): frozen-contract pins and regression tests.
#
# The tables below are written out by hand from master plan 5.2 and the CD
# rows, not read from the implementation. A change to a field name, field
# order, type, default, enum member or key vocabulary must fail here even after
# the schemas, TypeScript and fixtures have been regenerated.
# ---------------------------------------------------------------------------

REQUIRED = "<required>"


def _metadata_tag(metadata: tuple[Any, ...]) -> str | None:
    for item in metadata:
        func = getattr(item, "func", None)
        if func is models._validate_project_rel_path:
            return "ProjectRelPath"
        if func is models._validate_run_id:
            return "RunId"
        if func is models._validate_project_name:
            return "ProjectName"
        if func is models.normalize_int_keys:
            return "IntKeyMap"
        if isinstance(item, UuidVersion):
            return f"UuidV{item.uuid_version}"
    return None


def _shape(annotation: Any, metadata: tuple[Any, ...] = ()) -> str:
    """Spell a field annotation as a short, stable text for the frozen table."""
    origin = get_origin(annotation)
    if origin is Annotated:
        base, *inner = get_args(annotation)
        return _shape(base, tuple(inner) + tuple(metadata))
    tag = _metadata_tag(metadata)
    if tag == "IntKeyMap":
        key_type, value_type = get_args(annotation)
        assert key_type is int
        return f"IntKeyMap[{_shape(value_type)}]"
    if tag is not None:
        return tag
    discriminators = [
        item.discriminator
        for item in metadata
        if isinstance(item, FieldInfo) and item.discriminator
    ]
    if discriminators:
        members = " | ".join(_shape(arg) for arg in get_args(annotation))
        return f"Discriminated[{discriminators[0]}: {members}]"
    if origin is Literal:
        return "Literal[" + ", ".join(repr(value) for value in get_args(annotation)) + "]"
    if origin in (Union, types.UnionType):
        return " | ".join(_shape(arg) for arg in get_args(annotation))
    if origin is tuple:
        return "tuple[" + ", ".join(_shape(arg) for arg in get_args(annotation)) + "]"
    if origin is list:
        return "list[" + _shape(get_args(annotation)[0]) + "]"
    if origin is dict:
        key_type, value_type = get_args(annotation)
        return f"dict[{_shape(key_type)}, {_shape(value_type)}]"
    if annotation is type(None):
        return "None"
    if isinstance(annotation, type):
        return annotation.__name__
    raise AssertionError(f"unhandled annotation {annotation!r}")


def _field_rows(model: type[pydantic.BaseModel]) -> list[tuple[str, str, Any]]:
    rows: list[tuple[str, str, Any]] = []
    for name, field in model.model_fields.items():
        if field.is_required():
            default: Any = REQUIRED
        else:
            default = field.get_default(call_default_factory=True)
            if isinstance(default, pydantic.BaseModel):
                default = default.model_dump(mode="json")
        rows.append((name, _shape(field.annotation, tuple(field.metadata)), default))
    return rows


_NODE_BASE_ROWS: list[tuple[str, str, Any]] = [
    ("id", "UuidV7", REQUIRED),
    ("name", "str", REQUIRED),
    ("material_id", "UuidV7 | None", None),
    ("visible", "bool", True),
    ("priority", "int", 0),
]
_VERSION_ROW: tuple[str, str, Any] = ("schema_version", "Literal['1.0.1']", "1.0.1")
_ENGINES = "Literal['emerge', 'openems', 'nec2c', 'palace_local', 'palace_ssh']"
_EXPR_TRIPLE = "tuple[float | str, float | str, float | str] | None"

FROZEN_MODEL_FIELDS: dict[str, list[tuple[str, str, Any]]] = {
    "UnitsDisplayConfig": [
        ("length", "Literal['m', 'cm', 'mm', 'um', 'mil', 'in']", "mm"),
        ("frequency", "Literal['Hz', 'kHz', 'MHz', 'GHz']", "GHz"),
        ("angle", "Literal['rad', 'deg']", "deg"),
    ],
    "ProjectManifest": [
        _VERSION_ROW,
        ("project_id", "UuidV7", REQUIRED),
        ("name", "ProjectName", REQUIRED),  # CD-057
        ("domain_profile", "Literal['rf_3d', 'pcb_rfic', 'bio_sar', 'emc_emi']", REQUIRED),
        ("active_solver", _ENGINES, REQUIRED),
        (
            "units_display",
            "UnitsDisplayConfig",
            {"length": "mm", "frequency": "GHz", "angle": "deg"},
        ),
        ("created_at", "AwareDatetime", REQUIRED),
    ],
    "ParameterEntry": [
        ("id", "UuidV7", REQUIRED),
        ("name", "str", REQUIRED),
        ("expression", "str", REQUIRED),
        ("evaluated_si", "float", REQUIRED),
        ("display_unit", "str", REQUIRED),
        ("description", "str", ""),
    ],
    "ParameterTable": [_VERSION_ROW, ("parameters", "list[ParameterEntry]", [])],
    "BoundingBoxSI": [
        ("min_m", "tuple[float, float, float]", REQUIRED),
        ("max_m", "tuple[float, float, float]", REQUIRED),
    ],
    "TopologicalRef": [
        ("node_id", "UuidV7", REQUIRED),
        ("selector_kind", "Literal['semantic_tag', 'geometric_signature']", REQUIRED),
        ("semantic_tag", "str | None", None),
        ("centroid_si", "tuple[float, float, float]", REQUIRED),
        ("normal_si", "tuple[float, float, float]", REQUIRED),
        ("area_si", "float", REQUIRED),
    ],
    "GeometryNodeBase": list(_NODE_BASE_ROWS),
    "PrimitiveNode": [
        *_NODE_BASE_ROWS,
        ("kind", "Literal['primitive']", "primitive"),
        (
            "primitive_type",
            "Literal['box', 'cylinder', 'cone', 'sphere', 'wire_segment', 'polygon_extrude']",
            REQUIRED,
        ),
        ("params", "dict[str, float | str]", REQUIRED),
    ],
    "BooleanNode": [
        *_NODE_BASE_ROWS,
        ("kind", "Literal['boolean']", "boolean"),
        ("operation", "Literal['union', 'cut', 'intersect']", REQUIRED),
        ("target_id", "UuidV7", REQUIRED),
        ("tool_ids", "list[UuidV7]", REQUIRED),
    ],
    "TransformNode": [
        *_NODE_BASE_ROWS,
        ("kind", "Literal['transform']", "transform"),
        ("target_id", "UuidV7", REQUIRED),
        (
            "transform_type",
            "Literal['translate', 'rotate', 'mirror', 'linear_array']",
            REQUIRED,
        ),
        ("translation_m", _EXPR_TRIPLE, None),
        ("rotation_axis", "tuple[float, float, float] | None", None),
        ("rotation_angle_deg", "float | str | None", None),
        ("array_count", "int | None", None),
        ("array_spacing_m", _EXPR_TRIPLE, None),
    ],
    "ImportCadNode": [
        *_NODE_BASE_ROWS,
        ("kind", "Literal['import_cad']", "import_cad"),
        ("format", "Literal['step', 'iges', 'stl']", REQUIRED),
        ("file_rel_path", "ProjectRelPath", REQUIRED),
        ("scale_to_m", "float", 1.0),
    ],
    "ImportEdaNode": [
        *_NODE_BASE_ROWS,
        ("kind", "Literal['import_eda']", "import_eda"),
        ("format", "Literal['kicad_pcb', 'gdsii']", REQUIRED),
        ("file_rel_path", "ProjectRelPath", REQUIRED),
        ("stackup_ref", "ProjectRelPath | None", None),  # CD-047
        ("conductors_as_sheets", "bool", True),
        ("sheet_thickness_override_m", "float | None", None),
    ],
    "VoxelPhantomNode": [
        *_NODE_BASE_ROWS,
        ("kind", "Literal['voxel_phantom']", "voxel_phantom"),
        ("format", "Literal['nifti', 'hdf5', 'raw']", REQUIRED),
        ("file_rel_path", "ProjectRelPath", REQUIRED),
        ("voxel_pitch_m", "tuple[float, float, float]", REQUIRED),
        ("tissue_material_map", "IntKeyMap[UuidV7]", REQUIRED),
    ],
    "GeometryDAG": [
        _VERSION_ROW,
        (
            "nodes",
            "list[Discriminated[kind: PrimitiveNode | BooleanNode | TransformNode"
            " | ImportCadNode | ImportEdaNode | VoxelPhantomNode]]",
            [],
        ),
    ],
    "PoleSpec": [
        ("delta_eps", "float", REQUIRED),
        ("tau_s", "float", REQUIRED),
        ("alpha", "float", 0.0),
    ],
    "MaterialSpec": [
        ("id", "UuidV7", REQUIRED),
        ("name", "str", REQUIRED),
        (
            "kind",
            "Literal['pec', 'pmc', 'isotropic', 'dispersive_debye',"
            " 'dispersive_cole_cole', 'sheet_impedance']",
            REQUIRED,
        ),
        ("eps_r", "float", 1.0),
        ("mu_r", "float", 1.0),
        ("sigma_s_m", "float", 0.0),
        ("tan_d", "float", 0.0),
        ("density_kg_m3", "float | None", None),
        ("dispersive_poles", "list[PoleSpec]", []),
    ],
    "MaterialLibrary": [_VERSION_ROW, ("materials", "list[MaterialSpec]", [])],
    "StackupLayer": [
        ("id", "UuidV7", REQUIRED),
        ("name", "str", REQUIRED),
        ("kind", "Literal['conductor', 'dielectric', 'via_drill']", REQUIRED),
        ("thickness_m", "float", REQUIRED),
        ("z_bottom_m", "float", REQUIRED),
        ("material_id", "UuidV7", REQUIRED),
        ("source_layer_name", "str | None", None),
    ],
    "StackupSpec": [_VERSION_ROW, ("layers", "list[StackupLayer]", REQUIRED)],
    "PortSpec": [
        ("id", "UuidV7", REQUIRED),
        ("name", "str", REQUIRED),
        (
            "kind",
            "Literal['waveport', 'lumped_port', 'voltage_gap_wire', 'plane_wave']",
            REQUIRED,
        ),
        ("target", "TopologicalRef", REQUIRED),
        ("z0_target_ohm", "float", 50.0),
        ("mode_count", "int", 1),
        ("voltage_v", "float", 1.0),
        ("phase_deg", "float", 0.0),
        ("incidence_direction_si", "tuple[float, float, float] | None", None),
        ("polarization_si", "tuple[float, float, float] | None", None),
    ],
    "BoundarySpec": [
        ("id", "UuidV7", REQUIRED),
        ("name", "str", REQUIRED),
        (
            "kind",
            "Literal['pml', 'mur_abc', 'pec', 'pmc', 'impedance', 'periodic']",
            REQUIRED,
        ),
        ("assigned_faces", "list[TopologicalRef]", []),
        ("pml_layers", "int", 8),
    ],
    "ProbeSpec": [
        ("id", "UuidV7", REQUIRED),
        ("name", "str", REQUIRED),
        (
            "kind",
            "Literal['e_field_point', 'h_field_point', 'field_box_3d', 'nf2ff_box', 'sar_box']",
            REQUIRED,
        ),
        ("position_si", "tuple[float, float, float] | None", None),
        ("bbox_si", "BoundingBoxSI | None", None),
        ("sar_mass_g", "Literal[1, 10] | None", None),
    ],
    "ExcitationBoundarySetup": [
        _VERSION_ROW,
        ("ports", "list[PortSpec]", []),
        ("boundaries", "list[BoundarySpec]", []),
        ("probes", "list[ProbeSpec]", []),
    ],
    "SolverConfig": [
        _VERSION_ROW,
        ("engine", _ENGINES, REQUIRED),
        (
            "analysis_type",
            "Literal['driven_frequency', 'eigenmode', 'time_domain_broadband']",
            REQUIRED,
        ),
        ("f_start_hz", "float", REQUIRED),
        ("f_stop_hz", "float", REQUIRED),
        ("f_points", "int", REQUIRED),
        ("adaptive_sweep", "bool", True),
        ("mesh_settings", "dict[str, float | int | str | bool]", {}),
        (
            "hardware",
            "dict[str, int | str | None]",
            {"threads": 0, "gpu_backend": "auto", "ssh_profile_id": None},
        ),
    ],
    "PostProcessConfig": [
        _VERSION_ROW,
        ("touchstone_export", "bool", True),
        ("smith_chart", "bool", True),
        ("nf2ff_3d_pattern", "bool", False),
        ("sar_averaging", "Literal['ieee_1528_1g', 'ieee_1528_10g'] | None", None),
        (
            "emc_limit_mask",
            "Literal['cispr32_class_a', 'cispr32_class_b', 'fcc_part15_class_b'] | None",
            None,
        ),
        ("measurement_distance_m", "float", 3.0),
    ],
    "RunMetadata": [
        _VERSION_ROW,  # CD-061
        ("run_id", "RunId", REQUIRED),
        ("timestamp", "AwareDatetime", REQUIRED),
        ("solver_engine", _ENGINES, REQUIRED),  # CD-057
        ("solver_version", "str", REQUIRED),
        ("platform", "str", REQUIRED),
        ("mesh_settings_hash", "str | None", None),
        ("status", "Literal['completed', 'failed', 'cancelled', 'oom_killed']", REQUIRED),
        ("wall_time_s", "float", REQUIRED),
        ("peak_rss_mb", "float | None", REQUIRED),  # CD-057: required, null when not measured
        ("exit_code", "int", REQUIRED),
    ],
    "PackageManifest": [
        ("package_id", "str", REQUIRED),
        ("version", "str", REQUIRED),
        ("name", "str", REQUIRED),
        (
            "kind",
            "Literal['parametric_model', 'material_library', 'pdk_stackup', 'benchmark_case']",
            REQUIRED,
        ),
        ("author", "str", REQUIRED),
        ("sha256", "str", REQUIRED),
        ("ed25519_sig", "str", REQUIRED),
        ("description", "str", REQUIRED),
    ],
}


def _exported_model_names() -> set[str]:
    return {
        name
        for name in models.__all__
        if isinstance(getattr(models, name), type)
        and issubclass(getattr(models, name), pydantic.BaseModel)
        and name != "EMEngineModel"
    }


def test_frozen_table_covers_every_exported_model() -> None:
    assert set(FROZEN_MODEL_FIELDS) == _exported_model_names()


@pytest.mark.parametrize("model_name", sorted(FROZEN_MODEL_FIELDS))
def test_model_fields_types_and_defaults_match_the_frozen_table(model_name: str) -> None:
    """Master plan 5.2 at 1.0.1: names, order, types, required flags, defaults, enums."""
    assert _field_rows(getattr(models, model_name)) == FROZEN_MODEL_FIELDS[model_name]


def test_frozen_enum_members_reject_values_outside_the_set() -> None:
    with pytest.raises(ValidationError):
        ProbeSpec(id=uuid7(1), name="p", kind="sar_box", sar_mass_g=5)
    with pytest.raises(ValidationError):
        BoundarySpec(id=uuid7(2), name="b", kind="absorbing")
    with pytest.raises(ValidationError):
        PostProcessConfig(emc_limit_mask="cispr32_class_c")
    with pytest.raises(ValidationError):
        PostProcessConfig(sar_averaging="ieee_1528_5g")
    with pytest.raises(ValidationError):
        UnitsDisplayConfig(length="km")


# CD-017, written out from the decision row (not from PRIMITIVE_PARAM_TABLE).
_CENTER = frozenset({"center_x_m", "center_y_m", "center_z_m"})
EXPECTED_PRIMITIVE_PARAMS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "box": (frozenset({"size_x_m", "size_y_m", "size_z_m"}), _CENTER),
    "cylinder": (frozenset({"radius_m", "height_m"}), _CENTER),
    "cone": (frozenset({"radius_bottom_m", "radius_top_m", "height_m"}), _CENTER),
    "sphere": (frozenset({"radius_m"}), _CENTER),
    "wire_segment": (
        frozenset(
            {
                "start_x_m",
                "start_y_m",
                "start_z_m",
                "end_x_m",
                "end_y_m",
                "end_z_m",
                "radius_m",
            }
        ),
        frozenset(),
    ),
    "polygon_extrude": (frozenset({"height_m"}), frozenset({"z_base_m"})),
}

# CD-018, written out from the decision row (not from MESH_SETTINGS_TABLE).
_EXPECTED_PALACE_MESH: dict[str, type] = {
    "max_element_size_m": float,
    "min_element_size_m": float,
    "elements_per_wavelength": float,
    "amr_tolerance": float,
    "element_order": int,
    "amr_max_passes": int,
}
EXPECTED_MESH_SETTINGS: dict[str, dict[str, type]] = {
    "emerge": {
        "max_element_size_m": float,
        "min_element_size_m": float,
        "elements_per_wavelength": float,
        "amr_delta_s": float,
        "element_order": int,
        "amr_max_passes": int,
        "curvature_refinement": bool,
    },
    "openems": {
        "cells_per_wavelength": float,
        "max_cell_size_m": float,
        "min_cell_size_m": float,
        "grading_ratio": float,
        "end_criteria_db": float,
        "max_timesteps": int,
        "thirds_rule": bool,
        "coordinate_system": str,
    },
    "nec2c": {"segments_per_wavelength": float, "min_segments_per_wire": int},
    "palace_local": _EXPECTED_PALACE_MESH,
    "palace_ssh": _EXPECTED_PALACE_MESH,
}


def test_cd004_primitive_param_table_equals_the_cd017_vocabulary() -> None:
    actual = {
        primitive_type: (rule.required, rule.optional)
        for primitive_type, rule in PRIMITIVE_PARAM_TABLE.items()
    }
    assert actual == EXPECTED_PRIMITIVE_PARAMS


def test_cd005_mesh_settings_table_equals_the_cd018_vocabulary() -> None:
    assert MESH_SETTINGS_TABLE == EXPECTED_MESH_SETTINGS


_SAMPLE_VALUES: dict[type, Any] = {float: 0.5, int: 3, bool: True, str: "cartesian"}


@pytest.mark.parametrize("engine", sorted(EXPECTED_MESH_SETTINGS))
def test_cd005_every_cd018_key_is_accepted_and_typed(engine: str) -> None:
    settings = {
        key: _SAMPLE_VALUES[expected_type]
        for key, expected_type in EXPECTED_MESH_SETTINGS[engine].items()
    }
    config = SolverConfig(
        engine=engine,
        analysis_type="driven_frequency",
        f_start_hz=1e9,
        f_stop_hz=2e9,
        f_points=3,
        mesh_settings=settings,
    )
    assert config.mesh_settings == settings
    for key, expected_type in EXPECTED_MESH_SETTINGS[engine].items():
        assert type(config.mesh_settings[key]) is expected_type


@pytest.mark.parametrize("primitive_type", sorted(EXPECTED_PRIMITIVE_PARAMS))
def test_cd004_every_cd017_key_is_accepted(primitive_type: str) -> None:
    required, optional = EXPECTED_PRIMITIVE_PARAMS[primitive_type]
    params: dict[str, float | str] = {key: 0.01 for key in required | optional}
    if primitive_type == "polygon_extrude":
        params.update(
            {"x0_m": 0.0, "y0_m": 0.0, "x1_m": 1.0, "y1_m": 0.0, "x2_m": 0.0, "y2_m": 1.0}
        )
    node = PrimitiveNode(
        id=uuid7(40), name="n", primitive_type=primitive_type, params=params
    )
    assert node.params == params
    for key in sorted(optional):
        without = {name: value for name, value in params.items() if name != key}
        PrimitiveNode(id=uuid7(41), name="n", primitive_type=primitive_type, params=without)


# --- CD-043: the generated JSON Schema agrees with Pydantic -----------------

_GENERATED_JSON_DIR = Path(models.__file__).resolve().parent / "generated" / "json"


def _disk_schema(filename: str) -> dict[str, Any]:
    return json.loads((_GENERATED_JSON_DIR / filename).read_text(encoding="utf-8"))


_NODE_CLASS_NAMES = (
    "PrimitiveNode",
    "BooleanNode",
    "TransformNode",
    "ImportCadNode",
    "ImportEdaNode",
    "VoxelPhantomNode",
)


def test_geometry_node_kind_is_required_in_pydantic_and_json_schema() -> None:
    schema = _disk_schema("geometry.schema.json")
    fresh = GeometryDAG.model_json_schema(mode="validation")
    for class_name in _NODE_CLASS_NAMES:
        assert "kind" in schema["$defs"][class_name]["required"], class_name
        assert "kind" in fresh["$defs"][class_name]["required"], class_name

    validator = Draft202012Validator(schema)
    for node in _all_geometry_nodes():
        good = GeometryDAG(nodes=[node]).model_dump(mode="json")
        validator.validate(good)
        GeometryDAG.model_validate(good)

        without_kind = json.loads(json.dumps(good))
        del without_kind["nodes"][0]["kind"]
        assert list(validator.iter_errors(without_kind)), type(node).__name__
        with pytest.raises(ValidationError) as exc_info:
            GeometryDAG.model_validate(without_kind)
        assert exc_info.value.errors()[0]["type"] == "union_tag_not_found"


def test_cd006_plane_wave_rule_is_mirrored_in_the_json_schema() -> None:
    validator = Draft202012Validator(_disk_schema("setup.schema.json"))
    port = PortSpec(
        id=uuid7(50),
        name="pw",
        kind="plane_wave",
        target=_sample_topo_ref(),
        incidence_direction_si=(0.0, 0.0, -1.0),
        polarization_si=(1.0, 0.0, 0.0),
    ).model_dump(mode="json")
    validator.validate({"ports": [port]})

    for missing in ("incidence_direction_si", "polarization_si"):
        for variant in ("absent", "null"):
            bad = json.loads(json.dumps(port))
            if variant == "absent":
                del bad[missing]
            else:
                bad[missing] = None
            assert list(validator.iter_errors({"ports": [bad]})), (missing, variant)
            with pytest.raises(ValidationError):
                PortSpec.model_validate(bad)

    lumped = json.loads(json.dumps(port))
    lumped["kind"] = "lumped_port"
    del lumped["incidence_direction_si"]
    del lumped["polarization_si"]
    validator.validate({"ports": [lumped]})
    PortSpec.model_validate(lumped)


def test_cd008_semantic_tag_rule_is_mirrored_in_the_json_schema() -> None:
    validator = Draft202012Validator(_disk_schema("setup.schema.json"))
    ref = _sample_topo_ref().model_dump(mode="json")

    def boundary(target: dict[str, Any]) -> dict[str, Any]:
        return {
            "boundaries": [
                {"id": str(uuid7(60)), "name": "b", "kind": "pec", "assigned_faces": [target]}
            ]
        }

    validator.validate(boundary(ref))
    for variant in ("absent", "null", "empty"):
        bad = json.loads(json.dumps(ref))
        if variant == "absent":
            del bad["semantic_tag"]
        else:
            bad["semantic_tag"] = None if variant == "null" else ""
        assert list(validator.iter_errors(boundary(bad))), variant
        with pytest.raises(ValidationError):
            TopologicalRef.model_validate(bad)

    signature = json.loads(json.dumps(ref))
    signature["selector_kind"] = "geometric_signature"
    signature["semantic_tag"] = None
    validator.validate(boundary(signature))
    TopologicalRef.model_validate(signature)


# --- CD-034 / CD-043: RunMetadata.run_id is a RunId --------------------------


def _run_metadata_payload(run_id: str) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "timestamp": "2026-12-13T12:00:00Z",
        "solver_engine": "nec2c",
        "solver_version": "1.3",
        "platform": "linux-x86_64",
        "status": "completed",
        "wall_time_s": 1.0,
        "peak_rss_mb": 10.0,
        "exit_code": 0,
    }


@pytest.mark.parametrize(
    "bad_run_id",
    ["../../etc", "a/b", "a\\b", "", ".", "..", "-leading", "run 1", "run\n", "x" * 129],
)
def test_run_metadata_run_id_is_one_safe_path_segment(bad_run_id: str) -> None:
    validator = Draft202012Validator(_disk_schema("metadata.schema.json"))
    validator.validate(_run_metadata_payload("run_001"))
    assert RunMetadata.model_validate(_run_metadata_payload("run_001")).run_id == "run_001"

    with pytest.raises(ValidationError) as exc_info:
        RunMetadata.model_validate(_run_metadata_payload(bad_run_id))
    assert exc_info.value.errors()[0]["loc"] == ("run_id",)
    if bad_run_id != "run\n":
        # Python's "$" also matches before a trailing newline; Pydantic's extra
        # validator rejects it, and ECMA-262 validators reject it by pattern.
        assert list(validator.iter_errors(_run_metadata_payload(bad_run_id)))


# --- CD-044: exact integers where the schema says integer -------------------


@pytest.mark.parametrize("bad_mass", [True, False, 1.0, 10.0, "1", "10", 5, 0])
def test_probe_sar_mass_g_is_an_exact_integer_1_or_10(bad_mass: Any) -> None:
    with pytest.raises(ValidationError) as exc_info:
        ProbeSpec(id=uuid7(70), name="sar", kind="sar_box", sar_mass_g=bad_mass)
    assert exc_info.value.errors()[0]["loc"] == ("sar_mass_g",)


@pytest.mark.parametrize("good_mass", [1, 10, None])
def test_probe_sar_mass_g_accepts_1_10_and_none(good_mass: Any) -> None:
    box = BoundingBoxSI(min_m=(0.0, 0.0, 0.0), max_m=(0.01, 0.01, 0.01))  # CD-052: a box kind needs a box
    probe = ProbeSpec(id=uuid7(71), name="sar", kind="sar_box", bbox_si=box, sar_mass_g=good_mass)
    assert probe.sar_mass_g == good_mass
    assert type(probe.sar_mass_g) is type(good_mass)
    assert ProbeSpec.model_validate_json(probe.model_dump_json()) == probe


@pytest.mark.parametrize("key", ["threads", "gpu_backend", "ssh_profile_id"])
@pytest.mark.parametrize("bad_value", [True, False])
def test_solver_hardware_rejects_booleans(key: str, bad_value: bool) -> None:
    validator = Draft202012Validator(_disk_schema("solver.schema.json"))
    payload = {
        "engine": "emerge",
        "analysis_type": "driven_frequency",
        "f_start_hz": 1e9,
        "f_stop_hz": 2e9,
        "f_points": 3,
        "hardware": {key: bad_value},
    }
    with pytest.raises(ValidationError) as exc_info:
        SolverConfig.model_validate(payload)
    assert exc_info.value.errors()[0]["loc"] == ("hardware",)
    assert list(validator.iter_errors(payload))


# --- CD-042: project-relative paths on Windows ------------------------------

CD042_BAD_PATHS = [
    # ":" anywhere: drive-relative forms and NTFS alternate data streams.
    "1:/x",
    "é:/x",
    "a:b",
    "inside.txt:stream",
    "inside.txt::$DATA",
    "sub/x:y/z",
    # Reserved device names, any case, with an extension or trailing spaces.
    "NUL",
    "nul",
    "sub/NUL",
    "NUL/sub",
    "CON",
    "con.txt",
    "PRN",
    "AUX",
    "aux.h",
    "COM1",
    "COM1.txt",
    "com9",
    "COM0",
    "LPT1",
    "lpt9.log",
    "COM¹",
    "LPT².txt",
    "CONIN$",
    "conout$",
    "NUL .txt",
    "a/NUL.tar.gz",
    # A segment ending in "." or " " names the same file as the trimmed one.
    "inside.txt.",
    "inside.txt ",
    "inside.txt...",
    "a./b",
    "a /b",
    "...",
    ".../secret.txt",
    ".. /secret.txt",
    " ",
    # Control characters.
    "\t",
    "a\nb",
    "x\r\n",
    "a\x1fb",
    "..\n",
    "a/.\n",
    ".\n",
    "a/..\n",
    "outputs\n",
]

CD042_GOOD_PATHS = [
    "imports/part.step",
    "outputs/fields/e_10ghz.bin",
    ".hidden/x",
    "a.b/..c/d..e",
    " leading_space",
    "with space/in name.txt",
    "CONSOLE.txt",
    "nullable.json",
    "COM10",
    "LPT",
    "com",
    "auxiliary/aux_data.bin",
    "runs/run_001/outputs/sar_volume.f32",
    "été/données.json",
]

_ALWAYS_BAD_PATHS = ["", "/abs", "~/x", "a//b", "a\\b", "a\x00b"]


@pytest.mark.parametrize("bad_path", CD042_BAD_PATHS)
def test_cd042_project_rel_path_rejects_windows_escapes_and_aliases(bad_path: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        ImportCadNode(id=uuid7(92), name="cad", format="step", file_rel_path=bad_path)
    assert exc_info.value.errors()[0]["loc"] == ("file_rel_path",)
    assert re.search(models.PROJECT_REL_PATH_JSON_PATTERN, bad_path) is None


@pytest.mark.parametrize("good_path", CD042_GOOD_PATHS)
def test_cd042_project_rel_path_accepts_ordinary_names(good_path: str) -> None:
    node = ImportCadNode(id=uuid7(93), name="cad", format="step", file_rel_path=good_path)
    assert node.file_rel_path == good_path
    assert re.search(models.PROJECT_REL_PATH_JSON_PATTERN, good_path) is not None


def test_cd042_pattern_and_validator_agree_on_an_exhaustive_alphabet() -> None:
    pattern = re.compile(models.PROJECT_REL_PATH_JSON_PATTERN)
    alphabet = ("a", ".", "/", " ", ":", "\n", "N", "u", "L", "~", "\\")
    checked = 0
    for length in range(0, 6):
        for chars in itertools.product(alphabet, repeat=length):
            candidate = "".join(chars)
            try:
                models._validate_project_rel_path(candidate)
                accepted = True
            except ValueError:
                accepted = False
            assert accepted == (pattern.search(candidate) is not None), repr(candidate)
            checked += 1
    assert checked == sum(len(alphabet) ** n for n in range(0, 6))


def test_cd042_pattern_gives_the_same_verdict_in_ecma_262() -> None:
    """CD-032 promises that Python ``re`` and ECMA-262 agree; check it with Node."""
    node = shutil.which("node")
    if node is None:
        pytest.fail("node is not installed; this check must run, not skip")
    samples = CD042_BAD_PATHS + CD042_GOOD_PATHS + _ALWAYS_BAD_PATHS
    script = (
        "const [pattern, samples] = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
        "const re = new RegExp(pattern);"
        "process.stdout.write(JSON.stringify(samples.map((s) => re.test(s))));"
    )
    proc = subprocess.run(
        [node, "-e", script],
        input=json.dumps([models.PROJECT_REL_PATH_JSON_PATTERN, samples]),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    ecma = json.loads(proc.stdout)
    python = [
        re.search(models.PROJECT_REL_PATH_JSON_PATTERN, sample) is not None
        for sample in samples
    ]
    assert ecma == python, [s for s, e, p in zip(samples, ecma, python) if e != p]
    assert python == (
        [False] * len(CD042_BAD_PATHS)
        + [True] * len(CD042_GOOD_PATHS)
        + [False] * len(_ALWAYS_BAD_PATHS)
    )


# --- 1R-13 reopen review (2026-12-14): CD-047 .. CD-057 ----------------------


def _eda(**fields: Any) -> ImportEdaNode:
    return ImportEdaNode(id=uuid7(300), name="eda", format="kicad_pcb",
                         file_rel_path="01_Geometry/imports/board.kicad_pcb", **fields)


@pytest.mark.parametrize("bad_ref", ["../stackup.json", "/abs/stackup.json", "C:/x/stackup.json",
                                     "a\\b.json", "NUL", "x/../y", "", "stackup.json\n", "a:b"])
def test_cd047_stackup_ref_is_a_project_relative_path(bad_ref: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        _eda(stackup_ref=bad_ref)
    assert exc_info.value.errors()[0]["loc"] == ("stackup_ref",)
    schema = ImportEdaNode.model_json_schema()
    assert list(Draft202012Validator(schema).iter_errors(
        {"id": str(uuid7(300)), "name": "eda", "kind": "import_eda", "format": "kicad_pcb",
         "file_rel_path": "a/b.kicad_pcb", "stackup_ref": bad_ref}))


def test_cd047_stackup_ref_accepts_a_path_and_null_and_carries_the_pattern() -> None:
    assert _eda(stackup_ref="01_Geometry/stackup.json").stackup_ref == "01_Geometry/stackup.json"
    assert _eda().stackup_ref is None and _eda(stackup_ref=None).stackup_ref is None
    prop = ImportEdaNode.model_json_schema()["properties"]["stackup_ref"]
    string_branches = [b for b in prop["anyOf"] if b.get("type") == "string"]
    assert [b["pattern"] for b in string_branches] == [models.PROJECT_REL_PATH_JSON_PATTERN]
    for name in ("ImportCadNode", "ImportEdaNode", "VoxelPhantomNode"):
        path_prop = getattr(models, name).model_json_schema()["properties"]["file_rel_path"]
        assert path_prop["pattern"] == models.PROJECT_REL_PATH_JSON_PATTERN, name


def _transform(transform_type: str, **fields: Any) -> TransformNode:
    return TransformNode(id=uuid7(310), name="t", target_id=uuid7(311),
                         transform_type=transform_type, **fields)


@pytest.mark.parametrize("bad_angle", ["90deg", "90 deg", "90\tdeg", "45deg + 1", "1.5708 * 2deg", "3mm", "2 in", "1e1deg"])
def test_cd048_rotation_angle_deg_rejects_a_unit_suffix(bad_angle: str) -> None:
    """A ``_deg`` field holds degrees; ``90deg`` would evaluate to 1.5708 and be read as degrees."""
    with pytest.raises(ValidationError) as exc_info:
        _transform("rotate", rotation_axis=(0.0, 0.0, 1.0), rotation_angle_deg=bad_angle)
    assert exc_info.value.errors()[0]["loc"] == ("rotation_angle_deg",)


@pytest.mark.parametrize("good_angle", [90.0, 90, -45.5, "90", "angle_param", "theta*180/pi", "2*45", "indeg + 1", "sqrt(a) * 3"])
def test_cd048_rotation_angle_deg_accepts_numbers_and_suffix_free_expressions(good_angle: Any) -> None:
    node = _transform("rotate", rotation_axis=(0.0, 0.0, 1.0), rotation_angle_deg=good_angle)
    assert node.rotation_angle_deg == good_angle
    assert TransformNode.model_validate_json(node.model_dump_json()) == node


def test_cd048_unit_suffix_list_is_the_expression_language_list() -> None:
    from emengine.schema.expression import UNIT_FACTORS, evaluate_expression

    assert set(models.UNIT_SUFFIXES) == set(UNIT_FACTORS) and len(models.UNIT_SUFFIXES) == 9
    # The hazard the rule removes: the language turns ``90deg`` into radians.
    assert evaluate_expression("90deg", {}) == pytest.approx(1.5707963267948966)
    for suffix in models.UNIT_SUFFIXES:
        with pytest.raises(ValidationError):
            _transform("rotate", rotation_axis=(1.0, 0.0, 0.0), rotation_angle_deg=f"2{suffix}")


CD049_MISSING = [
    ("translate", {}),
    ("rotate", {"rotation_axis": (0.0, 0.0, 1.0)}),
    ("rotate", {"rotation_angle_deg": 30.0}),
    ("linear_array", {"array_count": 3}),
    ("linear_array", {"array_spacing_m": (0.01, 0.0, 0.0)}),
]


@pytest.mark.parametrize(("transform_type", "fields"), CD049_MISSING)
def test_cd049_transform_requires_the_fields_of_its_type(transform_type: str, fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _transform(transform_type, **fields)
    payload = {"id": str(uuid7(310)), "name": "t", "kind": "transform", "target_id": str(uuid7(311)),
               "transform_type": transform_type,
               **{k: list(v) if isinstance(v, tuple) else v for k, v in fields.items()}}
    assert list(Draft202012Validator(TransformNode.model_json_schema()).iter_errors(payload))


def test_cd049_transform_complete_nodes_validate_in_pydantic_and_json_schema() -> None:
    assert models.TRANSFORM_REQUIRED_FIELDS == {
        "translate": ("translation_m",),
        "rotate": ("rotation_axis", "rotation_angle_deg"),
        "mirror": (),
        "linear_array": ("array_count", "array_spacing_m"),
    }
    assert set(models.TRANSFORM_REQUIRED_FIELDS) == set(
        get_args(TransformNode.model_fields["transform_type"].annotation))
    good = [
        _transform("translate", translation_m=(0.0, "dx", 0.001)),
        _transform("rotate", rotation_axis=(0.0, 0.0, 2.0), rotation_angle_deg=90.0),
        _transform("linear_array", array_count=1, array_spacing_m=("pitch", 0.0, 0.0)),
        _transform("mirror"),  # no plane data in 1.0.1; project/validate answers UNSUPPORTED_FEATURE
    ]
    validator = Draft202012Validator(TransformNode.model_json_schema())
    for node in good:
        assert not list(validator.iter_errors(node.model_dump(mode="json")))


def test_cd049_array_count_zero_axis_and_blank_expressions_are_rejected() -> None:
    for count in (0, -1):
        with pytest.raises(ValidationError):
            _transform("linear_array", array_count=count, array_spacing_m=(0.01, 0.0, 0.0))
    with pytest.raises(ValidationError):
        _transform("rotate", rotation_axis=(0.0, 0.0, 0.0), rotation_angle_deg=90.0)
    # An axis that the canonical writer rounds to (0, 0, 0) is the zero vector on
    # disk, so it is refused as well (CD-049 with CD-009); a written file reloads.
    for tiny in ((1e-13, 0.0, 0.0), (0.0, -4e-13, 4e-13)):
        with pytest.raises(ValidationError, match="zero vector"):
            _transform("rotate", rotation_axis=tiny, rotation_angle_deg=90.0)
    smallest = _transform("rotate", rotation_axis=(1e-12, 0.0, 0.0), rotation_angle_deg=90.0)
    assert TransformNode.model_validate(serialize.loads(serialize.dumps(smallest))) == smallest
    for blank in ("", " ", "\t"):
        with pytest.raises(ValidationError):
            _transform("translate", translation_m=(blank, 0.0, 0.0))
        with pytest.raises(ValidationError):
            _transform("linear_array", array_count=2, array_spacing_m=(0.0, blank, 0.0))
        with pytest.raises(ValidationError):
            _transform("rotate", rotation_axis=(0.0, 0.0, 1.0), rotation_angle_deg=blank)
    # The empty string is also refused by the JSON Schema (minLength 1 on the string branch).
    payload = _transform("translate", translation_m=(0.0, 0.0, 0.0)).model_dump(mode="json")
    payload["translation_m"] = ["", 0.0, 0.0]
    assert list(Draft202012Validator(TransformNode.model_json_schema()).iter_errors(payload))


@pytest.mark.parametrize("kind", ["e_field_point", "h_field_point"])
def test_cd052_point_probe_needs_a_position(kind: str) -> None:
    assert set(models.PROBE_POINT_KINDS) == {"e_field_point", "h_field_point"}
    with pytest.raises(ValidationError):
        ProbeSpec(id=uuid7(320), name="p", kind=kind)
    probe = ProbeSpec(id=uuid7(320), name="p", kind=kind, position_si=(0.0, 0.0, 0.1))
    validator = Draft202012Validator(ProbeSpec.model_json_schema())
    assert not list(validator.iter_errors(probe.model_dump(mode="json")))
    assert list(validator.iter_errors({"id": str(uuid7(320)), "name": "p", "kind": kind}))


@pytest.mark.parametrize("kind", ["field_box_3d", "nf2ff_box", "sar_box"])
def test_cd052_box_probe_needs_a_box(kind: str) -> None:
    assert set(models.PROBE_BOX_KINDS) == {"field_box_3d", "nf2ff_box", "sar_box"}
    assert set(models.PROBE_POINT_KINDS) | set(models.PROBE_BOX_KINDS) == set(
        get_args(ProbeSpec.model_fields["kind"].annotation))
    with pytest.raises(ValidationError):
        ProbeSpec(id=uuid7(321), name="p", kind=kind, position_si=(0.0, 0.0, 0.0))
    box = BoundingBoxSI(min_m=(-1.0, -1.0, -1.0), max_m=(1.0, 1.0, 1.0))
    probe = ProbeSpec(id=uuid7(321), name="p", kind=kind, bbox_si=box)
    validator = Draft202012Validator(ProbeSpec.model_json_schema())
    assert not list(validator.iter_errors(probe.model_dump(mode="json")))
    assert list(validator.iter_errors({"id": str(uuid7(321)), "name": "p", "kind": kind}))


def test_cd052_bounding_box_min_must_not_exceed_max() -> None:
    for axis in range(3):
        low, high = [0.0, 0.0, 0.0], [1.0, 1.0, 1.0]
        low[axis] = 2.0
        with pytest.raises(ValidationError):
            BoundingBoxSI(min_m=tuple(low), max_m=tuple(high))
    flat = BoundingBoxSI(min_m=(0.0, 0.0, 0.5), max_m=(1.0, 1.0, 0.5))  # a sheet has zero extent
    assert flat.min_m[2] == flat.max_m[2]


@pytest.mark.parametrize("bad_key", ["-1", "-0", "01", "1.0", "+1", " 1", "1\n", ""])
def test_cd052_face_map_keys_are_non_negative_integers(bad_key: str) -> None:
    ref = {"node_id": str(uuid7(330)), "selector_kind": "semantic_tag", "semantic_tag": "top",
           "centroid_si": [0.0, 0.0, 0.0], "normal_si": [0.0, 0.0, 1.0], "area_si": 1.0}
    adapter = TypeAdapter(FaceMap)
    assert adapter.validate_python({"0": ref, "17": ref}).keys() == {0, 17}
    with pytest.raises(ValidationError):
        adapter.validate_python({bad_key: ref})
    assert re.search(models.FACE_ID_JSON_PATTERN, bad_key) is None
    with pytest.raises(ValidationError):
        adapter.validate_python({-1: ref})
    # Tissue labels are label values of a voxel file and keep the signed rule (CD-019).
    phantom = VoxelPhantomNode(id=uuid7(331), name="v", format="nifti", file_rel_path="p/h.nii",
                               voxel_pitch_m=(0.001, 0.001, 0.001), tissue_material_map={"-1": uuid7(332)})
    assert set(phantom.tissue_material_map) == {-1}


def _plan_capability_rows() -> dict[str, list[str]]:
    """Master plan section 4.1 table from the plan extract: row title -> the four engine cells."""
    plan = Path(__file__).resolve().parents[3] / "plan" / "changes" / "source-extracts" / "EMEngine_Master_Plan.txt"
    text = plan.read_text(encoding="utf-8")
    section = text.split("4.1 Normative Solver Capability Matrix", 1)[1].split("4.2 Physics", 1)[0]
    rows = [[cell.strip() for cell in line.split(" | ")] for line in section.splitlines() if " | " in line]
    assert rows[0] == ["Feature / Kind", "emerge", "openems", "nec2c", "palace_local / palace_ssh"]
    assert [row[0] for row in rows[1:]] == ["Analysis Types", "Geometry Kinds", "Material Kinds", "Port Kinds"]
    assert all(len(row) == 5 for row in rows)
    return {row[0]: row[1:] for row in rows[1:]}


def test_cd053_capability_matrix_shape_and_literals() -> None:
    matrix = models.CAPABILITY_MATRIX
    engines = set(get_args(SolverConfig.model_fields["engine"].annotation))
    assert set(matrix) == engines and len(engines) == 5
    literal_sets = {
        "analysis_types": set(get_args(SolverConfig.model_fields["analysis_type"].annotation)),
        "geometry_kinds": {"primitive", "boolean", "transform", "import_cad", "import_eda", "voxel_phantom"},
        "primitive_types": set(get_args(PrimitiveNode.model_fields["primitive_type"].annotation)),
        "material_kinds": set(get_args(MaterialSpec.model_fields["kind"].annotation)),
        "port_kinds": set(get_args(PortSpec.model_fields["kind"].annotation)),
    }
    assert literal_sets["geometry_kinds"] == {
        get_args(member.model_fields["kind"].annotation)[0] for member in get_args(get_args(GeometryNode)[0])}
    for engine, row in matrix.items():
        assert set(row) == set(literal_sets), engine
        for column, values in row.items():
            assert values and len(set(values)) == len(values)
            assert set(values) <= literal_sets[column], (engine, column)
    # Every literal is offered by at least one engine, so no value is dead.
    for column, literals in literal_sets.items():
        assert set().union(*(set(row[column]) for row in matrix.values())) == literals, column
    # The cells of master plan 4.1, spelt with the contract's literals.
    assert matrix["emerge"]["analysis_types"] == ("driven_frequency", "eigenmode")
    assert matrix["openems"]["analysis_types"] == ("time_domain_broadband",)
    assert matrix["nec2c"]["analysis_types"] == ("driven_frequency",)
    assert set(matrix["palace_local"]["analysis_types"]) == literal_sets["analysis_types"]
    assert matrix["nec2c"]["geometry_kinds"] == ("primitive",)
    assert matrix["nec2c"]["primitive_types"] == ("wire_segment",)
    assert matrix["nec2c"]["material_kinds"] == ("pec",)
    assert set(matrix["nec2c"]["port_kinds"]) == {"voltage_gap_wire", "plane_wave"}
    assert "voxel_phantom" in matrix["openems"]["geometry_kinds"]
    assert all("voxel_phantom" not in matrix[e]["geometry_kinds"] for e in engines - {"openems"})
    assert set(matrix["openems"]["material_kinds"]) == {
        "pec", "pmc", "isotropic", "dispersive_debye", "dispersive_cole_cole"}
    for engine in ("emerge", "palace_local", "palace_ssh"):
        assert set(matrix[engine]["material_kinds"]) == {"pec", "pmc", "isotropic", "sheet_impedance"}
        assert set(matrix[engine]["port_kinds"]) == {"waveport", "lumped_port", "plane_wave"}
    assert matrix["palace_local"] == matrix["palace_ssh"]
    assert all("voltage_gap_wire" not in matrix[e]["port_kinds"] for e in engines - {"nec2c"})


def test_cd053_capability_matrix_follows_the_master_plan_table() -> None:
    """Read section 4.1 of the plan extract and compare every cell, literal by literal."""
    rows = _plan_capability_rows()
    matrix = models.CAPABILITY_MATRIX
    engine_columns = (("emerge",), ("openems",), ("nec2c",), ("palace_local", "palace_ssh"))
    columns = {"Analysis Types": "analysis_types", "Geometry Kinds": "geometry_kinds",
               "Material Kinds": "material_kinds", "Port Kinds": "port_kinds"}
    all_literals = {key: set().union(*(set(row[key]) for row in matrix.values())) for key in columns.values()}
    compared = 0
    for title, key in columns.items():
        for cell, engines in zip(rows[title], engine_columns, strict=True):
            named = {literal for literal in all_literals[key]
                     if re.search(rf"(?<![a-z_]){re.escape(literal)}(?![a-z_])", cell)}
            for engine in engines:
                if (title, engine) == ("Geometry Kinds", "nec2c"):
                    # The plan cell names a primitive type, not a node kind.
                    assert cell == "wire_segment only"
                    assert matrix[engine]["geometry_kinds"] == ("primitive",)
                    assert matrix[engine]["primitive_types"] == ("wire_segment",)
                else:
                    assert set(matrix[engine][key]) == named, (title, engine, cell)
                compared += 1
    assert compared == 4 * 5
    # The two plan cells that have no contract literal (recorded in CD-051 and CD-053).
    assert "dispersive via frequency table" in rows["Material Kinds"][0]
    assert "finite-conductivity wires" in rows["Material Kinds"][2]


def test_cd053_coordinate_system_is_a_closed_list() -> None:
    assert models.MESH_SETTING_STRING_VALUES == {"coordinate_system": ("cartesian", "cylindrical")}
    string_settings = {key for table in MESH_SETTINGS_TABLE.values() for key, tp in table.items() if tp is str}
    assert string_settings == set(models.MESH_SETTING_STRING_VALUES), "every string setting has a value list"

    def solver(value: Any) -> SolverConfig:
        return SolverConfig(engine="openems", analysis_type="time_domain_broadband", f_start_hz=1e9,
                            f_stop_hz=2e9, f_points=11, mesh_settings={"coordinate_system": value})

    for value in ("cartesian", "cylindrical"):
        assert solver(value).mesh_settings["coordinate_system"] == value
    for value in ("spherical", "Cartesian", "", "cartesian "):
        with pytest.raises(ValidationError):
            solver(value)


CD055_ID = "0193a8b2-0000-7000-9234-56789abcdef0"


@pytest.mark.parametrize("spelling", [
    CD055_ID.upper(), CD055_ID.replace("-", ""), "{" + CD055_ID + "}", "urn:uuid:" + CD055_ID,
    CD055_ID + "\n", " " + CD055_ID, CD055_ID[:-1] + "A", bytes.fromhex(CD055_ID.replace("-", "")),
])
def test_cd055_uuid_fields_accept_one_text_form_only(spelling: Any) -> None:
    def entry(value: Any) -> ParameterEntry:
        return ParameterEntry(id=value, name="a", expression="1", evaluated_si=1.0, display_unit="")

    assert str(entry(CD055_ID).id) == CD055_ID and entry(UUID(CD055_ID)).id == UUID(CD055_ID)
    with pytest.raises(ValidationError):
        entry(spelling)
    if isinstance(spelling, str):
        assert re.search(models.UUID7_JSON_PATTERN, spelling) is None
    assert re.search(models.UUID7_JSON_PATTERN, CD055_ID) is not None


def test_cd055_uuid_pattern_fixes_version_and_variant_and_is_in_the_schema() -> None:
    prop = ParameterEntry.model_json_schema()["properties"]["id"]
    assert prop == {"format": "uuid7", "pattern": models.UUID7_JSON_PATTERN, "title": "Id", "type": "string"}
    adapter = TypeAdapter(models.UuidV7)
    samples = [str(uuid7(n)) for n in range(4)] + [
        "0193a8b2-0000-4000-9234-56789abcdef0",  # version 4
        "0193a8b2-0000-7000-1234-56789abcdef0",  # variant bits 00
        "0193a8b2-0000-7000-c234-56789abcdef0",  # variant bits 11
        str(uuid.uuid4()), "00000000-0000-0000-0000-000000000000",
    ]
    for sample in samples:
        by_pattern = re.search(models.UUID7_JSON_PATTERN, sample) is not None
        try:
            adapter.validate_python(sample)
            by_pydantic = True
        except ValidationError:
            by_pydantic = False
        assert by_pattern == by_pydantic, sample
    assert [re.search(models.UUID7_JSON_PATTERN, s) is not None for s in samples[:5]] == [True] * 4 + [False]


@pytest.mark.parametrize("bad_name", ["", " x", "x ", ".", "..", "a/b", "a\\b", "a:b", "a*b", 'a"b',
                                      "a<b", "a|b", "a\nb", "x" * 129, "name\n"])
def test_cd057_project_manifest_name_is_the_project_create_name_rule(bad_name: str) -> None:
    def manifest(name: str) -> ProjectManifest:
        return ProjectManifest(project_id=uuid7(340), name=name, domain_profile="rf_3d",
                               active_solver="emerge", created_at=UTC_NOW)

    assert manifest("patch antenna v2").name == "patch antenna v2"
    with pytest.raises(ValidationError) as exc_info:
        manifest(bad_name)
    assert exc_info.value.errors()[0]["loc"] == ("name",)
    schema = ProjectManifest.model_json_schema()
    assert schema["properties"]["name"]["pattern"] == models.PROJECT_NAME_JSON_PATTERN
    payload = manifest("ok").model_dump(mode="json")
    payload["name"] = bad_name
    assert list(Draft202012Validator(schema).iter_errors(payload))


def _metadata(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "run_id": "run_1", "timestamp": "2026-12-14T00:00:00Z", "solver_engine": "openems",
        "solver_version": "1.0", "platform": "win", "status": "failed",
        "wall_time_s": 1.5, "peak_rss_mb": None, "exit_code": 1}
    base.update(changes)
    return base


def test_cd057_run_metadata_matches_the_complete_event_bounds() -> None:
    schema = RunMetadata.model_json_schema()
    validator = Draft202012Validator(schema)
    good = RunMetadata.model_validate(_metadata())
    assert good.peak_rss_mb is None and good.schema_version == SCHEMA_VERSION
    assert RunMetadata.model_validate(_metadata(peak_rss_mb=0.0, wall_time_s=0.0)).peak_rss_mb == 0.0
    assert not list(validator.iter_errors(good.model_dump(mode="json")))
    assert "peak_rss_mb" in schema["required"], "null must be written, the key cannot be left out"
    missing = _metadata()
    del missing["peak_rss_mb"]
    for bad in (_metadata(solver_engine="palace"), _metadata(solver_engine="not-an-engine"),
                _metadata(wall_time_s=-0.1), _metadata(peak_rss_mb=-1.0), missing,
                _metadata(schema_version="1.0.0"), _metadata(timestamp="2026-12-14T00:00:00")):
        with pytest.raises(ValidationError):
            RunMetadata.model_validate(bad)
        assert list(validator.iter_errors(bad)), bad
    engines = set(get_args(RunMetadata.model_fields["solver_engine"].annotation))
    assert engines == set(get_args(SolverConfig.model_fields["engine"].annotation))


def test_cd057_parameter_entry_name_and_expression_stay_free_strings() -> None:
    """Recorded on purpose: the CD-026 rules are PARAM_SYNTAX diagnostics, not schema errors."""
    from emengine.schema.errors import ErrorCode
    from emengine.schema.expression import evaluate_parameter_table

    for name, expression in (("", "1"), ("pi", "1"), ("two words", "1"), ("a", "x" * 2000), ("a", "1 +")):
        entry = ParameterEntry(id=uuid7(350), name=name, expression=expression, evaluated_si=0.0, display_unit="")
        with pytest.raises(Exception) as caught:
            evaluate_parameter_table(ParameterTable(parameters=[entry]))
        assert getattr(caught.value, "code", None) == ErrorCode.PARAM_SYNTAX, (name, expression[:10])
    props = ParameterEntry.model_json_schema()["properties"]
    assert "pattern" not in props["name"] and "maxLength" not in props["expression"]


# The recorded differences between the timestamp pattern and Pydantic (CD-056,
# amended 2026-12-15). Pydantic lax mode (CD-044) reads these; the pattern refuses them.
CD056_PYDANTIC_ONLY_TIMESTAMPS = [
    "2026-12-13 10:00:00Z", "2026-12-13_10:00:00Z", "2026-12-13t10:00:00Z", "2026-12-13T10:00:00z",
    "2026-12-13T10:00:00+0600", "2026-12-13T10:00Z", "2026-12-13T10:00:00,5Z",
    "2026-12-13T10:00:00\u221205:00", "1765620000", 1765620000,
]
# The pattern checks the layout only; Pydantic refuses these calendar and range errors.
CD056_PATTERN_ONLY_TIMESTAMPS = [
    "2026-02-30T10:00:00Z", "2026-12-13T24:00:00Z", "2026-12-13T23:59:60Z", "2026-12-13T10:00:00+25:00",
]


def test_cd056_recorded_timestamp_differences_are_complete_and_exact() -> None:
    adapter = TypeAdapter(models.Timestamp)
    for value in CD056_PYDANTIC_ONLY_TIMESTAMPS:
        assert adapter.validate_python(value).tzinfo is not None, value
        assert not isinstance(value, str) or re.search(models.RFC3339_JSON_PATTERN, value) is None, value
    for text in CD056_PATTERN_ONLY_TIMESTAMPS:
        assert re.search(models.RFC3339_JSON_PATTERN, text) is not None, text
        with pytest.raises(ValidationError):
            adapter.validate_python(text)


def test_cd056_timestamp_pattern_requires_an_offset() -> None:
    prop = ProjectManifest.model_json_schema()["properties"]["created_at"]
    assert prop["format"] == "date-time" and prop["pattern"] == models.RFC3339_JSON_PATTERN
    written = ProjectManifest(project_id=uuid7(360), name="p", domain_profile="rf_3d", active_solver="emerge",
                              created_at=UTC_NOW).model_dump(mode="json")["created_at"]
    good = [written, "2026-12-14T00:00:00Z", "2026-12-14T06:00:00+06:00", "2026-12-14T00:00:00.123456-05:30"]
    bad = ["2026-12-14T00:00:00", "2026-12-14", "2026-12-14T00:00:00Z\n", "2026-12-14 00:00:00Z", "",
           # CD-056: the pattern refuses a lower-case z or t and an offset without a colon.
           "2026-12-14T00:00:00z", "2026-12-14t00:00:00Z", "2026-12-14T00:00:00+0600"]
    for text in good:
        assert re.search(models.RFC3339_JSON_PATTERN, text) is not None, text
        assert TypeAdapter(models.Timestamp).validate_python(text).tzinfo is not None
    for text in bad:
        assert re.search(models.RFC3339_JSON_PATTERN, text) is None, text
    for text in ("2026-12-14T00:00:00", "2026-12-14"):
        with pytest.raises(ValidationError):
            TypeAdapter(models.Timestamp).validate_python(text)
