"""Tests for EMEngine error codes, diagnostics, RFC 6901 pointers, and exceptions."""

from __future__ import annotations

import ast
import copy
import json
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from emengine.schema import errors as errors_mod
from emengine.schema.errors import (
    Diagnostic,
    EMEngineError,
    ErrorCode,
    QuickFix,
    SchemaInvalidError,
    diagnostics_from_validation_error,
    escape_json_pointer_token,
    loc_to_json_pointer,
)
from emengine.schema.models import GeometryDAG

EXPECTED_ERROR_CODES: dict[str, int] = {
    "SCHEMA_INVALID": -32001,
    "PARAM_SYNTAX": -32002,
    "PARAM_CYCLE": -32003,
    "TOPO_REF_UNRESOLVED": -32004,
    "UNSUPPORTED_FEATURE": -32005,
    "CAD_BUILD_FAILED": -32006,
    "MESH_FAILED": -32007,
    "OOM_RISK": -32008,
    "PROCESS_KILLED_OOM": -32009,
    "PROCESS_CRASHED": -32010,
    "SOLVER_NOT_FOUND": -32011,
    "SOLVER_DIVERGED": -32012,
    "SOLVER_CANCELLED": -32013,
    "SSH_CONNECTION_FAILED": -32014,
    "PKG_SIGNATURE_INVALID": -32015,
    "WRITE_CONFLICT": -32016,
}

GEOMETRY_TAGS: frozenset[str] = frozenset(
    {
        "primitive",
        "boolean",
        "transform",
        "import_cad",
        "import_eda",
        "voxel_phantom",
    }
)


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


def _resolve_rfc6901(doc: Any, pointer: str) -> Any:
    """Resolve an RFC 6901 JSON Pointer against a Python JSON-like structure."""
    if pointer == "":
        return doc
    if not pointer.startswith("/"):
        raise ValueError(f"Invalid RFC 6901 pointer: {pointer!r}")
    cur = doc
    for raw_token in pointer[1:].split("/"):
        token = raw_token.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if token not in cur:
                raise KeyError(token)
            cur = cur[token]
        elif isinstance(cur, list):
            idx = int(token)
            cur = cur[idx]
        else:
            raise TypeError(f"Cannot descend into {type(cur).__name__} with {token!r}")
    return cur


def _sample_geometry_dag_dict() -> dict[str, Any]:
    box_id = str(uuid7(1))
    bool_id = str(uuid7(2))
    vox_id = str(uuid7(3))
    return {
        "schema_version": "1.0.1",
        "nodes": [
            {
                "id": box_id,
                "name": "box_1",
                "kind": "primitive",
                "primitive_type": "box",
                "params": {
                    "size_x_m": 0.02,
                    "size_y_m": 0.01,
                    "size_z_m": 0.002,
                },
            },
            {
                "id": bool_id,
                "name": "bool_1",
                "kind": "boolean",
                "operation": "union",
                "target_id": box_id,
                "tool_ids": [str(uuid7(10)), str(uuid7(11))],
            },
            {
                "id": vox_id,
                "name": "phantom_1",
                "kind": "voxel_phantom",
                "format": "nifti",
                "file_rel_path": "01_Geometry/phantom.nii.gz",
                "voxel_pitch_m": [0.001, 0.001, 0.001],
                "tissue_material_map": {
                    "1": str(uuid7(20)),
                    "2": str(uuid7(21)),
                },
            },
        ],
    }


def test_error_code_enum_contract() -> None:
    assert {m.name: m.value for m in ErrorCode} == EXPECTED_ERROR_CODES
    assert len(ErrorCode) == 16
    assert len(ErrorCode.__members__) == 16
    assert set(int(m) for m in ErrorCode) == set(range(-32016, -32000))


@pytest.mark.parametrize("code", list(ErrorCode))
def test_diagnostic_round_trip_all_codes(code: ErrorCode) -> None:
    diag = Diagnostic(
        code=code,
        severity="error",
        file_rel_path="01_Geometry/geometry.json",
        json_pointer="/nodes/0/params/size_x_m",
        node_id=str(uuid7(1)),
        message="Invalid parameter value",
        quick_fix=QuickFix(id="fix-param", title="Reset to default"),
    )
    dumped = diag.model_dump(mode="json")
    assert dumped["code"] == int(code)
    assert type(dumped["code"]) is int

    raw_json = json.dumps(dumped)
    parsed = json.loads(raw_json)
    restored = Diagnostic.model_validate(parsed)
    assert restored == diag
    assert restored.code is code

    restored_from_json = Diagnostic.model_validate_json(raw_json)
    assert restored_from_json == diag


