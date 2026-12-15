"""Tests for deterministic canonical JSON serialization (emengine.schema.serialize)."""

from __future__ import annotations

import copy
import math
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from uuid import UUID

import pytest
from pydantic import BaseModel, TypeAdapter

from emengine.schema import serialize
from emengine.schema.models import (
    FaceMap,
    GeometryDAG,
    MaterialLibrary,
    MaterialSpec,
    PoleSpec,
    PrimitiveNode,
    ProjectManifest,
    RunMetadata,
    SolverConfig,
    TopologicalRef,
)
from emengine.schema.serialize import (
    ENCODING,
    FLOAT_DECIMALS,
    INDENT,
    SerializationError,
    canonical_bytes,
    dumps,
    loads,
    to_canonical_data,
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


def test_constants_and_exports() -> None:
    assert FLOAT_DECIMALS == 12
    assert INDENT == 2
    assert ENCODING == "utf-8"
    assert issubclass(SerializationError, ValueError)


def test_byte_stable_across_repeated_calls() -> None:
    payload = {
        "z": [1, 2.5, {"inner": True, "none": None}],
        "a": ("x", 0.1 + 0.2),
    }
    first = canonical_bytes(payload)
    second = canonical_bytes(payload)
    third = canonical_bytes(payload)
    assert first == second == third
    assert first == dumps(payload).encode("utf-8")
    assert not first.startswith(b"\xef\xbb\xbf")


def test_byte_stable_across_key_insertion_orders() -> None:
    forward = {
        "zebra": 1,
        "alpha": {
            "second": [1, 2, 3],
            "first": {"d": 4, "c": 3, "b": 2, "a": 1},
        },
        "middle": "text",
    }
    reversed_order = {
        "middle": "text",
        "alpha": {
            "first": {"a": 1, "b": 2, "c": 3, "d": 4},
            "second": [1, 2, 3],
        },
        "zebra": 1,
    }
    assert dumps(forward) == dumps(reversed_order)
    assert canonical_bytes(forward) == canonical_bytes(reversed_order)


def test_exact_golden_text() -> None:
    sample = {
        "b": 2,
        "a": {
            "y": [1, True, None],
            "x": "hi",
        },
        "empty_dict": {},
        "empty_list": [],
    }
    expected = (
        "{\n"
        '  "a": {\n'
        '    "x": "hi",\n'
        '    "y": [\n'
        "      1,\n"
        "      true,\n"
        "      null\n"
        "    ]\n"
        "  },\n"
        '  "b": 2,\n'
        '  "empty_dict": {},\n'
        '  "empty_list": []\n'
        "}\n"
    )
    rendered = dumps(sample)
    assert rendered == expected
    assert "\r" not in rendered
    assert rendered.endswith("\n")
    assert not rendered.endswith("\n\n")


def test_nested_tuples_lists_dicts_and_empty_containers() -> None:
    as_tuple = {
        "coords": (0.1 + 0.2, (1.0000000000006, -1e-13)),
        "empty_l": (),
        "empty_d": MappingProxyType({}),
    }
    as_list = {
        "coords": [0.1 + 0.2, [1.0000000000006, -1e-13]],
        "empty_l": [],
        "empty_d": {},
    }
    assert canonical_bytes(as_tuple) == canonical_bytes(as_list)
    rendered = dumps(as_tuple)
    assert '"empty_d": {}' in rendered
    assert '"empty_l": []' in rendered
    parsed = loads(rendered)
    assert parsed == {
        "coords": [0.3, [1.000000000001, 0.0]],
        "empty_l": [],
        "empty_d": {},
    }


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (1e-13, 0.0),
        (-1e-13, 0.0),
        (-0.0, 0.0),
        (0.1 + 0.2, 0.3),
        (1.0000000000004, 1.0),
        (1.0000000000006, 1.000000000001),
        (0.123456789012345, 0.123456789012),
        (299792458.0, 299792458.0),
        (1e-12, 1e-12),
        (2.5e9, 2.5e9),
        (100.12345678901235, 100.123456789012),
        (123456.123456789012345, round(123456.123456789012345, 12)),
    ],
)
def test_rounding_edge_cases(raw: float, expected: float) -> None:
    text = dumps(raw)
    assert "-0.0" not in text
    loaded = loads(text)
    assert type(loaded) is float
    assert loaded == expected
    if expected == 0.0:
        assert math.copysign(1.0, loaded) == 1.0
    if raw == 0.1 + 0.2:
        assert text == "0.3\n"


