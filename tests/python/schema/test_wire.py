"""Contract tests for the JSON-RPC wire models in ``emengine.schema.wire`` (v1.0.1).

The example tables below are written in wire form (what a client would see as
JSON): string ``face_map`` keys, lists instead of tuples, UUID strings.
"""

from __future__ import annotations

import copy
import re
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, get_args
from uuid import UUID

import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel, TypeAdapter, ValidationError

from emengine.schema import errors, models, run_contract, serialize, wire
from emengine.schema.errors import Diagnostic, ErrorCode, SchemaInvalidError

# --------------------------------------------------------------------------- #
# Helpers and example data
# --------------------------------------------------------------------------- #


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


U = [str(uuid7(i)) for i in range(12)]
UUID_V4 = "3f2b8c1e-9d4a-4f6b-8a2e-1c5d7e9f0a1b"
STAMP = "2026-12-14T03:45:00+06:00"
RUN_ID = "run_0001"
HOST_DIR = "C:\\Users\\me\\Projects\\patch_2g4"
POSIX_DIR = "/home/me/projects/patch_2g4"
ETAG = "0123456789abcdef" * 4

BBOX = {"min_m": [-0.05, -0.05, 0.0], "max_m": [0.05, 0.05, 0.0016]}


def _topo(n: int) -> dict[str, Any]:
    return {
        "node_id": U[n],
        "selector_kind": "semantic_tag",
        "semantic_tag": f"face_{n}",
        "centroid_si": [0.0, 0.001 * n, 0.0016],
        "normal_si": [0.0, 0.0, 1.0],
        "area_si": 0.0004,
    }


TOPO_SIGNATURE = {
    "node_id": U[2],
    "selector_kind": "geometric_signature",
    "semantic_tag": None,
    "centroid_si": [0.01, 0.0, 0.0],
    "normal_si": [1.0, 0.0, 0.0],
    "area_si": 0.00002,
}
FACE_MAP = {"0": _topo(1), "1": TOPO_SIGNATURE, "17": _topo(3)}

PORT = {
    "id": U[4],
    "name": "Feed",
    "kind": "lumped_port",
    "target": _topo(1),
    "z0_target_ohm": 50.0,
}
MANIFEST = {
    "schema_version": "1.0.1",
    "project_id": U[0],
    "name": "patch_2g4",
    "domain_profile": "rf_3d",
    "active_solver": "openems",
    "units_display": {"length": "mm", "frequency": "GHz", "angle": "deg"},
    "created_at": STAMP,
}
MODULE_PAYLOADS: dict[str, dict[str, Any]] = {
    "parameters": {
        "schema_version": "1.0.1",
        "parameters": [
            {
                "id": U[5],
                "name": "patch_w",
                "expression": "38mm",
                "evaluated_si": 0.038,
                "display_unit": "mm",
            }
        ],
    },
    "geometry": {
        "schema_version": "1.0.1",
        "nodes": [
            {
                "id": U[1],
                "name": "Substrate",
                "kind": "primitive",
                "primitive_type": "box",
                "params": {"size_x_m": 0.1, "size_y_m": "patch_w * 2", "size_z_m": 0.0016},
                "material_id": U[6],
            }
        ],
    },
    "stackup": {
        "schema_version": "1.0.1",
        "layers": [
            {
                "id": U[7],
                "name": "F.Cu",
                "kind": "conductor",
                "thickness_m": 0.000035,
                "z_bottom_m": 0.0016,
                "material_id": U[8],
            }
        ],
    },
    "materials": {
        "schema_version": "1.0.1",
        "materials": [
            {"id": U[6], "name": "FR4", "kind": "isotropic", "eps_r": 4.4, "tan_d": 0.02}
        ],
    },
    "setup": {"schema_version": "1.0.1", "ports": [PORT], "boundaries": [], "probes": []},
    "solver": {
        "schema_version": "1.0.1",
        "engine": "openems",
        "analysis_type": "time_domain_broadband",
        "f_start_hz": 2.0e9,
        "f_stop_hz": 3.0e9,
        "f_points": 201,
        "mesh_settings": {"cells_per_wavelength": 20.0, "max_timesteps": 60000},
    },
    "post": {"schema_version": "1.0.1", "nf2ff_3d_pattern": True},
}

DIAG_WARNING = {
    "code": -32005,
    "severity": "warning",
    "file_rel_path": "04_Mesh_Solver/solver.json",
    "json_pointer": "/mesh_settings",
    "message": "Adaptive sweep is ignored by this engine",
}
DIAG_ERROR = {
    "code": -32001,
    "severity": "error",
    "file_rel_path": "01_Geometry/geometry.json",
    "json_pointer": "/nodes/0/params/size_x_m",
    "node_id": U[1],
    "message": "Input should be a valid number",
    "quick_fix": {"id": "set_default", "title": "Use the default size"},
}
RUN_METADATA = {
    "run_id": RUN_ID,
    "timestamp": STAMP,
    "solver_engine": "openems",
    "solver_version": "0.0.36",
    "platform": "win-amd64",
    "mesh_settings_hash": None,
    "status": "completed",
    "wall_time_s": 84.25,
    "peak_rss_mb": 912.5,
    "exit_code": 0,
}
PACKAGE = {
    "package_id": "org.emengine.materials.rogers",
    "version": "1.2.0",
    "name": "Rogers laminates",
    "kind": "material_library",
    "author": "EMEngine",
    "sha256": "ab" * 32,
    "ed25519_sig": "c2lnbmF0dXJl",
    "description": "RO4003C and RO4350B",
}

METHOD_NAMES_FROZEN = [
    "emengine/health",
    "emengine/project/create",
    "emengine/project/load",
    "emengine/module/save",
    "emengine/project/validate",
    "emengine/geometry/build",
    "emengine/mesh/preview",
    "emengine/eda/import",
    "emengine/solve/start",
    "emengine/solve/cancel",
    "emengine/runs/list",
    "emengine/results/load",
    "emengine/packages/list",
    "emengine/packages/install",
]
NOTIFICATION_NAMES_FROZEN = [
    "emengine/solve/event",
    "emengine/project/diagnostics",
    "emengine/geometry/updated",
]
QUERIES_FROZEN = ["sparam", "radiation", "field_slice", "sar", "emc"]
MODULES_FROZEN = ["parameters", "geometry", "stackup", "materials", "setup", "solver", "post"]
ENGINES_FROZEN = ["emerge", "openems", "nec2c", "palace_local", "palace_ssh"]
DOMAIN_CODES = list(range(-32016, -32000))
PROTOCOL_CODES = [-32700, -32600, -32601, -32602, -32603]

PARAMS_EXAMPLES: dict[str, dict[str, Any]] = {
    "emengine/health": {},
    "emengine/project/create": {
        "target_dir": "C:\\Users\\me\\Projects",
        "name": "patch_2g4",
        "domain_profile": "rf_3d",
        "template_id": "patch_antenna",
    },
    "emengine/project/load": {"project_dir": HOST_DIR},
    "emengine/module/save": {
        "project_dir": HOST_DIR,
        "module": "solver",
        "payload": MODULE_PAYLOADS["solver"],
        "expected_etag": ETAG,
    },
    "emengine/project/validate": {"project_dir": POSIX_DIR},
    "emengine/geometry/build": {"project_dir": HOST_DIR, "changed_node_ids": [U[1], U[2]]},
    "emengine/mesh/preview": {"project_dir": HOST_DIR, "solver_engine": "emerge"},
    "emengine/eda/import": {
        "project_dir": HOST_DIR,
        "file_path": "imports/board.kicad_pcb",
        "format": "kicad_pcb",
        "stackup_preset": "jlcpcb_4layer",
    },
    "emengine/solve/start": {"project_dir": HOST_DIR, "override_solver": "palace_ssh"},
    "emengine/solve/cancel": {"run_id": RUN_ID},
    "emengine/runs/list": {"project_dir": HOST_DIR},
    "emengine/results/load": {
        "project_dir": HOST_DIR,
        "run_id": RUN_ID,
        "query": "field_slice",
        "freq_hz": 2.45e9,
        "plane": "xy",
        "offset_si": 0.0008,
        "component": "e_mag",
    },
    "emengine/packages/list": {"filter": "rogers", "domain": "pcb_rfic"},
    "emengine/packages/install": {
        "package_id": "org.emengine.materials.rogers",
        "version": "1.2.0",
        "target_project_dir": HOST_DIR,
    },
}

PAYLOAD_EXAMPLES: dict[str, dict[str, Any]] = {
    "sparam": {
        "freqs_hz": [2.4e9, 2.45e9, 2.5e9],
        "n_ports": 2,
        "z0_ohm": [50.0, 50.0],
        "s_re": [
            [[-0.1, 0.7], [0.7, -0.12]],
            [[-0.02, 0.9], [0.9, -0.03]],
            [[-0.15, 0.6], [0.6, -0.2]],
        ],
        "s_im": [
            [[0.2, -0.3], [-0.3, 0.21]],
            [[0.01, -0.1], [-0.1, 0.0]],
            [[-0.25, 0.4], [0.4, -0.3]],
        ],
    },
    "radiation": {
        "freq_hz": 2.45e9,
        "theta_rad": [0.0, 0.785398163397, 1.570796326795],
        "phi_rad": [0.0, 3.14159265359],
        "gain_dbi": [[6.5, 6.5], [3.1, 2.9], [-8.0, -9.5]],
        "peak_gain_dbi": 6.5,
        "efficiency": 0.82,
    },
    "field_slice": {
        "freq_hz": 2.45e9,
        "nx": 128,
        "ny": 96,
        "origin_m": [-0.05, -0.05, 0.0008],
        "u_axis_m": [0.1, 0.0, 0.0],
        "v_axis_m": [0.0, 0.1, 0.0],
        "min_val": 0.0,
        "max_val": 1250.5,
        "data_f32_path": "runs/run_0001/outputs/field_xy_2g45.f32",
    },
    "sar": {
        "mass_g": 10,
        "peak_w_kg": 1.37,
        "peak_location_m": [0.0, 0.012, -0.004],
        "volume_f32_path": "runs/run_0001/outputs/sar_10g.f32",
        "dims": [64, 64, 48],
        "bbox_si": {"min_m": [-0.1, -0.1, -0.15], "max_m": [0.1, 0.1, 0.0]},
    },
    "emc": {
        "freqs_hz": [3.0e7, 2.3e8, 1.0e9],
        "e_field_dbuv_m": [28.5, 35.25, 41.0],
        "limit_mask_id": "cispr32_class_b",
        "limit_dbuv_m": [40.0, 47.0, 47.0],
        "min_margin_db": 6.0,
        "worst_freq_hz": 1.0e9,
    },
}

RESULT_EXAMPLES: dict[str, dict[str, Any]] = {
    "emengine/health": {
        "schema_version": "1.0.1",  # CD-054
        "python_version": "3.12.8",
        "runtimes": {
            "kernel": True,
            "emerge": True,
            "openems": True,
            "nec2c": False,
            "gmsh": True,
            "build123d": False,
        },
    },
    "emengine/project/create": {
        "project_file": HOST_DIR + "\\patch_2g4.emengine",
        "manifest": MANIFEST,
    },
    # CD-054: one etag per loaded module file.
    "emengine/project/load": {
        "manifest": MANIFEST, **MODULE_PAYLOADS, "etags": {name: ETAG for name in MODULE_PAYLOADS},
    },
    "emengine/module/save": {"saved": True, "etag": ETAG, "diagnostics": [DIAG_WARNING]},
    "emengine/project/validate": {
        "valid": False,
        "diagnostics": [DIAG_ERROR, DIAG_WARNING],
        "estimated_ram_mb": 1536.0,
        "warnings": ["Mesh is coarse near the feed"],
    },
    "emengine/geometry/build": {
        "mesh_binary_path": ".cache/geometry/model.glb",
        "face_map": FACE_MAP,
        "bbox_si": BBOX,
        "build_ms": 412.75,
    },
    "emengine/mesh/preview": {
        "preview_mesh_path": ".cache/mesh/preview_emerge.glb",
        "cell_count": 184320,
        "min_quality": 0.31,
        "est_ram_mb": 2048.0,
    },
    "emengine/eda/import": {
        "stackup_path": "01_Geometry/stackup.json",
        "imported_layers": ["F.Cu", "B.Cu"],
        "geometry_node_id": U[9],
        "candidate_ports": [PORT],
    },
    "emengine/solve/start": {
        "run_id": RUN_ID,
        "pid": 18244,
        "log_path": "runs/run_0001/solver_raw.log",
        "snapshot_dir": "runs/run_0001/input_snapshot",
    },
    "emengine/solve/cancel": {"cancelled": True},
    "emengine/runs/list": {"runs": [RUN_METADATA]},
    "emengine/packages/list": {"packages": [PACKAGE]},
    "emengine/packages/install": {
        "installed_path": HOST_DIR + "\\02_Materials\\packages\\rogers",
        "verified_ed25519": True,
        "verified_sha256": True,
    },
}