def test_diagnostic_defaults_and_field_order() -> None:
    assert list(Diagnostic.model_fields) == [
        "code",
        "severity",
        "file_rel_path",
        "json_pointer",
        "node_id",
        "message",
        "quick_fix",
    ]
    minimal = Diagnostic.model_validate(
        {
            "code": -32001,
            "severity": "warning",
            "file_rel_path": "01_Geometry/parameters.json",
            "json_pointer": "",
            "message": "Check parameter",
        }
    )
    assert minimal.code is ErrorCode.SCHEMA_INVALID
    assert minimal.node_id is None
    assert minimal.quick_fix is None


def test_diagnostic_rejects_invalid_inputs() -> None:
    base = {
        "code": -32001,
        "severity": "info",
        "file_rel_path": "01_Geometry/geometry.json",
        "json_pointer": "/nodes/0",
        "message": "ok",
    }

    # Extra unknown field
    with pytest.raises(ValidationError):
        Diagnostic.model_validate({**base, "extra_field": 1})

    # Invalid severity
    with pytest.raises(ValidationError):
        Diagnostic.model_validate({**base, "severity": "fatal"})

    # Invalid error codes in Python and JSON validation
    for bad_code in (-32000, -32017, 0, True, False, "SCHEMA_INVALID", "-32001", -32001.0):
        with pytest.raises(ValidationError):
            Diagnostic.model_validate({**base, "code": bad_code})
        with pytest.raises(ValidationError):
            Diagnostic.model_validate_json(json.dumps({**base, "code": bad_code}))

    # Invalid ProjectRelPath values rejected by models.ProjectRelPath
    for bad_path in (
        "",
        "/abs/geometry.json",
        "../outside.json",
        "01_Geometry/../secret.json",
        "C:/repo/geometry.json",
        "01_Geometry\\geometry.json",
        "~/geometry.json",
        "01_Geometry//geometry.json",
        "./geometry.json",
        "01_Geometry/bad\x00.json",
    ):
        with pytest.raises(ValidationError):
            Diagnostic.model_validate({**base, "file_rel_path": bad_path})

    # Invalid RFC 6901 pointers
    for bad_pointer in ("nodes/0", "/a~2b", "/a~", "/~~0", "/a~0~"):
        with pytest.raises(ValidationError):
            Diagnostic.model_validate({**base, "json_pointer": bad_pointer})

    # Valid tricky RFC 6901 pointers
    for good_pointer in ("", "/", "/~0~1", "/~01"):
        diag = Diagnostic.model_validate({**base, "json_pointer": good_pointer})
        assert diag.json_pointer == good_pointer

    # QuickFix validation
    with pytest.raises(ValidationError):
        Diagnostic.model_validate(
            {**base, "quick_fix": {"id": "f1", "title": "Fix", "extra": 1}}
        )
    with pytest.raises(ValidationError):
        Diagnostic.model_validate({**base, "quick_fix": {"id": "f1"}})


def test_pointer_mapping_without_data() -> None:
    assert loc_to_json_pointer(()) == ""
    assert loc_to_json_pointer(("nodes", 0, "params")) == "/nodes/0/params"
    assert escape_json_pointer_token("a/b") == "a~1b"
    assert escape_json_pointer_token("m~n") == "m~0n"
    assert escape_json_pointer_token("~/") == "~0~1"
    assert escape_json_pointer_token("~1") == "~01"
    assert loc_to_json_pointer(("a/b",)) == "/a~1b"
    assert loc_to_json_pointer(("m~n",)) == "/m~0n"
    assert loc_to_json_pointer(("~/",)) == "/~0~1"
    assert loc_to_json_pointer(("~1",)) == "/~01"
    assert loc_to_json_pointer(("",)) == "/"
    assert loc_to_json_pointer((0,)) == "/0"
    assert loc_to_json_pointer((12,)) == "/12"