def test_integers_floats_booleans_and_none_preserve_types() -> None:
    assert dumps(5) == "5\n"
    assert type(loads(dumps(5))) is int

    assert dumps(5.0) == "5.0\n"
    assert type(loads(dumps(5.0))) is float

    # CD-058: the largest integer every reader (JavaScript included) reads exactly.
    big = 2**53 - 1
    assert big == serialize.MAX_SAFE_INTEGER == 9007199254740991
    for value in (big, -big):
        assert dumps(value) == f"{value}\n"
        loaded_big = loads(dumps(value))
        assert type(loaded_big) is int
        assert loaded_big == value

    assert dumps(True) == "true\n"
    assert type(loads(dumps(True))) is bool
    assert dumps(False) == "false\n"
    assert type(loads(dumps(False))) is bool
    assert dumps(None) == "null\n"
    assert loads(dumps(None)) is None


@pytest.mark.parametrize("bad_float", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_floats_rejected_with_path(bad_float: float) -> None:
    with pytest.raises(SerializationError) as exc_top:
        dumps(bad_float)
    assert "$" in str(exc_top.value)

    nested = {"a": [0, 1, {"b": bad_float}]}
    with pytest.raises(SerializationError) as exc_dumps:
        dumps(nested)
    assert "$.a[2].b" in str(exc_dumps.value)

    with pytest.raises(SerializationError) as exc_bytes:
        canonical_bytes(nested)
    assert "$.a[2].b" in str(exc_bytes.value)


@pytest.mark.parametrize(
    "bad_json",
    [
        "NaN",
        "Infinity",
        "-Infinity",
        '{"x": NaN}',
        '{"x": 1e999}',
        '{"x": -1e999}',
        '{"dup": 1, "dup": 2}',
        '{"outer": {"k": 1, "k": 2}}',
        "{not valid json",
        "",
        "\ufeff{}",
    ],
)
def test_loads_rejects_invalid_or_non_conforming_json(bad_json: str) -> None:
    with pytest.raises(SerializationError):
        loads(bad_json)


def test_loads_rejects_bom_and_invalid_utf8_bytes() -> None:
    with pytest.raises(SerializationError):
        loads(b"\xef\xbb\xbf{}")
    with pytest.raises(SerializationError):
        loads(bytearray(b"\xef\xbb\xbf{}"))
    with pytest.raises(SerializationError):
        loads(b"\xff\xfe\x00")
    with pytest.raises(SerializationError):
        loads(b'{"a": "\x80"}')


def test_canonical_bytes_rejects_unpaired_surrogate() -> None:
    with pytest.raises(SerializationError):
        canonical_bytes({"bad": "\ud800"})


@pytest.mark.parametrize("bad_key", [1, 1.5, True, None, (1, 2)])
def test_non_string_dict_keys_rejected(bad_key: object) -> None:
    with pytest.raises(SerializationError) as exc_info:
        dumps({"outer": {bad_key: "val"}})
    assert "$.outer" in str(exc_info.value)


@pytest.mark.parametrize(
    "unsupported",
    [
        {1, 2, 3},
        b"bytes",
        UTC_NOW,
        uuid7(1),
        Decimal("1.23"),
        Path("foo/bar"),
        object(),
    ],
)
def test_unsupported_types_rejected_with_type_and_path(unsupported: object) -> None:
    payload = {"items": [0, {"bad": unsupported}]}
    with pytest.raises(SerializationError) as exc_info:
        dumps(payload)
    msg = str(exc_info.value)
    assert "$.items[1].bad" in msg
    assert type(unsupported).__name__ in msg


def test_reference_cycles_rejected_and_shared_dag_allowed() -> None:
    cyclic_list: list[object] = []
    cyclic_list.append(cyclic_list)
    with pytest.raises(SerializationError):
        dumps(cyclic_list)

    cyclic_dict: dict[str, object] = {}
    cyclic_dict["self"] = cyclic_dict
    with pytest.raises(SerializationError) as exc_info:
        dumps({"root": cyclic_dict})
    assert "$.root.self" in str(exc_info.value)

    shared = [1, 2]
    dag = {"left": shared, "right": shared}
    assert loads(dumps(dag)) == {"left": [1, 2], "right": [1, 2]}


def test_utf8_literal_emission_and_round_trip() -> None:
    text_val = "Ωμ – 天線"
    payload = {"label": text_val}
    rendered = dumps(payload)
    assert text_val in rendered
    assert "\\u" not in rendered
    raw_bytes = canonical_bytes(payload)
    assert raw_bytes == rendered.encode("utf-8")
    assert loads(raw_bytes) == payload
    assert loads(bytearray(raw_bytes)) == payload


def test_input_not_mutated_and_returns_new_structure() -> None:
    original = {
        "b": (1, 0.1 + 0.2, {"nested": -0.0}),
        "a": [1.0000000000006, -1e-13],
    }
    snapshot = copy.deepcopy(original)
    canonical = to_canonical_data(original)
    _ = dumps(original)
    _ = canonical_bytes(original)
    assert original == snapshot
    assert canonical is not original
    assert isinstance(canonical, dict)
    assert type(canonical["b"]) is list


def test_idempotence_with_awkward_floats() -> None:
    awkward = {
        "a": 0.1 + 0.2,
        "b": -1e-13,
        "c": -0.0,
        "d": 1.0000000000004,
        "e": 1.0000000000006,
        "f": 0.123456789012345,
        "g": 1e-12,
        "h": 299792458.0,
        "nested": [100.12345678901235, 123456.123456789012345, {"z": 2.5e9}],
    }
    once = dumps(awkward)
    twice = dumps(loads(once))
    assert twice == once


def test_str_enum_mixin_serializes_as_its_value() -> None:
    import enum

    class Kind(str, enum.Enum):
        BOX = "box"

    class Level(enum.IntEnum):
        HIGH = 3

    assert dumps({"k": Kind.BOX, "n": Level.HIGH}) == '{\n  "k": "box",\n  "n": 3\n}\n'
    canonical = to_canonical_data([Kind.BOX, Level.HIGH])
    assert isinstance(canonical, list)
    assert [type(item) for item in canonical] == [str, int]


def test_excessive_nesting_and_oversized_int_raise_serialization_error() -> None:
    deep: list[object] = []
    for _ in range(100_000):
        deep = [deep]
    with pytest.raises(SerializationError):
        dumps(deep)
    with pytest.raises(SerializationError):
        loads("[" * 100_000 + "]" * 100_000)
    with pytest.raises(SerializationError):
        loads("9" * 5000)


def test_model_nested_in_plain_data_matches_json_mode_dump() -> None:
    manifest = _sample_models()[0]
    wrapped = {"etag_subject": [manifest], "count": 1}
    plain = {"etag_subject": [manifest.model_dump(mode="json")], "count": 1}
    assert canonical_bytes(wrapped) == canonical_bytes(plain)
    assert str(uuid7(1)) in dumps(wrapped)
    assert "2026-12-13T12:00:00Z" in dumps(wrapped)


def _sample_models() -> list[BaseModel]:
    manifest = ProjectManifest(
        project_id=uuid7(1),
        name="patch_antenna",
        domain_profile="rf_3d",
        active_solver="emerge",
        created_at=UTC_NOW,
    )
    material_lib = MaterialLibrary(
        materials=[
            MaterialSpec(
                id=uuid7(2),
                name="FR4",
                kind="isotropic",
                eps_r=4.4,
                tan_d=0.02,
                dispersive_poles=[PoleSpec(delta_eps=12.0, tau_s=1e-11, alpha=0.05)],
            )
        ]
    )
    geometry_dag = GeometryDAG(
        nodes=[
            PrimitiveNode(
                id=uuid7(3),
                name="substrate",
                material_id=uuid7(2),
                primitive_type="box",
                params={
                    "size_x_m": 0.05,
                    "size_y_m": 0.04,
                    "size_z_m": 0.0016,
                },
            )
        ]
    )
    solver = SolverConfig(
        engine="emerge",
        analysis_type="driven_frequency",
        f_start_hz=1e9,
        f_stop_hz=5e9,
        f_points=201,
        mesh_settings={"max_element_size_m": 0.005, "element_order": 2},
    )
    run_meta = RunMetadata(
        run_id="run_001",
        timestamp=UTC_NOW,
        solver_engine="emerge",
        solver_version="2.1.0",
        platform="win32-x86_64",
        mesh_settings_hash="deadbeef",
        status="completed",
        wall_time_s=12.5,
        peak_rss_mb=256.0,
        exit_code=0,
    )
    return [manifest, material_lib, geometry_dag, solver, run_meta]


@pytest.mark.parametrize(
    "model",
    _sample_models(),
    ids=lambda m: type(m).__name__,
)
def test_models_round_trip_and_match_model_dump_json_mode(model: BaseModel) -> None:
    text = serialize.dumps(model)
    revalidated = type(model).model_validate(serialize.loads(text))
    assert revalidated == model
    assert serialize.canonical_bytes(model) == serialize.canonical_bytes(
        model.model_dump(mode="json")
    )
    assert serialize.canonical_bytes(revalidated) == serialize.canonical_bytes(model)


def test_model_float_rounding_and_revalidation() -> None:
    raw_box = PrimitiveNode(
        id=uuid7(10),
        name="rounded_box",
        primitive_type="box",
        params={
            "size_x_m": 0.1 + 0.2,
            "size_y_m": 1.0000000000006,
            "size_z_m": 0.0016,
            "center_x_m": -1e-13,
        },
    )
    expected_box = PrimitiveNode(
        id=uuid7(10),
        name="rounded_box",
        primitive_type="box",
        params={
            "size_x_m": 0.3,
            "size_y_m": 1.000000000001,
            "size_z_m": 0.0016,
            "center_x_m": 0.0,
        },
    )
    text = serialize.dumps(raw_box)
    assert '"size_x_m": 0.3' in text
    assert '"size_y_m": 1.000000000001' in text
    assert '"center_x_m": 0.0' in text
    assert "-0.0" not in text
    revalidated = PrimitiveNode.model_validate(serialize.loads(text))
    assert revalidated == expected_box


def test_face_map_int_keys_sorted_lexicographically_as_strings() -> None:
    adapter = TypeAdapter(FaceMap)
    face_map = adapter.validate_python(
        {
            2: _sample_topo_ref(2).model_dump(),
            10: _sample_topo_ref(10).model_dump(),
            1: _sample_topo_ref(1).model_dump(),
        }
    )
    dumped = adapter.dump_python(face_map, mode="json")
    text = serialize.dumps(dumped)
    pos_1 = text.index('"1":')
    pos_10 = text.index('"10":')
    pos_2 = text.index('"2":')
    assert pos_1 < pos_10 < pos_2

    revalidated = adapter.validate_python(serialize.loads(text))
    assert revalidated == face_map


def test_serialize_source_has_no_forbidden_imports_or_calls() -> None:
    source = Path(serialize.__file__).read_text(encoding="utf-8")
    forbidden = (
        "emerge",
        "gmsh",
        "openems",
        "nec2c",
        "palace",
        "CSXCAD",
        "eval(",
        "exec(",
    )
    for word in forbidden:
        assert word not in source


# --- 1R interim review (2026-12-14) regression tests ------------------------


def test_oversized_integer_raises_serialization_error_not_value_error() -> None:
    # CD-058 (1R-13): every integer outside +/-(2**53 - 1) is refused with the member
    # path, whatever its size, so 10**5000 never reaches the interpreter's digit limit.
    for huge in (10**5000, 10**100, 2**63, 2**53, -(2**53)):
        for func in (dumps, canonical_bytes, serialize.dumps_line):
            with pytest.raises(SerializationError) as exc_info:
                func({"n": huge})
            assert "outside the safe range" in str(exc_info.value) and "$.n" in str(exc_info.value)


def test_str_subclass_and_enum_keys_use_the_same_text_as_values() -> None:
    import enum

    class Color(str, enum.Enum):
        RED = "red"

    class Loud(str):
        def __str__(self) -> str:
            return "evil"

    assert dumps({Color.RED: Color.RED}) == '{\n  "red": "red"\n}\n'
    assert to_canonical_data({Color.RED: 1, "Color.RED": 2}) == {"red": 1, "Color.RED": 2}
    assert to_canonical_data({Loud("k"): Loud("v")}) == {"k": "v"}
    assert all(type(key) is str for key in to_canonical_data({Color.RED: 1, Loud("k"): 2}))


def test_keys_that_collide_after_normalization_are_rejected() -> None:
    class Identity(str):
        """A str subclass whose instances are distinct dict keys with equal text."""

        __hash__ = object.__hash__

        def __eq__(self, other: object) -> bool:
            return self is other

    first, second = Identity("k"), Identity("k")
    mapping = {first: 1, second: 2}
    assert len(mapping) == 2
    with pytest.raises(SerializationError) as exc_info:
        dumps(mapping)
    assert "Duplicate mapping key 'k'" in str(exc_info.value)


# --- CD-058 (1R-13 reopen review): safe integers, surrogates, one-line form ---


def test_cd058_loads_rejects_what_canonical_bytes_cannot_write() -> None:
    assert loads('{"a": 9007199254740991}') == {"a": 2**53 - 1}
    for text in ('{"a": 9007199254740992}', '{"a": [1, {"b": -9007199254740992}]}', "18446744073709551616"):
        with pytest.raises(SerializationError) as exc_info:
            loads(text)
        assert "outside the safe range" in str(exc_info.value)
    # A float of the same size is a float and stays legal.
    assert loads('{"a": 9007199254740992.0}') == {"a": 9007199254740992.0}
    for text, where in (('{"a": "\\ud800"}', "$.a"), ('{"a": ["x", "\\udfff tail"]}', "$.a[1]"),
                        ('{"\\ud800": 1}', "$")):
        with pytest.raises(SerializationError) as exc_info:
            loads(text)
        assert "unpaired surrogate" in str(exc_info.value) and where in str(exc_info.value)
    # A correctly paired escape is one character and round-trips.
    assert loads('{"a": "\\ud83d\\ude00"}') == {"a": "\U0001f600"}
    assert loads(canonical_bytes({"a": "\U0001f600"})) == {"a": "\U0001f600"}


def test_cd058_dumps_rejects_unpaired_surrogates_with_the_member_path() -> None:
    for value, where in (({"a": "\ud800"}, "$.a"), ({"a": ["ok", "x\udc00"]}, "$.a[1]"), ({"\ud800": 1}, "$")):
        for func in (dumps, canonical_bytes, serialize.dumps_line, serialize.to_canonical_data):
            with pytest.raises(SerializationError) as exc_info:
                func(value)
            assert "unpaired surrogate" in str(exc_info.value) and where in str(exc_info.value)


def test_cd058_dumps_line_is_compact_canonical_and_one_line_for_every_splitter() -> None:
    value = {"b": [1, 2.5, None, True], "a": {"z": -0.0, "y": 0.1234567890123456}, "text": "é\U0001f600"}
    line = serialize.dumps_line(value)
    assert line == '{"a":{"y":0.123456789012,"z":0.0},"b":[1,2.5,null,true],"text":"é\U0001f600"}'
    assert "\n" not in line and loads(line) == loads(dumps(value))
    separators = "a\u0085b c d"
    escaped = serialize.dumps_line({"m": separators, "k ": 1})
    assert escaped == '{"k\\u2028":1,"m":"a\\u0085b\\u2028c\\u2029d"}'
    assert len(escaped.splitlines()) == 1, "str.splitlines must see one record"
    assert loads(escaped) == {"m": separators, "k ": 1}
    # The pretty form keeps them literal (a file is not split into records).
    assert " " in dumps({"m": separators})
    for bad in (float("nan"), float("inf")):
        with pytest.raises(SerializationError):
            serialize.dumps_line({"x": bad})