_EVENT_BASE = {"schema_version": "1.0.1", "run_id": RUN_ID, "timestamp": STAMP}
EVENT_EXAMPLES: dict[str, dict[str, Any]] = {
    "stage": {**_EVENT_BASE, "seq": 0, "kind": "stage", "stage": "mesh", "status": "started", "progress": 0.25},
    "metric": {**_EVENT_BASE, "seq": 1, "kind": "metric", "name": "energy_db", "value": -31.5, "unit": "dB", "step": 1200},
    "artifact": {
        **_EVENT_BASE,
        "seq": 2,
        "kind": "artifact",
        "artifact_kind": "touchstone",
        "rel_path": "outputs/sparams.s2p",
        "sha256": "cd" * 32,
        "size_bytes": 20480,
    },
    "complete": {
        **_EVENT_BASE,
        "seq": 3,
        "kind": "complete",
        "status": "completed",
        "exit_code": 0,
        "wall_time_s": 84.25,
        "peak_rss_mb": 912.5,
    },
    "error": {
        **_EVENT_BASE,
        "seq": 4,
        "kind": "error",
        "code": -32012,
        "message": "Solver diverged",
        "fatal": True,
        "entity_ids": [U[1]],
        "details": {"timestep": 4200},
    },
}

NOTIFICATION_EXAMPLES: dict[str, dict[str, dict[str, Any]]] = {
    "emengine/solve/event": EVENT_EXAMPLES,
    "emengine/project/diagnostics": {
        "default": {"project_dir": HOST_DIR, "diagnostics": [DIAG_ERROR, DIAG_WARNING]}
    },
    "emengine/geometry/updated": {
        "default": {
            "project_dir": HOST_DIR,
            "mesh_binary_path": ".cache/geometry/model.glb",
            "face_map": FACE_MAP,
            "bbox_si": BBOX,
        }
    },
}

ERROR_OBJECT_EXAMPLE = {
    "code": -32001,
    "message": "2 schema validation error(s) in 01_Geometry/geometry.json",
    "data": {"diagnostics": [DIAG_ERROR]},
}
ERROR_RESPONSE_EXAMPLE = {"jsonrpc": "2.0", "id": 42, "error": ERROR_OBJECT_EXAMPLE}


def _clone(value: Any) -> Any:
    return copy.deepcopy(value)


def _with(example: dict[str, Any], **changes: Any) -> dict[str, Any]:
    out = _clone(example)
    out.update(changes)
    return out


# One valid wire-form example for every model class defined in wire.py.
MODEL_EXAMPLES: dict[type[BaseModel], dict[str, Any]] = {}
for _name, _spec in wire.METHODS.items():
    MODEL_EXAMPLES[_spec.params] = PARAMS_EXAMPLES[_name]
    if _name != "emengine/results/load":
        MODEL_EXAMPLES[_spec.result] = RESULT_EXAMPLES[_name]
for _query, _model in wire.RESULTS_PAYLOAD_MODELS.items():
    MODEL_EXAMPLES[_model] = PAYLOAD_EXAMPLES[_query]
MODEL_EXAMPLES[wire.ProjectDiagnosticsParams] = NOTIFICATION_EXAMPLES[
    "emengine/project/diagnostics"
]["default"]
MODEL_EXAMPLES[wire.GeometryUpdatedParams] = NOTIFICATION_EXAMPLES[
    "emengine/geometry/updated"
]["default"]
MODEL_EXAMPLES[wire.HealthRuntimes] = RESULT_EXAMPLES["emengine/health"]["runtimes"]
MODEL_EXAMPLES[wire.JsonRpcErrorData] = ERROR_OBJECT_EXAMPLE["data"]
MODEL_EXAMPLES[wire.JsonRpcError] = ERROR_OBJECT_EXAMPLE
MODEL_EXAMPLES[wire.JsonRpcErrorResponse] = ERROR_RESPONSE_EXAMPLE

WIRE_MODEL_CLASSES: list[type[BaseModel]] = sorted(
    (
        obj
        for obj in vars(wire).values()
        if isinstance(obj, type)
        and issubclass(obj, BaseModel)
        and obj.__module__ == wire.__name__
    ),
    key=lambda cls: cls.__name__,
)

PATH_FIELDS: list[tuple[type[BaseModel], str]] = [
    (cls, field)
    for cls in WIRE_MODEL_CLASSES
    for field in cls.model_fields
    if field.endswith(("_path", "_dir", "_file"))
]

# (id, type to build a TypeAdapter from, validate callable, example)
RoundTripCase = tuple[str, Any, Callable[[Any], Any], dict[str, Any]]


def _round_trip_cases() -> list[RoundTripCase]:
    cases: list[RoundTripCase] = []
    for name in METHOD_NAMES_FROZEN:
        spec = wire.METHODS[name]
        cases.append(
            (f"params:{name}", spec.params, lambda d, n=name: wire.validate_params(n, d), PARAMS_EXAMPLES[name])
        )
        if name == "emengine/results/load":
            for query in QUERIES_FROZEN:
                cases.append(
                    (
                        f"result:{name}:{query}",
                        wire.RESULTS_PAYLOAD_MODELS[query],
                        lambda d, n=name, q=query: wire.validate_result(n, d, query=q),
                        PAYLOAD_EXAMPLES[query],
                    )
                )
        else:
            cases.append(
                (f"result:{name}", spec.result, lambda d, n=name: wire.validate_result(n, d), RESULT_EXAMPLES[name])
            )
    for name in NOTIFICATION_NAMES_FROZEN:
        for label, example in NOTIFICATION_EXAMPLES[name].items():
            cases.append(
                (
                    f"notification:{name}:{label}",
                    wire.NOTIFICATIONS[name].params,
                    lambda d, n=name: wire.validate_notification(n, d),
                    example,
                )
            )
    cases.append(("error:object", wire.JsonRpcError, wire.JsonRpcError.model_validate, ERROR_OBJECT_EXAMPLE))
    cases.append(
        ("error:response", wire.JsonRpcErrorResponse, wire.JsonRpcErrorResponse.model_validate, ERROR_RESPONSE_EXAMPLE)
    )
    return cases


ROUND_TRIP_CASES = _round_trip_cases()
ROUND_TRIP_IDS = [case[0] for case in ROUND_TRIP_CASES]