def test_pointer_mapping_with_data_rules() -> None:
    # Discriminated union tag skipped
    dag_data = {"nodes": [{"kind": "primitive", "params": {"x": 1}}]}
    assert loc_to_json_pointer(("nodes", 0, "primitive", "params", "x"), dag_data) == "/nodes/0/params/x"

    # Trailing plain-union member label and dict '[key]' skipped
    union_data = {"params": {"x": [1, 2]}}
    assert loc_to_json_pointer(("params", "x", "float"), union_data) == "/params/x"
    assert loc_to_json_pointer(("params", "x", "[key]"), union_data) == "/params/x"

    # Missing key kept only with final_is_key=True
    missing_data = {"a": {}}
    assert loc_to_json_pointer(("a", "missing_field"), missing_data, final_is_key=True) == "/a/missing_field"
    assert loc_to_json_pointer(("a", "missing_field"), missing_data, final_is_key=False) == "/a"

    # Dict legitimately having a key equal to a would-be tag resolves through the key
    legit_tag_key = {"mode": "a", "a": {"x": 1}}
    assert loc_to_json_pointer(("a", "x"), legit_tag_key) == "/a/x"

    # Backtracking: key exists at current level as a scalar, but remaining path requires skipping it
    backtrack_data = {"boolean": "scalar", "tool_ids": ["u1", "u2"]}
    assert loc_to_json_pointer(("boolean", "tool_ids", 1), backtrack_data) == "/tool_ids/1"

    # Int segment into a dict with decimal-string keys
    int_map_data = {"m": {"5": 1}}
    assert loc_to_json_pointer(("m", 5), int_map_data) == "/m/5"

    # Unresolvable loc falls back to plain mapping
    assert loc_to_json_pointer(("b", 0), {"a": 1}) == "/b/0"

    # Keys needing escaping inside data
    escaped_data = {"a/b": {"c~d": [10, 20]}}
    assert loc_to_json_pointer(("a/b", "c~d", 1), escaped_data) == "/a~1b/c~0d/1"

    # str is not treated as a sequence; bool is not an int index
    assert loc_to_json_pointer(("s", 0), {"s": "hello"}) == "/s/0"
    assert loc_to_json_pointer(("s", "str"), {"s": "hello"}) == "/s"
    assert loc_to_json_pointer((True,), ["x", "y"]) == "/True"


def test_real_geometry_dag_validation_errors() -> None:
    rel_path = "01_Geometry/geometry.json"
    base = _sample_geometry_dag_dict()
    GeometryDAG.model_validate(base)

    # 1. Nested list item inside discriminated union (boolean tool_ids[1])
    bad_tool = copy.deepcopy(base)
    bad_tool["nodes"][1]["tool_ids"][1] = "not-a-uuid"
    with pytest.raises(ValidationError) as exc_info:
        GeometryDAG.model_validate(bad_tool)
    errs = exc_info.value.errors(include_url=False)
    assert len(errs) == 1
    assert errs[0]["loc"] == ("nodes", 1, "boolean", "tool_ids", 1)
    diags = diagnostics_from_validation_error(exc_info.value, rel_path, bad_tool)
    assert len(diags) == 1
    assert diags[0].json_pointer == "/nodes/1/tool_ids/1"
    assert diags[0].code is ErrorCode.SCHEMA_INVALID
    assert diags[0].severity == "error"
    assert diags[0].file_rel_path == rel_path
    assert diags[0].message == errs[0]["msg"]
    assert _resolve_rfc6901(bad_tool, diags[0].json_pointer) == "not-a-uuid"
    assert not any(tok in GEOMETRY_TAGS for tok in diags[0].json_pointer.split("/")[1:])

    # 2. Missing required field (delete nodes[1].operation)
    missing_op = copy.deepcopy(base)
    del missing_op["nodes"][1]["operation"]
    with pytest.raises(ValidationError) as exc_info:
        GeometryDAG.model_validate(missing_op)
    errs = exc_info.value.errors(include_url=False)
    assert len(errs) == 1
    assert errs[0]["type"] == "missing"
    diags = diagnostics_from_validation_error(exc_info.value, rel_path, missing_op)
    assert len(diags) == 1
    assert diags[0].json_pointer == "/nodes/1/operation"
    assert diags[0].code is ErrorCode.SCHEMA_INVALID
    assert diags[0].severity == "error"
    assert diags[0].file_rel_path == rel_path
    assert diags[0].message == errs[0]["msg"]
    parent = _resolve_rfc6901(missing_op, "/nodes/1")
    assert "operation" not in parent
    assert not any(tok in GEOMETRY_TAGS for tok in diags[0].json_pointer.split("/")[1:])

    # 3. Unknown extra field requiring RFC 6901 escaping on nodes[0]
    extra_key = copy.deepcopy(base)
    extra_key["nodes"][0]["bogus/key~x"] = 123
    with pytest.raises(ValidationError) as exc_info:
        GeometryDAG.model_validate(extra_key)
    errs = exc_info.value.errors(include_url=False)
    assert len(errs) == 1
    diags = diagnostics_from_validation_error(exc_info.value, rel_path, extra_key)
    assert len(diags) == 1
    assert diags[0].json_pointer == "/nodes/0/bogus~1key~0x"
    assert diags[0].code is ErrorCode.SCHEMA_INVALID
    assert diags[0].severity == "error"
    assert diags[0].file_rel_path == rel_path
    assert diags[0].message == errs[0]["msg"]
    assert _resolve_rfc6901(extra_key, diags[0].json_pointer) == 123
    assert not any(tok in GEOMETRY_TAGS for tok in diags[0].json_pointer.split("/")[1:])

    # 4. VoxelPhantomNode IntKeyMap value error
    bad_vox = copy.deepcopy(base)
    bad_vox["nodes"][2]["tissue_material_map"]["2"] = "bad-uuid"
    with pytest.raises(ValidationError) as exc_info:
        GeometryDAG.model_validate(bad_vox)
    errs = exc_info.value.errors(include_url=False)
    assert len(errs) == 1
    diags = diagnostics_from_validation_error(exc_info.value, rel_path, bad_vox)
    assert len(diags) == 1
    assert diags[0].json_pointer == "/nodes/2/tissue_material_map/2"
    assert diags[0].code is ErrorCode.SCHEMA_INVALID
    assert diags[0].severity == "error"
    assert diags[0].file_rel_path == rel_path
    assert diags[0].message == errs[0]["msg"]
    assert _resolve_rfc6901(bad_vox, diags[0].json_pointer) == "bad-uuid"
    assert not any(tok in GEOMETRY_TAGS for tok in diags[0].json_pointer.split("/")[1:])

    # 5. PrimitiveNode params value as list -> plain union float|str emits 2 errors
    bad_param = copy.deepcopy(base)
    bad_param["nodes"][0]["params"]["size_x_m"] = [1, 2]
    with pytest.raises(ValidationError) as exc_info:
        GeometryDAG.model_validate(bad_param)
    errs = exc_info.value.errors(include_url=False)
    assert len(errs) == 2
    diags = diagnostics_from_validation_error(
        exc_info.value,
        rel_path,
        bad_param,
        node_id=bad_param["nodes"][0]["id"],
    )
    assert len(diags) == 2
    for err, diag in zip(errs, diags):
        assert diag.json_pointer == "/nodes/0/params/size_x_m"
        assert diag.code is ErrorCode.SCHEMA_INVALID
        assert diag.severity == "error"
        assert diag.file_rel_path == rel_path
        assert diag.node_id == bad_param["nodes"][0]["id"]
        assert diag.message == err["msg"]
        assert _resolve_rfc6901(bad_param, diag.json_pointer) == [1, 2]
        assert not any(tok in GEOMETRY_TAGS for tok in diag.json_pointer.split("/")[1:])


def _real_pointers(data: dict[str, Any]) -> list[tuple[tuple[int | str, ...], str]]:
    with pytest.raises(ValidationError) as exc_info:
        GeometryDAG.model_validate(data)
    errs = exc_info.value.errors(include_url=False)
    diags = diagnostics_from_validation_error(
        exc_info.value, "01_Geometry/geometry.json", data
    )
    return [(err["loc"], diag.json_pointer) for err, diag in zip(errs, diags)]


def test_real_validation_error_edge_locs() -> None:
    base = _sample_geometry_dag_dict()

    # An extra field named exactly like the union tag: the tag is dropped, the key kept.
    tag_named_extra = copy.deepcopy(base)
    tag_named_extra["nodes"][0]["primitive"] = 1
    assert _real_pointers(tag_named_extra) == [
        (("nodes", 0, "primitive", "primitive"), "/nodes/0/primitive")
    ]

    # Missing discriminator: the error addresses the node object itself.
    no_kind = copy.deepcopy(base)
    del no_kind["nodes"][0]["kind"]
    assert _real_pointers(no_kind) == [(("nodes", 0), "/nodes/0")]

    # Model-level validator error (missing required primitive param): loc ends in the tag.
    no_param = copy.deepcopy(base)
    del no_param["nodes"][0]["params"]["size_x_m"]
    assert _real_pointers(no_param) == [(("nodes", 0, "primitive"), "/nodes/0")]

    # Missing fixed-length tuple item: the absent array index is kept.
    short_tuple = copy.deepcopy(base)
    short_tuple["nodes"][2]["voxel_pitch_m"].pop()
    assert _real_pointers(short_tuple) == [
        (("nodes", 2, "voxel_phantom", "voxel_pitch_m", 2), "/nodes/2/voxel_pitch_m/2")
    ]

    # Wrong container type at the root field.
    not_a_list = copy.deepcopy(base)
    not_a_list["nodes"] = 5
    assert _real_pointers(not_a_list) == [(("nodes",), "/nodes")]