def _walk(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
        for child in node.values():
            yield from _walk(child)
    elif isinstance(node, list):
        for child in node:
            yield from _walk(child)


def _assert_subset(expected: Any, actual: Any, where: str) -> None:
    """Assert every value in ``expected`` appears unchanged in ``actual``."""
    if isinstance(expected, dict):
        assert isinstance(actual, dict), where
        for key, value in expected.items():
            assert key in actual, f"{where}.{key}"
            _assert_subset(value, actual[key], f"{where}.{key}")
    elif isinstance(expected, list):
        assert isinstance(actual, list) and len(actual) == len(expected), where
        for index, value in enumerate(expected):
            _assert_subset(value, actual[index], f"{where}[{index}]")
    else:
        assert actual == expected and isinstance(actual, bool) == isinstance(expected, bool), where


def _schema_valid(tp: Any, data: Any) -> bool:
    return Draft202012Validator(TypeAdapter(tp).json_schema()).is_valid(data)


# --------------------------------------------------------------------------- #
# 1. Registry
# --------------------------------------------------------------------------- #


def test_registry_has_exactly_the_frozen_14_methods_and_3_notifications() -> None:
    assert list(wire.METHODS) == METHOD_NAMES_FROZEN
    assert len(wire.METHODS) == 14
    assert list(wire.NOTIFICATIONS) == NOTIFICATION_NAMES_FROZEN
    assert len(wire.NOTIFICATIONS) == 3
    assert wire.METHOD_NAMES == tuple(METHOD_NAMES_FROZEN)
    assert wire.NOTIFICATION_NAMES == tuple(NOTIFICATION_NAMES_FROZEN)
    assert not set(wire.METHODS) & set(wire.NOTIFICATIONS)
    assert all(name.startswith("emengine/") for name in [*wire.METHODS, *wire.NOTIFICATIONS])


def test_registry_entries_are_distinct_and_exported() -> None:
    params = [spec.params for spec in wire.METHODS.values()]
    results = [spec.result for spec in wire.METHODS.values()]
    assert len({id(tp) for tp in params}) == 14
    assert len({id(tp) for tp in results}) == 14
    assert not {id(tp) for tp in params} & {id(tp) for tp in results}
    for key, spec in wire.METHODS.items():
        assert spec.name == key
        assert wire.WIRE_TYPES[spec.params_name] is spec.params
        assert wire.WIRE_TYPES[spec.result_name] is spec.result
        assert isinstance(spec.params, type) and issubclass(spec.params, models.EMEngineModel)
    for key, nspec in wire.NOTIFICATIONS.items():
        assert nspec.name == key
        assert wire.WIRE_TYPES[nspec.params_name] is nspec.params
    # Every model class defined in wire.py is exported for codegen.
    exported = {id(tp) for tp in wire.WIRE_TYPES.values()}
    assert all(id(cls) in exported for cls in WIRE_MODEL_CLASSES)
    assert all(name in wire.__all__ for name in wire.WIRE_TYPES)


def test_registry_reuses_run_event_union_and_results_union() -> None:
    assert wire.NOTIFICATIONS["emengine/solve/event"].params is run_contract.RunEvent
    assert wire.SolveEventParams is run_contract.RunEvent
    load = wire.METHODS["emengine/results/load"]
    assert load.result is wire.ResultsPayload
    assert load.result_name == "ResultsPayload"
    assert list(get_args(wire.ResultsPayload)) == [
        wire.SparamPayload,
        wire.RadiationPayload,
        wire.FieldSlicePayload,
        wire.SarPayload,
        wire.EmcPayload,
    ]
    assert list(wire.RESULTS_PAYLOAD_MODELS) == QUERIES_FROZEN
    assert list(wire.RESULTS_PAYLOAD_MODELS.values()) == list(get_args(wire.ResultsPayload))
    assert wire.RESULTS_QUERIES == tuple(QUERIES_FROZEN)


def test_registry_and_tables_are_read_only() -> None:
    with pytest.raises(TypeError):
        wire.METHODS["emengine/extra"] = wire.METHODS["emengine/health"]  # type: ignore[index]
    with pytest.raises(TypeError):
        wire.NOTIFICATIONS["emengine/extra"] = None  # type: ignore[index]
    with pytest.raises(AttributeError):
        wire.METHODS["emengine/health"].name = "x"  # type: ignore[misc]


def test_example_tables_cover_exactly_the_registry() -> None:
    assert set(PARAMS_EXAMPLES) == set(wire.METHODS)
    assert set(RESULT_EXAMPLES) == set(wire.METHODS) - {"emengine/results/load"}
    assert set(PAYLOAD_EXAMPLES) == set(wire.RESULTS_QUERIES)
    assert set(NOTIFICATION_EXAMPLES) == set(wire.NOTIFICATIONS)
    assert set(EVENT_EXAMPLES) == set(run_contract.EVENT_KINDS)
    assert {ex["kind"] for ex in EVENT_EXAMPLES.values()} == set(run_contract.EVENT_KINDS)
    assert set(MODEL_EXAMPLES) == set(WIRE_MODEL_CLASSES)


# --------------------------------------------------------------------------- #
# 2. Round trips
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("case", ROUND_TRIP_CASES, ids=ROUND_TRIP_IDS)
def test_every_example_round_trips_through_canonical_json(case: RoundTripCase) -> None:
    _, tp, validate, example = case
    first = validate(_clone(example))
    dumped = wire.dump_wire(first)
    text = serialize.dumps(dumped)
    second = validate(serialize.loads(text))
    assert second == first
    assert type(second) is type(first)
    assert wire.dump_wire(second) == dumped
    assert serialize.dumps(wire.dump_wire(second)) == text
    # Strict JSON entry point gives the same object as the Python entry point.
    assert TypeAdapter(tp).validate_json(text) == first
    # The dump is plain JSON data: every value given in the example survives
    # unchanged (the dump may add defaulted fields, never alter given ones).
    _assert_subset(example, dumped, "$")


@pytest.mark.parametrize("case", ROUND_TRIP_CASES, ids=ROUND_TRIP_IDS)
def test_every_example_rejects_an_unknown_field(case: RoundTripCase) -> None:
    _, _, validate, example = case
    with pytest.raises(ValidationError):
        validate(_with(example, unexpected=1))


@pytest.mark.parametrize("case", ROUND_TRIP_CASES, ids=ROUND_TRIP_IDS)
def test_every_example_validates_against_the_exported_json_schema(case: RoundTripCase) -> None:
    _, tp, _, example = case
    schema = TypeAdapter(tp).json_schema()
    Draft202012Validator.check_schema(schema)
    errors_found = list(Draft202012Validator(schema).iter_errors(example))
    assert errors_found == []
    assert not Draft202012Validator(schema).is_valid(_with(example, unexpected=1))


def test_results_union_adapter_selects_the_matching_payload_class() -> None:
    for query, example in PAYLOAD_EXAMPLES.items():
        parsed = wire.RESULTS_PAYLOAD_ADAPTER.validate_python(example)
        assert type(parsed) is wire.RESULTS_PAYLOAD_MODELS[query]
        spec = wire.METHODS["emengine/results/load"]
        assert type(spec.validate_result(example, query=query)) is wire.RESULTS_PAYLOAD_MODELS[query]
        # The registry entry itself refuses to validate the union without the query.
        with pytest.raises(ValueError, match="query is required"):
            spec.validate_result(example)
        for other in set(QUERIES_FROZEN) - {query}:
            with pytest.raises(ValidationError):
                spec.validate_result(example, query=other)
    with pytest.raises(ValueError, match="only supported"):
        wire.METHODS["emengine/health"].validate_result(RESULT_EXAMPLES["emengine/health"], query="sar")


def test_optional_fields_may_be_omitted() -> None:
    assert wire.validate_params(
        "emengine/project/create",
        {"target_dir": POSIX_DIR, "name": "a", "domain_profile": "emc_emi"},
    ).template_id is None
    assert wire.validate_params("emengine/geometry/build", {"project_dir": HOST_DIR}).changed_node_ids is None
    assert wire.validate_params("emengine/solve/start", {"project_dir": HOST_DIR}).override_solver is None
    assert wire.validate_params("emengine/packages/list", {}) == wire.PackagesListParams()
    assert wire.validate_params(
        "emengine/packages/install", {"package_id": "p", "version": "1"}
    ).target_project_dir is None
    save = wire.validate_params(
        "emengine/module/save", {"project_dir": HOST_DIR, "module": "post", "payload": {}}
    )
    assert save.expected_etag is None
    without_stackup = _clone(RESULT_EXAMPLES["emengine/project/load"])
    del without_stackup["stackup"]
    # CD-054: a module that was not loaded has no etag either.
    with pytest.raises(ValidationError, match="etags"):
        wire.validate_result("emengine/project/load", without_stackup)
    del without_stackup["etags"]["stackup"]
    loaded = wire.validate_result("emengine/project/load", without_stackup)
    assert loaded.stackup is None and "stackup" not in loaded.etags
    for required in ("manifest", "parameters", "geometry", "materials", "setup", "solver", "post", "etags"):
        broken = _clone(RESULT_EXAMPLES["emengine/project/load"])
        del broken[required]
        with pytest.raises(ValidationError):
            wire.validate_result("emengine/project/load", broken)


def test_project_load_modules_are_the_seven_typed_roots() -> None:
    loaded = wire.validate_result("emengine/project/load", RESULT_EXAMPLES["emengine/project/load"])
    assert type(loaded.manifest) is models.ProjectManifest
    for module, model in wire.MODULE_MODELS.items():
        assert type(getattr(loaded, module)) is model
    bad = _clone(RESULT_EXAMPLES["emengine/project/load"])
    bad["geometry"] = {"nodes": [{"kind": "primitive"}]}
    with pytest.raises(ValidationError):
        wire.validate_result("emengine/project/load", bad)
    old = _clone(RESULT_EXAMPLES["emengine/project/load"])
    old["solver"]["schema_version"] = "1.0.0"
    with pytest.raises(ValidationError):
        wire.validate_result("emengine/project/load", old)


# --------------------------------------------------------------------------- #
# 3. face_map (CD-002 / CD-019)
# --------------------------------------------------------------------------- #

FACE_MAP_CASES = [
    (wire.GeometryBuildResult, RESULT_EXAMPLES["emengine/geometry/build"]),
    (wire.GeometryUpdatedParams, NOTIFICATION_EXAMPLES["emengine/geometry/updated"]["default"]),
]


@pytest.mark.parametrize("model,example", FACE_MAP_CASES, ids=["build_result", "updated_notification"])
def test_face_map_has_string_keys_on_the_wire_and_int_keys_in_memory(
    model: type[BaseModel], example: dict[str, Any]
) -> None:
    parsed = model.model_validate(example)
    assert list(parsed.face_map) == [0, 1, 17]
    assert all(type(key) is int for key in parsed.face_map)
    assert all(type(ref) is models.TopologicalRef for ref in parsed.face_map.values())
    dumped = wire.dump_wire(parsed)
    assert list(dumped["face_map"]) == ["0", "1", "17"]
    assert all(type(key) is str for key in dumped["face_map"])
    # Integer keys from in-process callers are accepted and dump identically.
    from_ints = model.model_validate(_with(example, face_map={0: _topo(1), 1: TOPO_SIGNATURE, 17: _topo(3)}))
    assert wire.dump_wire(from_ints) == dumped


@pytest.mark.parametrize("model,example", FACE_MAP_CASES, ids=["build_result", "updated_notification"])
@pytest.mark.parametrize("bad_key", ["01", "+1", "1.0", "abc", "", " 1", "-0", "1e2"])
def test_face_map_rejects_non_canonical_keys(
    model: type[BaseModel], example: dict[str, Any], bad_key: str
) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(_with(example, face_map={bad_key: _topo(1)}))
    assert not _schema_valid(model, _with(example, face_map={bad_key: _topo(1)}))


def test_normalize_face_map_helper() -> None:
    normalized = wire.normalize_face_map(FACE_MAP)
    assert list(normalized) == [0, 1, 17]
    assert all(type(ref) is models.TopologicalRef for ref in normalized.values())
    assert wire.normalize_face_map({}) == {}
    with pytest.raises(ValidationError):
        wire.normalize_face_map({"1": _topo(1), 1: _topo(1)})
    with pytest.raises(ValidationError):
        wire.normalize_face_map({"01": _topo(1)})
    with pytest.raises(ValidationError):
        wire.normalize_face_map({"1": {"node_id": U[1]}})


def test_face_map_json_schema_documents_the_key_pattern() -> None:
    for model, _ in FACE_MAP_CASES:
        schema = model.model_json_schema()
        face = schema["properties"]["face_map"]
        assert face["type"] == "object"
        # CD-052: face ids are unsigned, so the key pattern has no minus sign.
        assert face["propertyNames"] == {"pattern": models.FACE_ID_JSON_PATTERN}
        assert models.FACE_ID_JSON_PATTERN == "^(0|[1-9][0-9]*)$(?!\\n)"


# --------------------------------------------------------------------------- #
# 4. results/load query enum (CD-010) and payload selection
# --------------------------------------------------------------------------- #


def _load_params(**fields: Any) -> dict[str, Any]:
    return {"project_dir": HOST_DIR, "run_id": RUN_ID, **fields}


@pytest.mark.parametrize("query", QUERIES_FROZEN)
def test_each_frozen_query_is_accepted(query: str) -> None:
    assert wire.ResultsLoadParams.model_validate(_load_params(query=query)).query == query


@pytest.mark.parametrize("query", ["s_param", "SPARAM", "", "fields", "field-slice", "smith", None, 1])
def test_invalid_query_is_rejected(query: Any) -> None:
    with pytest.raises(ValidationError):
        wire.ResultsLoadParams.model_validate(_load_params(query=query))
    assert not _schema_valid(wire.ResultsLoadParams, _load_params(query=query))


def test_query_is_required() -> None:
    with pytest.raises(ValidationError):
        wire.ResultsLoadParams.model_validate(_load_params())


@pytest.mark.parametrize(
    "query,payload_query",
    [(q, p) for q in QUERIES_FROZEN for p in QUERIES_FROZEN if q != p],
)
def test_payload_of_another_query_is_rejected(query: str, payload_query: str) -> None:
    with pytest.raises(ValidationError):
        wire.validate_results_payload(query, PAYLOAD_EXAMPLES[payload_query])
    with pytest.raises(ValidationError):
        wire.validate_result("emengine/results/load", PAYLOAD_EXAMPLES[payload_query], query=query)


def test_results_dispatch_errors() -> None:
    with pytest.raises(ValueError, match="unknown results query"):
        wire.validate_results_payload("bogus", PAYLOAD_EXAMPLES["sparam"])
    with pytest.raises(ValueError, match="query is required"):
        wire.validate_result("emengine/results/load", PAYLOAD_EXAMPLES["sparam"])
    with pytest.raises(ValueError, match="unknown results query"):
        wire.validate_result("emengine/results/load", PAYLOAD_EXAMPLES["sparam"], query="bogus")
    with pytest.raises(ValueError, match="only supported"):
        wire.validate_result("emengine/health", RESULT_EXAMPLES["emengine/health"], query="sparam")
    for func in (wire.validate_params, wire.validate_result, wire.validate_notification):
        for name in ("emengine/nope", "health", "EMEngine/health", "emengine/solve/event/", ""):
            with pytest.raises(ValueError, match="unknown"):
                func(name, {})
    # A notification name is not a method name and the reverse.
    with pytest.raises(ValueError):
        wire.validate_params("emengine/solve/event", EVENT_EXAMPLES["stage"])
    with pytest.raises(ValueError):
        wire.validate_notification("emengine/health", {})


# --------------------------------------------------------------------------- #
# 5. results/load cross-field rule
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("query", ["sparam", "radiation", "sar", "emc"])
@pytest.mark.parametrize("field,value", [("plane", "xy"), ("offset_si", 0.0), ("component", "e_mag")])
def test_slice_options_rejected_outside_field_slice(query: str, field: str, value: Any) -> None:
    with pytest.raises(ValidationError, match="field_slice"):
        wire.ResultsLoadParams.model_validate(_load_params(query=query, **{field: value}))


@pytest.mark.parametrize("field,value", [("plane", "yz"), ("offset_si", -0.002), ("component", "hz")])
def test_slice_options_accepted_for_field_slice(field: str, value: Any) -> None:
    parsed = wire.ResultsLoadParams.model_validate(_load_params(query="field_slice", **{field: value}))
    assert getattr(parsed, field) == value


@pytest.mark.parametrize("query", ["radiation", "field_slice", "sar"])
def test_freq_hz_accepted_for_single_frequency_queries(query: str) -> None:
    assert wire.ResultsLoadParams.model_validate(_load_params(query=query, freq_hz=2.45e9)).freq_hz == 2.45e9


@pytest.mark.parametrize("query", ["sparam", "emc"])
def test_freq_hz_rejected_for_sweep_queries(query: str) -> None:
    with pytest.raises(ValidationError, match="freq_hz"):
        wire.ResultsLoadParams.model_validate(_load_params(query=query, freq_hz=2.45e9))


def test_results_params_value_constraints() -> None:
    for plane in ("xy", "yz", "xz"):
        assert wire.ResultsLoadParams.model_validate(_load_params(query="field_slice", plane=plane)).plane == plane
    for plane in ("zx", "XY", "x", ""):
        with pytest.raises(ValidationError):
            wire.ResultsLoadParams.model_validate(_load_params(query="field_slice", plane=plane))
    for freq in (0, -1.0, float("nan"), float("inf")):
        with pytest.raises(ValidationError):
            wire.ResultsLoadParams.model_validate(_load_params(query="field_slice", freq_hz=freq))
    with pytest.raises(ValidationError):
        wire.ResultsLoadParams.model_validate(_load_params(query="field_slice", component=""))


# --------------------------------------------------------------------------- #
# 6. module/save
# --------------------------------------------------------------------------- #


def _save_params(**fields: Any) -> dict[str, Any]:
    return {"project_dir": HOST_DIR, "module": "geometry", "payload": {}, **fields}


def test_module_tables_cover_exactly_the_seven_modules() -> None:
    assert list(wire.MODULE_NAMES) == MODULES_FROZEN
    assert list(get_args(wire.ModuleName)) == MODULES_FROZEN
    assert list(wire.MODULE_MODELS) == MODULES_FROZEN
    assert list(wire.MODULE_FILES) == MODULES_FROZEN
    assert dict(wire.MODULE_MODELS) == {
        "parameters": models.ParameterTable,
        "geometry": models.GeometryDAG,
        "stackup": models.StackupSpec,
        "materials": models.MaterialLibrary,
        "setup": models.ExcitationBoundarySetup,
        "solver": models.SolverConfig,
        "post": models.PostProcessConfig,
    }
    assert dict(wire.MODULE_FILES) == {
        "parameters": "01_Geometry/parameters.json",
        "geometry": "01_Geometry/geometry.json",
        "stackup": "01_Geometry/stackup.json",
        "materials": "02_Materials/materials.json",
        "setup": "03_Boundaries_Ports/setup.json",
        "solver": "04_Mesh_Solver/solver.json",
        "post": "05_PostProcessing/post.json",
    }
    for rel_path in wire.MODULE_FILES.values():
        assert wire.validate_wire_path(rel_path, kind="project") == rel_path
    # The module names are the ProjectLoadResult field names (minus the manifest).
    # ``etags`` is the per-module etag map added by CD-054.
    assert [f for f in wire.ProjectLoadResult.model_fields if f not in ("manifest", "etags")] == MODULES_FROZEN
    assert list(wire.ProjectLoadResult.model_fields)[-1] == "etags"


@pytest.mark.parametrize("module", MODULES_FROZEN)
def test_each_module_name_is_accepted(module: str) -> None:
    parsed = wire.ModuleSaveParams.model_validate(_save_params(module=module, payload=MODULE_PAYLOADS[module]))
    assert parsed.module == module
    assert parsed.payload == MODULE_PAYLOADS[module]
    typed = wire.validate_module_payload(module, parsed.payload)
    assert type(typed) is wire.MODULE_MODELS[module]
    assert typed.model_dump(mode="json")["schema_version"] == "1.0.1"
    with pytest.raises(ValidationError):
        wire.validate_module_payload(module, {"not_a_field": True})


@pytest.mark.parametrize("module", ["mesh", "Geometry", "", "manifest", "project", "geometry.json", None, 3])
def test_invalid_module_name_is_rejected(module: Any) -> None:
    with pytest.raises(ValidationError):
        wire.ModuleSaveParams.model_validate(_save_params(module=module))
    assert not _schema_valid(wire.ModuleSaveParams, _save_params(module=module))
    with pytest.raises(ValueError, match="unknown module"):
        wire.validate_module_payload(module, {})


def test_module_save_payload_is_an_unvalidated_json_object() -> None:
    # A schema-invalid payload must reach the handler (it answers saved=false
    # with diagnostics), so the params model only requires a JSON object.
    parsed = wire.ModuleSaveParams.model_validate(_save_params(payload={"nodes": "nope"}))
    assert parsed.payload == {"nodes": "nope"}
    with pytest.raises(ValidationError):
        wire.validate_module_payload(parsed.module, parsed.payload)
    for payload in ([], "text", 3, None):
        with pytest.raises(ValidationError):
            wire.ModuleSaveParams.model_validate(_save_params(payload=payload))
    with pytest.raises(ValidationError):
        wire.ModuleSaveParams.model_validate({"project_dir": HOST_DIR, "module": "geometry"})


@pytest.mark.parametrize(
    "etag",
    ["A" * 64, "a" * 63, "a" * 65, "a" * 64 + "\n", "g" * 64, "", "sha256:" + "a" * 57],
)
def test_etag_must_be_lowercase_sha256_hex(etag: str) -> None:
    with pytest.raises(ValidationError):
        wire.ModuleSaveResult.model_validate({"saved": False, "etag": etag, "diagnostics": []})
    with pytest.raises(ValidationError):
        wire.ModuleSaveParams.model_validate(_save_params(expected_etag=etag))


def test_saved_and_valid_flags_are_consistent_with_error_diagnostics() -> None:
    assert wire.ModuleSaveResult.model_validate({"saved": True, "etag": ETAG, "diagnostics": []}).saved is True
    assert wire.ModuleSaveResult.model_validate({"saved": True, "etag": ETAG, "diagnostics": [DIAG_WARNING]})
    assert wire.ModuleSaveResult.model_validate({"saved": False, "etag": ETAG, "diagnostics": [DIAG_ERROR]})
    with pytest.raises(ValidationError, match="saved=True"):
        wire.ModuleSaveResult.model_validate({"saved": True, "etag": ETAG, "diagnostics": [DIAG_WARNING, DIAG_ERROR]})
    base = {"estimated_ram_mb": 1.0, "warnings": []}
    assert wire.ProjectValidateResult.model_validate({"valid": True, "diagnostics": [DIAG_WARNING], **base})
    assert wire.ProjectValidateResult.model_validate({"valid": False, "diagnostics": [DIAG_ERROR], **base})
    with pytest.raises(ValidationError, match="valid=True"):
        wire.ProjectValidateResult.model_validate({"valid": True, "diagnostics": [DIAG_ERROR], **base})
    for flag in (1, 0, "true", None):
        with pytest.raises(ValidationError):
            wire.ModuleSaveResult.model_validate({"saved": flag, "etag": ETAG, "diagnostics": []})
        with pytest.raises(ValidationError):
            wire.ProjectValidateResult.model_validate({"valid": flag, "diagnostics": [], **base})
    # CD-060: a failed result says why. ``saved`` / ``valid`` false needs an error diagnostic.
    for diagnostics in ([], [DIAG_WARNING]):
        with pytest.raises(ValidationError, match="saved=False"):
            wire.ModuleSaveResult.model_validate({"saved": False, "etag": ETAG, "diagnostics": diagnostics})
        with pytest.raises(ValidationError, match="valid=False"):
            wire.ProjectValidateResult.model_validate({"valid": False, "diagnostics": diagnostics, **base})


@pytest.mark.parametrize("flag", [1, 0, "true", "false", None, 1.0])
def test_strict_boolean_result_flags_reject_look_alikes(flag: Any) -> None:
    """1R-13 mutation run: these three flags had no rejection case."""
    assert wire.SolveCancelResult.model_validate({"cancelled": False}).cancelled is False
    with pytest.raises(ValidationError):
        wire.SolveCancelResult.model_validate({"cancelled": flag})
    good = {"installed_path": HOST_DIR, "verified_ed25519": True, "verified_sha256": True}
    assert wire.PackagesInstallResult.model_validate(good).verified_sha256 is True
    for field in ("verified_ed25519", "verified_sha256"):
        with pytest.raises(ValidationError) as exc_info:
            wire.PackagesInstallResult.model_validate(_with(good, **{field: flag}))
        assert exc_info.value.errors()[0]["loc"] == (field,)


# --- CD-054: etags, the absent-file etag, the wire version (1R-13) ----------


def test_cd054_absent_etag_is_the_sha256_of_zero_bytes() -> None:
    import hashlib

    assert wire.ABSENT_ETAG == hashlib.sha256(b"").hexdigest()
    assert wire.ABSENT_ETAG == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    # Usable as expected_etag ("create only if absent") ...
    params = wire.validate_params("emengine/module/save", {
        "project_dir": HOST_DIR, "module": "stackup", "payload": {}, "expected_etag": wire.ABSENT_ETAG})
    assert params.expected_etag == wire.ABSENT_ETAG
    # ... and as the etag of a rejected save of a file that does not exist.
    rejected = wire.ModuleSaveResult.model_validate(
        {"saved": False, "etag": wire.ABSENT_ETAG, "diagnostics": [DIAG_ERROR]})
    assert rejected.etag == wire.ABSENT_ETAG
    # A save that succeeded wrote a file, so its etag is never the absent one.
    with pytest.raises(ValidationError, match="absent file"):
        wire.ModuleSaveResult.model_validate({"saved": True, "etag": wire.ABSENT_ETAG, "diagnostics": []})


def test_cd054_project_load_etags_cover_exactly_the_loaded_modules() -> None:
    example = RESULT_EXAMPLES["emengine/project/load"]
    loaded = wire.validate_result("emengine/project/load", example)
    assert set(loaded.etags) == set(MODULES_FROZEN) and set(loaded.etags.values()) == {ETAG}
    assert wire.dump_wire(loaded)["etags"] == {name: ETAG for name in MODULES_FROZEN}
    for module in MODULES_FROZEN:
        missing = _clone(example)
        del missing["etags"][module]
        with pytest.raises(ValidationError, match="etags"):
            wire.validate_result("emengine/project/load", missing)
    for bad_etags in ({**example["etags"], "manifest": ETAG}, {**example["etags"], "parameters": "abc"},
                      {**example["etags"], "parameters": ETAG.upper()}, {**example["etags"], "solver": ETAG + "\n"}):
        with pytest.raises(ValidationError):
            wire.validate_result("emengine/project/load", _with(example, etags=bad_etags))
    schema = wire.ProjectLoadResult.model_json_schema()
    assert "etags" in schema["required"]
    etags_schema = schema["properties"]["etags"]
    assert etags_schema["additionalProperties"]["pattern"] == models.SHA256_HEX_JSON_PATTERN
    assert set(etags_schema["propertyNames"]["enum"]) == set(MODULES_FROZEN)


# --- CD-060: which code answers which condition (1R-13) ----------------------


def test_cd060_protocol_error_condition_table() -> None:
    table = dict(wire.PROTOCOL_ERROR_CONDITIONS)
    assert table == {
        "parse_error": wire.ProtocolErrorCode.PARSE_ERROR,
        "invalid_request": wire.ProtocolErrorCode.INVALID_REQUEST,
        "method_not_found": wire.ProtocolErrorCode.METHOD_NOT_FOUND,
        "params_invalid": wire.ProtocolErrorCode.INVALID_PARAMS,
        "project_not_found": wire.ProtocolErrorCode.INVALID_PARAMS,
        "run_not_found": wire.ProtocolErrorCode.INVALID_PARAMS,
        "result_not_available": wire.ProtocolErrorCode.INVALID_PARAMS,
        "package_not_found": wire.ProtocolErrorCode.INVALID_PARAMS,
        "run_already_active": wire.ProtocolErrorCode.INVALID_PARAMS,
        "internal_error": wire.ProtocolErrorCode.INTERNAL_ERROR,
    }
    assert {int(code) for code in table.values()} == set(PROTOCOL_CODES), "every protocol code is used"
    with pytest.raises(TypeError):
        wire.PROTOCOL_ERROR_CONDITIONS["x"] = wire.ProtocolErrorCode.PARSE_ERROR  # type: ignore[index]
    assert wire.WIRE_CONSTANTS["PROTOCOL_ERROR_CONDITIONS"] == {k: int(v) for k, v in table.items()}
    # A protocol error carries no diagnostic: it concerns no project file.
    for code in table.values():
        error = wire.JsonRpcError.model_validate(
            {"code": int(code), "message": "why", "data": {"diagnostics": []}})
        assert error.data is not None and error.data.diagnostics == []


def test_cd060_diagnostic_must_name_a_file_and_an_error_may_carry_none() -> None:
    with pytest.raises(ValidationError):
        Diagnostic.model_validate({**DIAG_ERROR, "file_rel_path": ""})
    with pytest.raises(ValidationError):
        Diagnostic.model_validate({**DIAG_ERROR, "file_rel_path": None})
    run_level = Diagnostic.model_validate(
        {**DIAG_ERROR, "file_rel_path": wire.MODULE_FILES["solver"], "json_pointer": ""})
    assert run_level.json_pointer == ""
    error = wire.JsonRpcError.model_validate(
        {"code": int(ErrorCode.PKG_SIGNATURE_INVALID), "message": "bad signature", "data": {"diagnostics": []}})
    assert error.data is not None and error.data.diagnostics == []


@pytest.mark.parametrize("code", [int(c) for c in wire.ProtocolErrorCode])
def test_cd060_protocol_error_codes_carry_no_diagnostics(code: int) -> None:
    """CD-060 (c): a protocol error concerns no project file, so its diagnostics list is empty."""
    with pytest.raises(ValidationError, match="carries no diagnostics"):
        wire.JsonRpcError.model_validate({"code": code, "message": "m", "data": {"diagnostics": [DIAG_ERROR]}})
    empty = wire.JsonRpcError.model_validate({"code": code, "message": "m", "data": {"diagnostics": []}})
    assert empty.data is not None and empty.data.diagnostics == []
    # A domain code may still carry the diagnostic that names its file.
    domain = wire.JsonRpcError.model_validate(
        {"code": int(ErrorCode.SCHEMA_INVALID), "message": "m", "data": {"diagnostics": [DIAG_ERROR]}})
    assert domain.data is not None and len(domain.data.diagnostics) == 1


@pytest.mark.parametrize("module", ["parameters", "solver"])
def test_cd054_version_mismatch_is_schema_invalid_at_the_schema_version_pointer(module: str) -> None:
    """CD-054 (b): a document stating another version is SCHEMA_INVALID at ``/schema_version``."""
    payload = {"schema_version": "1.0.2"}
    if module == "solver":
        payload["unknown_member"] = 1
    with pytest.raises(ValidationError) as caught:
        wire.MODULE_MODELS[module].model_validate(payload)
    found = errors.diagnostics_from_validation_error(caught.value, wire.MODULE_FILES[module], payload)
    assert found, module
    assert all(diag.code == ErrorCode.SCHEMA_INVALID for diag in found)
    assert found[0].json_pointer == "/schema_version", [d.json_pointer for d in found]
    assert found[0].file_rel_path == wire.MODULE_FILES[module]


@pytest.mark.parametrize("pointer", ["", "/a", "/a/0/b", "/a~0b/c~1d", "/", "//", "/ü", "/a\nb", "/a\n"])
def test_cd056_json_pointer_pattern_accepts_rfc6901(pointer: str) -> None:
    from emengine.schema.errors import JSON_POINTER_JSON_PATTERN

    assert Diagnostic.model_validate({**DIAG_ERROR, "json_pointer": pointer}).json_pointer == pointer
    assert re.search(JSON_POINTER_JSON_PATTERN, pointer) is not None
    assert _schema_valid(Diagnostic, {**DIAG_ERROR, "json_pointer": pointer})


@pytest.mark.parametrize("pointer", ["a", "a/b", "/a~", "/a~2", "/a~b", "~0", "#/a", "a\n", "\n"])
def test_cd056_json_pointer_pattern_rejects_what_the_validator_rejects(pointer: str) -> None:
    from emengine.schema.errors import JSON_POINTER_JSON_PATTERN

    assert re.search(JSON_POINTER_JSON_PATTERN, pointer) is None
    assert not _schema_valid(Diagnostic, {**DIAG_ERROR, "json_pointer": pointer})
    with pytest.raises(ValidationError):
        Diagnostic.model_validate({**DIAG_ERROR, "json_pointer": pointer})


# --- CD-062: tables a client needs, exported once (1R-13) --------------------


def test_cd062_wire_constants_are_the_python_tables() -> None:
    constants = wire.WIRE_CONSTANTS
    assert set(constants) == {
        "ABSENT_ETAG", "CAPABILITY_MATRIX", "ENGINE_RUNNER", "MESH_SETTINGS", "MESH_SETTING_STRING_VALUES",
        "PATH_FIELD_KINDS", "PRIMITIVE_PARAMS", "PROTOCOL_ERROR_CONDITIONS", "TRANSFORM_REQUIRED_FIELDS",
    }
    assert constants["ABSENT_ETAG"] == wire.ABSENT_ETAG
    assert constants["CAPABILITY_MATRIX"] == {
        engine: {column: list(values) for column, values in row.items()}
        for engine, row in models.CAPABILITY_MATRIX.items()}
    assert constants["PATH_FIELD_KINDS"] == dict(wire.PATH_FIELD_KINDS)
    assert constants["TRANSFORM_REQUIRED_FIELDS"] == {
        key: list(value) for key, value in models.TRANSFORM_REQUIRED_FIELDS.items()}
    assert constants["MESH_SETTING_STRING_VALUES"] == {
        key: list(value) for key, value in models.MESH_SETTING_STRING_VALUES.items()}
    names = {"float": float, "int": int, "str": str, "bool": bool}
    assert {engine: {key: names[tp] for key, tp in table.items()}
            for engine, table in constants["MESH_SETTINGS"].items()} == {
        engine: dict(table) for engine, table in models.MESH_SETTINGS_TABLE.items()}
    assert set(constants["PRIMITIVE_PARAMS"]) == set(models.PRIMITIVE_PARAM_TABLE)
    for primitive_type, rule in models.PRIMITIVE_PARAM_TABLE.items():
        exported = constants["PRIMITIVE_PARAMS"][primitive_type]
        assert set(exported["required"]) == set(rule.required), primitive_type
        assert set(exported["optional"]) == set(rule.optional), primitive_type
    # Plain JSON data with a stable order: the export is byte-reproducible.
    from emengine.schema import serialize
    assert serialize.loads(serialize.dumps(constants)) == serialize.to_canonical_data(constants)


# --------------------------------------------------------------------------- #
# 7. Error envelope
# --------------------------------------------------------------------------- #


def test_allowed_error_codes_are_the_16_domain_and_5_protocol_codes() -> None:
    assert sorted(int(code) for code in ErrorCode) == DOMAIN_CODES
    assert sorted(int(code) for code in wire.ProtocolErrorCode) == sorted(PROTOCOL_CODES)
    assert wire.ALLOWED_ERROR_CODES == frozenset(DOMAIN_CODES + PROTOCOL_CODES)
    assert len(wire.ALLOWED_ERROR_CODES) == 21
    assert {member.name: int(member) for member in wire.ProtocolErrorCode} == {
        "PARSE_ERROR": -32700,
        "INVALID_REQUEST": -32600,
        "METHOD_NOT_FOUND": -32601,
        "INVALID_PARAMS": -32602,
        "INTERNAL_ERROR": -32603,
    }


@pytest.mark.parametrize("code", DOMAIN_CODES + PROTOCOL_CODES)
def test_each_allowed_error_code_validates_and_dumps_as_json_integer(code: int) -> None:
    parsed = wire.JsonRpcError.model_validate({"code": code, "message": "failure"})
    expected_enum = ErrorCode if code in DOMAIN_CODES else wire.ProtocolErrorCode
    assert type(parsed.code) is expected_enum
    assert parsed.data is None
    dumped = wire.dump_wire(parsed)
    assert dumped == {"code": code, "message": "failure", "data": None}
    assert type(dumped["code"]) is int
    assert f'"code": {code}' in serialize.dumps(dumped)
    assert wire.JsonRpcError.model_validate_json(serialize.dumps(dumped)) == parsed
    assert wire.JsonRpcError(code=expected_enum(code), message="failure") == parsed
    assert _schema_valid(wire.JsonRpcError, {"code": code, "message": "failure"})


@pytest.mark.parametrize(
    "code",
    [-32000, -32017, -32099, 0, 1, -32604, -32699, 32001, True, False, -32001.0, "-32001", "SCHEMA_INVALID", None, [-32001]],
)
def test_out_of_set_error_code_is_rejected(code: Any) -> None:
    with pytest.raises(ValidationError):
        wire.JsonRpcError.model_validate({"code": code, "message": "failure"})
    with pytest.raises(ValidationError):
        wire.JsonRpcErrorResponse.model_validate({"id": 1, "error": {"code": code, "message": "failure"}})


@pytest.mark.parametrize("code", [-32000, -32017, -32099, 0, -32604, "-32001", "SCHEMA_INVALID", None, -32001.5])
def test_out_of_set_error_code_is_rejected_by_the_json_schema_alone(code: Any) -> None:
    assert not _schema_valid(wire.JsonRpcError, {"code": code, "message": "failure"})


def test_error_code_json_schema_enumerates_exactly_the_21_codes() -> None:
    schema = wire.JsonRpcError.model_json_schema()
    enumerated: list[Any] = []
    for branch in schema["properties"]["code"]["anyOf"]:
        target = schema["$defs"][branch["$ref"].rsplit("/", 1)[-1]]
        assert target["type"] == "integer"
        enumerated.extend(target["enum"])
    assert sorted(enumerated) == sorted(DOMAIN_CODES + PROTOCOL_CODES)
    assert len(enumerated) == 21


def test_error_object_fields() -> None:
    with pytest.raises(ValidationError):
        wire.JsonRpcError.model_validate({"code": -32001, "message": ""})
    with pytest.raises(ValidationError):
        wire.JsonRpcError.model_validate({"code": -32001})
    with pytest.raises(ValidationError):
        wire.JsonRpcError.model_validate({"code": -32001, "message": "x", "data": {"traceback": "..."}})
    with pytest.raises(ValidationError):
        wire.JsonRpcError.model_validate({"code": -32001, "message": "x", "data": {"diagnostics": [{"code": -32000}]}})
    parsed = wire.JsonRpcError.model_validate(ERROR_OBJECT_EXAMPLE)
    assert type(parsed.data) is wire.JsonRpcErrorData
    assert [type(d) for d in parsed.data.diagnostics] == [Diagnostic]
    assert parsed.data.diagnostics[0].code is ErrorCode.SCHEMA_INVALID
    assert wire.JsonRpcErrorData().diagnostics == []


def test_error_from_exception_carries_code_message_and_diagnostics() -> None:
    diagnostics = [Diagnostic.model_validate(DIAG_ERROR), Diagnostic.model_validate(DIAG_WARNING)]
    converted = wire.error_from_exception(SchemaInvalidError("2 problems", diagnostics))
    assert converted.code is ErrorCode.SCHEMA_INVALID
    assert converted.message == "2 problems"
    assert converted.data is not None and converted.data.diagnostics == diagnostics
    dumped = wire.dump_wire(converted)
    assert dumped["code"] == -32001
    assert dumped["data"]["diagnostics"][0]["json_pointer"] == "/nodes/0/params/size_x_m"
    assert wire.JsonRpcError.model_validate(serialize.loads(serialize.dumps(dumped))) == converted
    plain = wire.error_from_exception(errors.EMEngineError(ErrorCode.WRITE_CONFLICT, "stale etag"))
    assert plain.code is ErrorCode.WRITE_CONFLICT
    assert wire.dump_wire(plain) == {"code": -32016, "message": "stale etag", "data": {"diagnostics": []}}


def test_error_response_envelope() -> None:
    for ident in (None, 7, 0, "abc"):
        parsed = wire.JsonRpcErrorResponse.model_validate({"jsonrpc": "2.0", "id": ident, "error": ERROR_OBJECT_EXAMPLE})
        assert parsed.id == ident and type(parsed.id) is type(ident)
        assert wire.dump_wire(parsed)["jsonrpc"] == "2.0"
    bad_envelopes = [
        {"jsonrpc": "1.0", "id": 1, "error": ERROR_OBJECT_EXAMPLE},
        {"jsonrpc": 2.0, "id": 1, "error": ERROR_OBJECT_EXAMPLE},
        {"jsonrpc": "2.0", "id": True, "error": ERROR_OBJECT_EXAMPLE},
        {"jsonrpc": "2.0", "id": 1.5, "error": ERROR_OBJECT_EXAMPLE},
        {"jsonrpc": "2.0", "error": ERROR_OBJECT_EXAMPLE},
        {"jsonrpc": "2.0", "id": 1},
        {"jsonrpc": "2.0", "id": 1, "error": ERROR_OBJECT_EXAMPLE, "result": {}},
    ]
    for envelope in bad_envelopes:
        with pytest.raises(ValidationError):
            wire.JsonRpcErrorResponse.model_validate(envelope)


# --------------------------------------------------------------------------- #
# 8. Paths
# --------------------------------------------------------------------------- #

DOTDOT_SAMPLES = ["../x", "a/../b", "..", "a/.."]
HOST_BAD = DOTDOT_SAMPLES + [
    "C:\\proj\\..\\other", "a\\..\\b", "..\\x", "", " lead", "trail ", "a\x00b", "ok\n", "\tx", "x\r", "\n", " ",
    "a/..\n", "x\x0b", "\x0cx",
]
HOST_GOOD = [
    "C:\\Users\\me\\proj",
    "/home/me/proj",
    "relative/dir",
    "name..with..dots",
    "a/..b/c",
    "\\\\server\\share\\proj",
    "C:/Users/me/My Project",
    "...",
    "multi\nline/dir",
    "x",
]
PROJECT_BAD = DOTDOT_SAMPLES + ["/abs/x", "C:/x", "C:\\x", "~/x", "a\\b", "", "a//b", "./a", "a/./b", "a/", "a\x00b"]
PROJECT_GOOD = ["runs/r1/outputs/slice.f32", "a..b/c", "01_Geometry/stackup.json", ".cache/model.glb"]


def test_path_field_classification_is_complete() -> None:
    assert dict(wire.PATH_FIELD_KINDS) == {
        "project_dir": "host",
        "target_dir": "host",
        "target_project_dir": "host",
        "project_file": "host",
        "installed_path": "host",
        "file_path": "project",
        "mesh_binary_path": "project",
        "preview_mesh_path": "project",
        "stackup_path": "project",
        "log_path": "project",
        "snapshot_dir": "project",
        "data_f32_path": "project",
        "volume_f32_path": "project",
    }
    # Every path-like field of every wire model is classified, and every
    # classified name exists on at least one wire model.
    assert {field for _, field in PATH_FIELDS} == set(wire.PATH_FIELD_KINDS)
    assert len(PATH_FIELDS) == 24
    # The 6.1 params that take a project directory all use the same host type.
    with_project_dir = [cls.__name__ for cls, field in PATH_FIELDS if field == "project_dir"]
    assert len(with_project_dir) == 11


@pytest.mark.parametrize("model,field", PATH_FIELDS, ids=[f"{c.__name__}.{f}" for c, f in PATH_FIELDS])
def test_every_path_field_enforces_its_kind(model: type[BaseModel], field: str) -> None:
    kind = wire.PATH_FIELD_KINDS[field]
    example = MODEL_EXAMPLES[model]
    assert field in example, "example must exercise the path field"
    model.model_validate(example)
    validator = Draft202012Validator(model.model_json_schema())
    bad_samples = HOST_BAD if kind == "host" else PROJECT_BAD
    good_samples = HOST_GOOD if kind == "host" else PROJECT_GOOD
    for bad in bad_samples:
        with pytest.raises(ValidationError):
            model.model_validate(_with(example, **{field: bad}))
        assert not validator.is_valid(_with(example, **{field: bad})), repr(bad)
    for good in good_samples:
        assert getattr(model.model_validate(_with(example, **{field: good})), field) == good
        assert validator.is_valid(_with(example, **{field: good})), repr(good)
    for not_a_string in (None, 3, ["a"]):
        if not_a_string is None and not model.model_fields[field].is_required():
            continue
        with pytest.raises(ValidationError):
            model.model_validate(_with(example, **{field: not_a_string}))
    # Cross-kind: host fields take absolute paths, project fields never do.
    absolute = "C:\\Users\\me\\proj"
    if kind == "host":
        model.model_validate(_with(example, **{field: absolute}))
    else:
        with pytest.raises(ValidationError):
            model.model_validate(_with(example, **{field: absolute}))
    # The exported schema carries the pattern for schema-only validators.
    prop = model.model_json_schema()["properties"][field]
    patterns = [node["pattern"] for node in _walk(prop) if "pattern" in node]
    expected = wire.HOST_PATH_JSON_PATTERN if kind == "host" else run_contract.RUN_REL_PATH_JSON_PATTERN
    assert patterns == [expected]


def test_host_path_pattern_agrees_with_validator() -> None:
    for sample in HOST_GOOD:
        assert wire.validate_host_path(sample) == sample
        assert re.search(wire.HOST_PATH_JSON_PATTERN, sample) is not None, sample
    for sample in HOST_BAD:
        with pytest.raises(ValueError):
            wire.validate_host_path(sample)
        assert re.search(wire.HOST_PATH_JSON_PATTERN, sample) is None, repr(sample)


def test_project_path_pattern_agrees_with_validator() -> None:
    for sample in PROJECT_GOOD:
        assert wire.validate_wire_path(sample, kind="project") == sample
        assert re.search(run_contract.RUN_REL_PATH_JSON_PATTERN, sample) is not None, sample
    for sample in PROJECT_BAD:
        with pytest.raises(ValueError):
            wire.validate_wire_path(sample, kind="project")
        assert re.search(run_contract.RUN_REL_PATH_JSON_PATTERN, sample) is None, repr(sample)


def test_validate_wire_path_is_the_single_shared_entry_point() -> None:
    assert wire.validate_wire_path("runs/r1/file.bin", kind="project") == "runs/r1/file.bin"
    assert wire.validate_wire_path("C:\\proj", kind="host") == "C:\\proj"
    for kind in ("project", "host"):
        for sample in DOTDOT_SAMPLES:
            with pytest.raises(ValueError):
                wire.validate_wire_path(sample, kind=kind)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unknown path kind"):
        wire.validate_wire_path("x", kind="other")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        wire.validate_wire_path(3, kind="host")  # type: ignore[arg-type]
    # The project kind is the models.py validator, not a copy.
    project_adapter = TypeAdapter(models.ProjectRelPath)
    for sample in PROJECT_GOOD + PROJECT_BAD:
        try:
            project_adapter.validate_python(sample)
            accepted_by_models = True
        except ValidationError:
            accepted_by_models = False
        try:
            wire.validate_wire_path(sample, kind="project")
            accepted_by_wire = True
        except ValueError:
            accepted_by_wire = False
        assert accepted_by_models == accepted_by_wire, repr(sample)


# --------------------------------------------------------------------------- #
# 9. Payload shape checks
# --------------------------------------------------------------------------- #


def _assert_payload_rejected(query: str, **changes: Any) -> None:
    with pytest.raises(ValidationError):
        wire.validate_results_payload(query, _with(PAYLOAD_EXAMPLES[query], **changes))


def test_sparam_shape_checks() -> None:
    good = wire.SparamPayload.model_validate(PAYLOAD_EXAMPLES["sparam"])
    assert (len(good.s_re), len(good.s_re[0]), len(good.s_re[0][0])) == (3, 2, 2)
    s_re = PAYLOAD_EXAMPLES["sparam"]["s_re"]
    _assert_payload_rejected("sparam", z0_ohm=[50.0])
    _assert_payload_rejected("sparam", z0_ohm=[50.0, 50.0, 50.0])
    _assert_payload_rejected("sparam", s_re=s_re[:2])
    _assert_payload_rejected("sparam", s_re=[*s_re, s_re[0]])
    _assert_payload_rejected("sparam", s_re=[s_re[0], s_re[1], [s_re[2][0]]])
    _assert_payload_rejected("sparam", s_re=[s_re[0], s_re[1], [s_re[2][0], [0.6]]])
    _assert_payload_rejected("sparam", s_im=s_re[:1])
    _assert_payload_rejected("sparam", s_im=[[[0.0]], [[0.0]], [[0.0]]])
    _assert_payload_rejected("sparam", n_ports=0)
    _assert_payload_rejected("sparam", n_ports=3)
    _assert_payload_rejected("sparam", freqs_hz=[])
    _assert_payload_rejected("sparam", freqs_hz=[2.4e9, 2.45e9])
    with pytest.raises(ValidationError, match=r"s_re\[2\]\[1\]"):
        wire.SparamPayload.model_validate(
            _with(PAYLOAD_EXAMPLES["sparam"], s_re=[s_re[0], s_re[1], [s_re[2][0], [0.6]]])
        )
    one_port = {"freqs_hz": [1.0e9], "n_ports": 1, "z0_ohm": [75.0], "s_re": [[[0.1]]], "s_im": [[[-0.2]]]}
    assert wire.SparamPayload.model_validate(one_port).n_ports == 1


def test_radiation_shape_checks() -> None:
    gain = PAYLOAD_EXAMPLES["radiation"]["gain_dbi"]
    _assert_payload_rejected("radiation", theta_rad=[0.0, 1.0])
    _assert_payload_rejected("radiation", gain_dbi=gain[:2])
    _assert_payload_rejected("radiation", gain_dbi=[gain[0], gain[1], [1.0]])
    _assert_payload_rejected("radiation", phi_rad=[0.0])
    _assert_payload_rejected("radiation", theta_rad=[])
    _assert_payload_rejected("radiation", freq_hz=0.0)
    _assert_payload_rejected("radiation", efficiency=-0.1)
    with pytest.raises(ValidationError, match=r"gain_dbi\[2\]"):
        wire.RadiationPayload.model_validate(
            _with(PAYLOAD_EXAMPLES["radiation"], gain_dbi=[gain[0], gain[1], [1.0]])
        )


def test_emc_shape_checks() -> None:
    _assert_payload_rejected("emc", e_field_dbuv_m=[28.5, 35.25])
    _assert_payload_rejected("emc", limit_dbuv_m=[40.0, 47.0, 47.0, 47.0])
    _assert_payload_rejected("emc", freqs_hz=[3.0e7])
    _assert_payload_rejected("emc", freqs_hz=[])
    # All three arrays empty: equal lengths, so only the non-empty rule can refuse it.
    _assert_payload_rejected("emc", freqs_hz=[], e_field_dbuv_m=[], limit_dbuv_m=[])
    _assert_payload_rejected("emc", limit_mask_id="")


def test_field_slice_checks() -> None:
    _assert_payload_rejected("field_slice", min_val=3.0, max_val=2.0)
    _assert_payload_rejected("field_slice", nx=0)
    _assert_payload_rejected("field_slice", ny=0)
    _assert_payload_rejected("field_slice", nx=1.5)
    _assert_payload_rejected("field_slice", origin_m=[0.0, 0.0])
    _assert_payload_rejected("field_slice", u_axis_m=[1.0, 0.0, 0.0, 0.0])
    _assert_payload_rejected("field_slice", freq_hz=-1.0)
    flat = wire.FieldSlicePayload.model_validate(_with(PAYLOAD_EXAMPLES["field_slice"], min_val=2.0, max_val=2.0))
    assert flat.min_val == flat.max_val == 2.0
    assert type(flat.origin_m) is tuple


def test_sar_checks() -> None:
    for mass in (1, 10):
        assert wire.SarPayload.model_validate(_with(PAYLOAD_EXAMPLES["sar"], mass_g=mass)).mass_g == mass
    for mass in (5, 0, 1.5, 1.0, True, "1", "10", None):
        _assert_payload_rejected("sar", mass_g=mass)
    _assert_payload_rejected("sar", dims=[64, 0, 48])
    _assert_payload_rejected("sar", dims=[64, 64])
    _assert_payload_rejected("sar", dims=[64, 64, -1])
    _assert_payload_rejected("sar", peak_w_kg=-0.1)
    _assert_payload_rejected("sar", bbox_si={"min_m": [0, 0, 0]})
    schema = wire.SarPayload.model_json_schema()
    assert schema["properties"]["mass_g"]["enum"] == [1, 10]


@pytest.mark.parametrize("bad_number", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_floats_are_rejected(bad_number: float) -> None:
    _assert_payload_rejected("field_slice", max_val=bad_number)
    _assert_payload_rejected("radiation", peak_gain_dbi=bad_number)
    _assert_payload_rejected("emc", min_margin_db=bad_number)
    _assert_payload_rejected("sar", peak_w_kg=bad_number)
    nested = _clone(PAYLOAD_EXAMPLES["sparam"])
    nested["s_re"][1][0][1] = bad_number
    with pytest.raises(ValidationError):
        wire.validate_results_payload("sparam", nested)
    with pytest.raises(ValidationError):
        wire.validate_result(
            "emengine/geometry/build", _with(RESULT_EXAMPLES["emengine/geometry/build"], build_ms=bad_number)
        )


def test_payloads_keep_the_frozen_field_names_without_a_discriminator() -> None:
    frozen = {
        wire.SparamPayload: ["freqs_hz", "n_ports", "z0_ohm", "s_re", "s_im"],
        wire.RadiationPayload: ["freq_hz", "theta_rad", "phi_rad", "gain_dbi", "peak_gain_dbi", "efficiency"],
        wire.FieldSlicePayload: [
            "freq_hz", "nx", "ny", "origin_m", "u_axis_m", "v_axis_m", "min_val", "max_val", "data_f32_path",
        ],
        wire.SarPayload: ["mass_g", "peak_w_kg", "peak_location_m", "volume_f32_path", "dims", "bbox_si"],
        wire.EmcPayload: [
            "freqs_hz", "e_field_dbuv_m", "limit_mask_id", "limit_dbuv_m", "min_margin_db", "worst_freq_hz",
        ],
    }
    for model, fields in frozen.items():
        assert list(model.model_fields) == fields
        assert all(model.model_fields[name].is_required() for name in fields)


# --------------------------------------------------------------------------- #
# 10. Field names of the 6.1 table and health
# --------------------------------------------------------------------------- #


def test_request_and_response_field_names_match_the_frozen_table() -> None:
    frozen: dict[str, tuple[list[str], list[str], list[str]]] = {
        # method: (required params, optional params, result fields)
        "emengine/health": ([], [], ["schema_version", "python_version", "runtimes"]),  # CD-054
        "emengine/project/create": (
            ["target_dir", "name", "domain_profile"], ["template_id"], ["project_file", "manifest"],
        ),
        "emengine/project/load": (
            ["project_dir"], [],
            ["manifest", "parameters", "geometry", "stackup", "materials", "setup", "solver", "post",
             "etags"],  # CD-054
        ),
        "emengine/module/save": (
            ["project_dir", "module", "payload"], ["expected_etag"], ["saved", "etag", "diagnostics"],
        ),
        "emengine/project/validate": (
            ["project_dir"], [], ["valid", "diagnostics", "estimated_ram_mb", "warnings"],
        ),
        "emengine/geometry/build": (
            ["project_dir"], ["changed_node_ids"], ["mesh_binary_path", "face_map", "bbox_si", "build_ms"],
        ),
        "emengine/mesh/preview": (
            ["project_dir", "solver_engine"], [], ["preview_mesh_path", "cell_count", "min_quality", "est_ram_mb"],
        ),
        "emengine/eda/import": (
            ["project_dir", "file_path", "format"], ["stackup_preset"],
            ["stackup_path", "imported_layers", "geometry_node_id", "candidate_ports"],
        ),
        "emengine/solve/start": (
            ["project_dir"], ["override_solver"], ["run_id", "pid", "log_path", "snapshot_dir"],
        ),
        "emengine/solve/cancel": (["run_id"], [], ["cancelled"]),
        "emengine/runs/list": (["project_dir"], [], ["runs"]),
        "emengine/results/load": (
            ["project_dir", "run_id", "query"], ["freq_hz", "plane", "offset_si", "component"], [],
        ),
        "emengine/packages/list": ([], ["filter", "domain"], ["packages"]),
        "emengine/packages/install": (
            ["package_id", "version"], ["target_project_dir"],
            ["installed_path", "verified_ed25519", "verified_sha256"],
        ),
    }
    assert list(frozen) == METHOD_NAMES_FROZEN
    for method, (required, optional, result_fields) in frozen.items():
        spec = wire.METHODS[method]
        fields = spec.params.model_fields
        assert list(fields) == required + optional, method
        assert [n for n, f in fields.items() if f.is_required()] == required, method
        if method != "emengine/results/load":
            assert list(spec.result.model_fields) == result_fields, method
    assert list(wire.ProjectDiagnosticsParams.model_fields) == ["project_dir", "diagnostics"]
    assert list(wire.GeometryUpdatedParams.model_fields) == [
        "project_dir", "mesh_binary_path", "face_map", "bbox_si",
    ]
    assert list(wire.JsonRpcError.model_fields) == ["code", "message", "data"]


def test_health_has_exactly_the_six_strict_runtime_booleans() -> None:
    assert list(wire.HealthRuntimes.model_fields) == ["kernel", "emerge", "openems", "nec2c", "gmsh", "build123d"]
    good = RESULT_EXAMPLES["emengine/health"]["runtimes"]
    for key in good:
        with pytest.raises(ValidationError):
            wire.HealthRuntimes.model_validate({k: v for k, v in good.items() if k != key})
        for not_bool in (1, 0, "true", None, 1.0):
            with pytest.raises(ValidationError):
                wire.HealthRuntimes.model_validate({**good, key: not_bool})
    with pytest.raises(ValidationError):
        wire.HealthRuntimes.model_validate({**good, "palace": False})
    with pytest.raises(ValidationError):
        wire.HealthResult.model_validate({"python_version": "", "runtimes": good})
    with pytest.raises(ValidationError):
        wire.HealthResult.model_validate({"runtimes": good})
    assert wire.HealthParams.model_validate({}) == wire.HealthParams()
    assert wire.dump_wire(wire.HealthParams()) == {}
    with pytest.raises(ValidationError):
        wire.HealthParams.model_validate({"x": 1})
    for not_object in (None, [], "x"):
        with pytest.raises(ValidationError):
            wire.validate_params("emengine/health", not_object)


# --------------------------------------------------------------------------- #
# 11. Typing decisions
# --------------------------------------------------------------------------- #


def test_eda_import_format_uses_the_model_vocabulary() -> None:
    base = {"project_dir": HOST_DIR, "file_path": "imports/board.kicad_pcb"}
    assert list(get_args(wire.EdaFormat)) == ["kicad_pcb", "gdsii"]
    assert get_args(wire.EdaFormat) == get_args(models.ImportEdaNode.model_fields["format"].annotation)
    for fmt in ("kicad_pcb", "gdsii"):
        assert wire.EdaImportParams.model_validate({**base, "format": fmt}).format == fmt
    for fmt in ("kicad", "gds", "GDSII", "", None):
        with pytest.raises(ValidationError):
            wire.EdaImportParams.model_validate({**base, "format": fmt})
    with pytest.raises(ValidationError):
        wire.EdaImportParams.model_validate({**base, "format": "gdsii", "stackup_preset": ""})


@pytest.mark.parametrize(
    "model,field",
    [(wire.MeshPreviewParams, "solver_engine"), (wire.SolveStartParams, "override_solver")],
)
def test_solver_name_fields_use_the_five_engine_enum(model: type[BaseModel], field: str) -> None:
    assert list(get_args(run_contract.SolverEngine)) == ENGINES_FROZEN
    assert get_args(run_contract.SolverEngine) == get_args(models.SolverConfig.model_fields["engine"].annotation)
    for engine in ENGINES_FROZEN:
        assert getattr(model.model_validate({"project_dir": HOST_DIR, field: engine}), field) == engine
    for engine in ("palace", "gmsh", "EMerge", "", "nec2"):
        with pytest.raises(ValidationError):
            model.model_validate({"project_dir": HOST_DIR, field: engine})
    schema = model.model_json_schema()
    enums = [node["enum"] for node in _walk(schema["properties"][field]) if "enum" in node]
    assert enums == [ENGINES_FROZEN]


def test_mesh_preview_requires_solver_engine() -> None:
    with pytest.raises(ValidationError):
        wire.MeshPreviewParams.model_validate({"project_dir": HOST_DIR})


def test_domain_profile_fields() -> None:
    profiles = ["rf_3d", "pcb_rfic", "bio_sar", "emc_emi"]
    assert list(get_args(wire.DomainProfile)) == profiles
    for profile in profiles:
        assert wire.PackagesListParams.model_validate({"domain": profile}).domain == profile
        assert wire.ProjectCreateParams.model_validate(
            {"target_dir": POSIX_DIR, "name": "p", "domain_profile": profile}
        ).domain_profile == profile
    for profile in ("antenna", "rf", "RF_3D", ""):
        with pytest.raises(ValidationError):
            wire.PackagesListParams.model_validate({"domain": profile})
        with pytest.raises(ValidationError):
            wire.ProjectCreateParams.model_validate({"target_dir": POSIX_DIR, "name": "p", "domain_profile": profile})


PROJECT_NAMES_GOOD = ["My Patch 2.4GHz", "x" * 128, "a", "patch_2g4", "v1.0-final", "..a", "a.."]
PROJECT_NAMES_BAD = [
    "", "a/b", "a\\b", "..", ".", " x", "x ", "a:b", "con\x01", "x" * 129, "a*b", "a?b", 'a"b', "a<b", "a>b",
    "a|b", "a\x00b", "tab\tname", "line\n",
]


def test_project_name_is_one_safe_path_segment() -> None:
    def build(name: Any) -> dict[str, Any]:
        return {"target_dir": POSIX_DIR, "name": name, "domain_profile": "rf_3d"}

    validator = Draft202012Validator(wire.ProjectCreateParams.model_json_schema())
    for name in PROJECT_NAMES_GOOD:
        assert wire.ProjectCreateParams.model_validate(build(name)).name == name
        assert re.search(wire.PROJECT_NAME_JSON_PATTERN, name) is not None, repr(name)
        assert validator.is_valid(build(name)), repr(name)
    for name in PROJECT_NAMES_BAD:
        with pytest.raises(ValidationError):
            wire.ProjectCreateParams.model_validate(build(name))
        assert re.search(wire.PROJECT_NAME_JSON_PATTERN, name) is None, repr(name)
        assert not validator.is_valid(build(name)), repr(name)
    with pytest.raises(ValidationError):
        wire.ProjectCreateParams.model_validate(build(None))
    with pytest.raises(ValidationError):
        wire.ProjectCreateParams.model_validate({**build("ok"), "template_id": ""})


def test_ids_are_uuid_v7_and_run_ids_are_safe_segments() -> None:
    assert wire.GeometryBuildParams.model_validate(
        {"project_dir": HOST_DIR, "changed_node_ids": [U[1]]}
    ).changed_node_ids == [uuid7(1)]
    assert wire.GeometryBuildParams.model_validate({"project_dir": HOST_DIR, "changed_node_ids": []}).changed_node_ids == []
    for bad in ([UUID_V4], ["not-a-uuid"], [U[1], UUID_V4], U[1]):
        with pytest.raises(ValidationError):
            wire.GeometryBuildParams.model_validate({"project_dir": HOST_DIR, "changed_node_ids": bad})
    with pytest.raises(ValidationError):
        wire.EdaImportResult.model_validate(_with(RESULT_EXAMPLES["emengine/eda/import"], geometry_node_id=UUID_V4))
    for run_id in ("a/b", "../x", "", "ok\n", "a b", "-lead", "x" * 129):
        with pytest.raises(ValidationError):
            wire.SolveStartResult.model_validate(_with(RESULT_EXAMPLES["emengine/solve/start"], run_id=run_id))
        with pytest.raises(ValidationError):
            wire.SolveCancelParams.model_validate({"run_id": run_id})
        with pytest.raises(ValidationError):
            wire.ResultsLoadParams.model_validate(_load_params(run_id=run_id, query="sparam"))
    assert wire.SolveCancelParams.model_validate({"run_id": str(uuid7(3))}).run_id == str(uuid7(3))


@pytest.mark.parametrize(
    "method,field",
    [
        ("emengine/project/validate", "estimated_ram_mb"),
        ("emengine/geometry/build", "build_ms"),
        ("emengine/mesh/preview", "est_ram_mb"),
        ("emengine/mesh/preview", "cell_count"),
        ("emengine/solve/start", "pid"),
    ],
)
def test_non_negative_result_fields(method: str, field: str) -> None:
    with pytest.raises(ValidationError):
        wire.validate_result(method, _with(RESULT_EXAMPLES[method], **{field: -1}))
    assert getattr(wire.validate_result(method, _with(RESULT_EXAMPLES[method], **{field: 0})), field) == 0


def test_nested_shared_models_are_validated_inside_wire_results() -> None:
    plane_wave_without_vectors = _with(PORT, kind="plane_wave")
    with pytest.raises(ValidationError):
        wire.validate_result(
            "emengine/eda/import",
            _with(RESULT_EXAMPLES["emengine/eda/import"], candidate_ports=[plane_wave_without_vectors]),
        )
    with pytest.raises(ValidationError):
        wire.validate_result("emengine/runs/list", {"runs": [_with(RUN_METADATA, status="running")]})
    with pytest.raises(ValidationError):
        wire.validate_result("emengine/packages/list", {"packages": [_with(PACKAGE, kind="plugin")]})
    with pytest.raises(ValidationError):
        wire.validate_notification(
            "emengine/project/diagnostics",
            {"project_dir": HOST_DIR, "diagnostics": [_with(DIAG_ERROR, code=-32000)]},
        )
    with pytest.raises(ValidationError):
        wire.validate_notification(
            "emengine/project/diagnostics",
            {"project_dir": HOST_DIR, "diagnostics": [_with(DIAG_ERROR, file_rel_path="../geometry.json")]},
        )
    with pytest.raises(ValidationError):
        wire.validate_result(
            "emengine/project/create",
            _with(RESULT_EXAMPLES["emengine/project/create"], manifest=_with(MANIFEST, project_id=UUID_V4)),
        )


def test_solve_event_notification_is_the_run_contract_event() -> None:
    for kind, example in EVENT_EXAMPLES.items():
        parsed = wire.validate_notification("emengine/solve/event", example)
        assert parsed == run_contract.RUN_EVENT_ADAPTER.validate_python(example)
        assert parsed.kind == kind
        # The relayed params are the same object a shim wrote to progress.jsonl.
        assert run_contract.parse_event_line(run_contract.dump_event_line(parsed)) == parsed
        assert wire.dump_wire(parsed) == parsed.model_dump(mode="json")
    for bad in (
        _with(EVENT_EXAMPLES["stage"], kind="log"),
        {k: v for k, v in EVENT_EXAMPLES["metric"].items() if k != "kind"},
        _with(EVENT_EXAMPLES["error"], code=-32000),
        _with(EVENT_EXAMPLES["artifact"], rel_path="../outside.s2p"),
        _with(EVENT_EXAMPLES["complete"], schema_version="1.0.0"),
    ):
        with pytest.raises(ValidationError):
            wire.validate_notification("emengine/solve/event", bad)


# --------------------------------------------------------------------------- #
# 12. JSON Schema export surface
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("name", sorted(wire.WIRE_TYPES))
def test_json_schema_generation_for_every_wire_type(name: str) -> None:
    schema = TypeAdapter(wire.WIRE_TYPES[name]).json_schema()
    Draft202012Validator.check_schema(schema)
    object_nodes = [node for node in _walk(schema) if isinstance(node.get("properties"), dict) and node.get("type") == "object"]
    for node in object_nodes:
        assert node.get("additionalProperties") is False, node.get("title")
    # Deterministic: generating twice gives the same canonical text.
    again = TypeAdapter(wire.WIRE_TYPES[name]).json_schema()
    assert serialize.dumps(schema) == serialize.dumps(again)


def test_wire_types_table_is_complete() -> None:
    assert len(wire.WIRE_TYPES) == 40
    assert wire.WIRE_TYPES["ResultsPayload"] is wire.ResultsPayload
    assert wire.WIRE_TYPES["SolveEventParams"] is run_contract.RunEvent
    for name, tp in wire.WIRE_TYPES.items():
        if isinstance(tp, type):
            assert tp.__name__ == name
    for spec in wire.METHODS.values():
        assert spec.params_json_schema() == TypeAdapter(spec.params).json_schema()
        assert spec.result_json_schema() == TypeAdapter(spec.result).json_schema()
    for nspec in wire.NOTIFICATIONS.values():
        assert nspec.params_json_schema() == TypeAdapter(nspec.params).json_schema()
    results_schema = wire.METHODS["emengine/results/load"].result_json_schema()
    assert [branch["$ref"].rsplit("/", 1)[-1] for branch in results_schema["anyOf"]] == [
        "SparamPayload", "RadiationPayload", "FieldSlicePayload", "SarPayload", "EmcPayload",
    ]


def test_json_schema_alone_rejects_the_main_contract_violations() -> None:
    violations: list[tuple[Any, dict[str, Any]]] = [
        (wire.EdaImportParams, _with(PARAMS_EXAMPLES["emengine/eda/import"], file_path="../x")),
        (wire.ProjectLoadParams, {"project_dir": "C:\\a\\..\\b"}),
        (wire.JsonRpcError, {"code": -32000, "message": "bad"}),
        (wire.ResultsLoadParams, _load_params(query="bogus")),
        (wire.ModuleSaveParams, _save_params(module="mesh")),
        (wire.EdaImportParams, _with(PARAMS_EXAMPLES["emengine/eda/import"], format="kicad")),
        (wire.MeshPreviewParams, {"project_dir": HOST_DIR, "solver_engine": "palace"}),
        (wire.HealthResult, {"python_version": "3.12.8", "runtimes": {"kernel": True}}),
        (wire.ModuleSaveResult, {"saved": True, "etag": "A" * 64, "diagnostics": []}),
        (wire.SarPayload, _with(PAYLOAD_EXAMPLES["sar"], mass_g=5)),
        (wire.GeometryBuildParams, {"project_dir": HOST_DIR, "changed_node_ids": "nope"}),
    ]
    for tp, data in violations:
        assert not _schema_valid(tp, data), (tp.__name__, data)
        with pytest.raises(ValidationError):
            TypeAdapter(tp).validate_python(data)


# --------------------------------------------------------------------------- #
# 13. Isolation and reuse
# --------------------------------------------------------------------------- #


def test_wire_module_is_isolated_from_solver_packages() -> None:
    source = Path(wire.__file__).read_text(encoding="utf-8")
    assert re.search(
        r"^\s*(import|from)\s+(emerge|gmsh|openems|nec2c|palace|CSXCAD)\b", source, re.MULTILINE
    ) is None
    for token in ("eval(", "exec(", "importlib", "ctypes", "__import__"):
        assert token not in source, token
    for module in ("emerge", "gmsh", "openems", "nec2c", "palace", "CSXCAD"):
        assert module not in sys.modules, module
    imported = set(re.findall(r"^(?:from|import)\s+([A-Za-z_][\w.]*)", source, re.MULTILINE))
    assert imported == {
        "__future__", "enum", "functools", "re", "collections.abc", "dataclasses", "types", "typing",
        "pydantic", "emengine.schema.errors", "emengine.schema.models", "emengine.schema.run_contract",
    }


def test_wire_module_reuses_shared_types_instead_of_redefining_them() -> None:
    source = Path(wire.__file__).read_text(encoding="utf-8")
    assert re.search(
        r"^class (Diagnostic|QuickFix|ErrorCode|ProjectManifest|RunMetadata|TopologicalRef|BoundingBoxSI|"
        r"PortSpec|PackageManifest|SolverConfig|StageEvent|MetricEvent|ArtifactEvent|CompleteEvent|ErrorEvent)\b",
        source,
        re.MULTILINE,
    ) is None
    assert wire.Diagnostic is errors.Diagnostic
    assert wire.ErrorCode is errors.ErrorCode
    assert wire.FaceMap is models.FaceMap
    assert wire.RunEvent is run_contract.RunEvent
    assert wire.SolverEngine is run_contract.SolverEngine
    assert wire.RunId is run_contract.RunId

    def item_type(model: type[BaseModel], field: str) -> Any:
        return get_args(model.model_fields[field].annotation)[0]

    assert wire.ProjectCreateResult.model_fields["manifest"].annotation is models.ProjectManifest
    assert wire.ProjectLoadResult.model_fields["manifest"].annotation is models.ProjectManifest
    assert item_type(wire.ProjectDiagnosticsParams, "diagnostics") is errors.Diagnostic
    assert item_type(wire.ModuleSaveResult, "diagnostics") is errors.Diagnostic
    assert item_type(wire.ProjectValidateResult, "diagnostics") is errors.Diagnostic
    assert item_type(wire.JsonRpcErrorData, "diagnostics") is errors.Diagnostic
    assert item_type(wire.RunsListResult, "runs") is models.RunMetadata
    assert item_type(wire.PackagesListResult, "packages") is models.PackageManifest
    assert item_type(wire.EdaImportResult, "candidate_ports") is models.PortSpec
    for model in (wire.GeometryBuildResult, wire.GeometryUpdatedParams, wire.SarPayload):
        assert model.model_fields["bbox_si"].annotation is models.BoundingBoxSI
    for cls in WIRE_MODEL_CLASSES:
        assert issubclass(cls, models.EMEngineModel), cls.__name__
        assert cls.model_config.get("extra") == "forbid", cls.__name__
        assert cls.model_config.get("allow_inf_nan") is False, cls.__name__
        assert cls.__doc__, cls.__name__
    assert sorted(set(wire.__all__)) == sorted(wire.__all__)
    assert all(hasattr(wire, name) for name in wire.__all__)


def test_only_the_health_result_carries_the_wire_schema_version() -> None:
    # CD-054 (decides CD-038): the kernel states its wire version once, in the health
    # response. No other request or response has a schema_version field of its own; the
    # version also travels inside the manifest, module roots and run events.
    for cls in WIRE_MODEL_CLASSES:
        if cls is wire.HealthResult:
            field = cls.model_fields["schema_version"]
            assert field.is_required() and get_args(field.annotation) == ("1.0.1",)
            continue
        assert "schema_version" not in cls.model_fields, cls.__name__
    health = _clone(RESULT_EXAMPLES["emengine/health"])
    for bad in ("1.0.0", "1.0.2", "", None, 1):
        with pytest.raises(ValidationError):
            wire.validate_result("emengine/health", _with(health, schema_version=bad))
        assert not _schema_valid(wire.HealthResult, _with(health, schema_version=bad))
    missing = _clone(health)
    del missing["schema_version"]
    with pytest.raises(ValidationError):
        wire.validate_result("emengine/health", missing)
    assert not _schema_valid(wire.HealthResult, missing)
    loaded = wire.dump_wire(
        wire.validate_result("emengine/project/load", RESULT_EXAMPLES["emengine/project/load"])
    )
    assert loaded["manifest"]["schema_version"] == "1.0.1"
    assert all(loaded[module]["schema_version"] == "1.0.1" for module in MODULES_FROZEN)
    assert models.SCHEMA_VERSION == "1.0.1"


# --------------------------------------------------------------------------- #
# 14. 1R interim review (2026-12-14) regression tests
# --------------------------------------------------------------------------- #


def _wire_def(name: str) -> dict[str, Any]:
    """Return one wire type as a self-contained schema taken from wire.schema.json."""
    bundle = serialize.loads(
        (Path(run_contract.GENERATED_JSON_DIR) / "wire.schema.json").read_bytes()
    )
    return {"$ref": f"#/$defs/{name}", "$defs": bundle["$defs"]}


def test_error_response_requires_the_jsonrpc_member() -> None:
    """CD-043: JSON-RPC 2.0 requires ``jsonrpc``; it has no default on any side."""
    without = {"id": 1, "error": ERROR_OBJECT_EXAMPLE}
    with pytest.raises(ValidationError) as exc_info:
        wire.JsonRpcErrorResponse.model_validate(without)
    assert exc_info.value.errors()[0]["loc"] == ("jsonrpc",)
    assert exc_info.value.errors()[0]["type"] == "missing"
    assert wire.JsonRpcErrorResponse.model_fields["jsonrpc"].is_required()

    assert not _schema_valid(wire.JsonRpcErrorResponse, without)
    disk = Draft202012Validator(_wire_def("JsonRpcErrorResponse"))
    assert not disk.is_valid(without)
    assert disk.is_valid(ERROR_RESPONSE_EXAMPLE)
    assert "jsonrpc" in _wire_def("JsonRpcErrorResponse")["$defs"]["JsonRpcErrorResponse"]["required"]

    typescript = (
        Path(run_contract.GENERATED_JSON_DIR).parent / "typescript" / "wire.ts"
    ).read_text(encoding="utf-8")
    assert 'jsonrpc: "2.0";' in typescript
    assert "jsonrpc?:" not in typescript


def test_generated_typescript_requires_kind_on_every_geometry_node() -> None:
    """CD-043: ``kind`` is the union tag, so ``kind?:`` must not appear in models.ts."""
    typescript = (
        Path(run_contract.GENERATED_JSON_DIR).parent / "typescript" / "models.ts"
    ).read_text(encoding="utf-8")
    assert "kind?:" not in typescript
    for tag in ("primitive", "boolean", "transform", "import_cad", "import_eda", "voxel_phantom"):
        assert f'kind: "{tag}";' in typescript, tag


@pytest.mark.parametrize(
    "fields",
    [
        {"query": "sparam", "plane": "xy"},
        {"query": "radiation", "offset_si": 0.0},
        {"query": "sar", "component": "Ex"},
        {"query": "emc", "plane": "xz"},
        {"query": "sparam", "freq_hz": 1e9},
        {"query": "emc", "freq_hz": 1e9},
    ],
)
def test_results_load_option_rules_are_mirrored_in_the_json_schema(
    fields: dict[str, Any],
) -> None:
    """CD-035(b) holds for a client that validates with the JSON Schema alone."""
    params = _load_params(**fields)
    with pytest.raises(ValidationError):
        wire.ResultsLoadParams.model_validate(params)
    assert not _schema_valid(wire.ResultsLoadParams, params)
    assert not Draft202012Validator(_wire_def("ResultsLoadParams")).is_valid(params)


@pytest.mark.parametrize(
    "fields",
    [
        {"query": "field_slice", "plane": "xy", "offset_si": 0.0, "component": "Ex", "freq_hz": 1e9},
        {"query": "radiation", "freq_hz": 1e9},
        {"query": "sar", "freq_hz": 9e8},
        {"query": "sparam"},
        {"query": "emc"},
        {"query": "sparam", "plane": None, "offset_si": None, "component": None, "freq_hz": None},
    ],
)
def test_results_load_allowed_option_sets_pass_pydantic_and_json_schema(
    fields: dict[str, Any],
) -> None:
    params = _load_params(**fields)
    wire.ResultsLoadParams.model_validate(params)
    assert _schema_valid(wire.ResultsLoadParams, params)
    assert Draft202012Validator(_wire_def("ResultsLoadParams")).is_valid(params)


def test_runs_list_run_ids_are_safe_segments() -> None:
    """CD-034: a run_id returned by runs/list is usable in results/load and solve/cancel."""
    good = wire.RunsListResult.model_validate({"runs": [RUN_METADATA]})
    listed = good.runs[0].run_id
    wire.SolveCancelParams.model_validate({"run_id": listed})
    wire.ResultsLoadParams.model_validate(_load_params(run_id=listed, query="sparam"))
    for run_id in ("../../etc", "a/b", "", "ok\n", "a b", "-lead", "x" * 129):
        with pytest.raises(ValidationError):
            wire.RunsListResult.model_validate({"runs": [_with(RUN_METADATA, run_id=run_id)]})
    assert not _schema_valid(wire.RunsListResult, {"runs": [_with(RUN_METADATA, run_id="../../etc")]})


# CD-045: value constraints that are tighter than the plain ``string``/``number``
# of master plan 6.1-6.3. Each entry is (type, valid example, field, rejected value).
CD045_CONSTRAINTS: list[tuple[Any, str, str, Any]] = [
    (wire.HealthResult, "result:emengine/health", "python_version", ""),
    (wire.ProjectCreateParams, "params:emengine/project/create", "template_id", ""),
    (wire.EdaImportParams, "params:emengine/eda/import", "stackup_preset", ""),
    (wire.PackagesInstallParams, "params:emengine/packages/install", "package_id", ""),
    (wire.PackagesInstallParams, "params:emengine/packages/install", "version", ""),
    (wire.RadiationPayload, "payload:radiation", "freq_hz", 0.0),
    (wire.RadiationPayload, "payload:radiation", "freq_hz", -1.0),
    (wire.RadiationPayload, "payload:radiation", "theta_rad", []),
    (wire.RadiationPayload, "payload:radiation", "phi_rad", []),
    (wire.FieldSlicePayload, "payload:field_slice", "freq_hz", 0.0),
    (wire.EmcPayload, "payload:emc", "limit_mask_id", ""),
    (wire.JsonRpcError, "error", "message", ""),
    (wire.ResultsLoadParams, "params:emengine/results/load", "component", ""),
]


def _cd045_example(key: str) -> dict[str, Any]:
    if key == "error":
        return _clone(ERROR_OBJECT_EXAMPLE)
    kind, _, name = key.partition(":")
    if kind == "payload":
        return _clone(PAYLOAD_EXAMPLES[name])
    if name == "emengine/results/load":
        return _load_params(query="field_slice")
    table = PARAMS_EXAMPLES if kind == "params" else RESULT_EXAMPLES
    return _clone(table[name])


@pytest.mark.parametrize(
    "tp,example_key,field,bad_value",
    CD045_CONSTRAINTS,
    ids=[f"{tp.__name__}.{field}={bad!r}" for tp, _, field, bad in CD045_CONSTRAINTS],
)
def test_cd045_recorded_value_constraints(
    tp: Any, example_key: str, field: str, bad_value: Any
) -> None:
    good = _cd045_example(example_key)
    TypeAdapter(tp).validate_python(good)
    assert _schema_valid(tp, good)

    bad = _with(good, **{field: bad_value})
    with pytest.raises(ValidationError) as exc_info:
        TypeAdapter(tp).validate_python(bad)
    assert exc_info.value.errors()[0]["loc"][0] == field
    assert not _schema_valid(tp, bad), "the JSON Schema carries the same constraint"