def test_exceptions() -> None:
    err = EMEngineError(-32002, "bad expression", [])
    assert isinstance(err, Exception)
    assert err.code is ErrorCode.PARAM_SYNTAX
    assert err.message == "bad expression"
    assert err.diagnostics == ()
    assert str(err) == "bad expression"
    assert err.args == ("bad expression",)

    with pytest.raises(ValueError):
        EMEngineError(-32099, "unknown")
    with pytest.raises(ValueError):
        EMEngineError(True, "bool")  # type: ignore[arg-type]

    bad_tool = _sample_geometry_dag_dict()
    bad_tool["nodes"][1]["tool_ids"][1] = "not-a-uuid"
    with pytest.raises(ValidationError) as exc_info:
        GeometryDAG.model_validate(bad_tool)

    schema_err = SchemaInvalidError.from_validation_error(
        exc_info.value,
        "01_Geometry/geometry.json",
        bad_tool,
        node_id=bad_tool["nodes"][1]["id"],
    )
    expected_diags = diagnostics_from_validation_error(
        exc_info.value,
        "01_Geometry/geometry.json",
        bad_tool,
        node_id=bad_tool["nodes"][1]["id"],
    )
    assert schema_err.code is ErrorCode.SCHEMA_INVALID
    assert list(schema_err.diagnostics) == expected_diags
    assert isinstance(schema_err.diagnostics, tuple)
    assert "01_Geometry/geometry.json" in str(schema_err)

    with pytest.raises(EMEngineError) as caught:
        raise schema_err
    assert caught.value is schema_err


def test_errors_module_import_hygiene() -> None:
    errors_path = Path(errors_mod.__file__)
    source = errors_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(errors_path))

    forbidden = {
        "emerge",
        "gmsh",
        "openems",
        "nec2c",
        "palace",
        "CSXCAD",
        "ctypes",
        "importlib",
    }
    imported_roots: set[str] = set()
    imported_modules: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.add(alias.name)
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            if node.module is not None:
                imported_modules.add(node.module)
                imported_roots.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                assert node.func.id not in {"eval", "exec"}
            elif isinstance(node.func, ast.Attribute):
                assert node.func.attr not in {"eval", "exec"}

    assert imported_roots.isdisjoint(forbidden)
    for mod in imported_modules:
        root = mod.split(".")[0]
        assert (
            root in sys.stdlib_module_names
            or root == "pydantic"
            or mod == "emengine.schema.models"
        )


# --- 1R interim review (2026-12-14): master plan 6.2 Diagnostic pins ---------


def test_diagnostic_fields_and_severity_set_match_section_6_2() -> None:
    from typing import get_args

    assert list(Diagnostic.model_fields) == [
        "code",
        "severity",
        "file_rel_path",
        "json_pointer",
        "node_id",
        "message",
        "quick_fix",
    ]
    assert {n for n, f in Diagnostic.model_fields.items() if f.is_required()} == {
        "code",
        "severity",
        "file_rel_path",
        "json_pointer",
        "message",
    }
    assert get_args(Diagnostic.model_fields["severity"].annotation) == (
        "error",
        "warning",
        "info",
    )
    assert list(QuickFix.model_fields) == ["id", "title"]
    assert all(field.is_required() for field in QuickFix.model_fields.values())


@pytest.mark.parametrize("severity", ["hint", "fatal", "ERROR", "", None, 1])
def test_diagnostic_rejects_severity_outside_the_frozen_set(severity: Any) -> None:
    payload = {
        "code": -32001,
        "severity": severity,
        "file_rel_path": "01_Geometry/geometry.json",
        "json_pointer": "/nodes/0",
        "message": "m",
    }
    with pytest.raises(ValidationError):
        Diagnostic.model_validate(payload)
    schema = Diagnostic.model_json_schema(mode="validation")
    assert schema["properties"]["severity"]["enum"] == ["error", "warning", "info"]
