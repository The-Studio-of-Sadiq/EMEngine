"""Tests for the Process 2 -> Process 3 run contract and generated JSON Schemas."""

from __future__ import annotations

import ast
import itertools
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from emengine.schema import errors, models, run_contract
from emengine.schema.errors import ErrorCode
from emengine.schema.models import SCHEMA_VERSION, SolverConfig
from emengine.schema.run_contract import (
    ALLOWED_HARDWARE_KEYS,
    ENGINE_RUNNER,
    EVENT_KINDS,
    GENERATED_JSON_DIR,
    JSON_SCHEMA_DIALECT,
    RUN_CONTRACT_SCHEMA_FILES,
    RUN_CONTRACT_VERSION,
    RUN_EVENT_ADAPTER,
    RUN_REL_PATH_JSON_PATTERN,
    ArtifactEvent,
    CompleteEvent,
    ErrorEvent,
    ExpectedArtifact,
    MetricEvent,
    RunMetadata,
    RunPaths,
    RunSpec,
    StageEvent,
    check_run_contract_schemas,
    dump_event_line,
    generate_run_contract_schemas,
    parse_event_line,
    render_schema_json,
    write_run_contract_schemas,
)

UTC_NOW = datetime(2026, 12, 14, 3, 45, 0, tzinfo=timezone.utc)
UTC_NOW_ISO = "2026-12-14T03:45:00Z"


def _load_disk_schema(filename: str) -> dict[str, Any]:
    return json.loads((GENERATED_JSON_DIR / filename).read_text(encoding="utf-8"))


def _make_solver_config(
    engine: str = "nec2c",
    mesh_settings: dict[str, Any] | None = None,
    hardware: dict[str, Any] | None = None,
) -> SolverConfig:
    kwargs: dict[str, Any] = {
        "engine": engine,
        "analysis_type": "driven_frequency",
        "f_start_hz": 1e8,
        "f_stop_hz": 3e8,
        "f_points": 21,
        "mesh_settings": (
            {"segments_per_wavelength": 20.0}
            if mesh_settings is None
            else mesh_settings
        ),
    }
    if hardware is not None:
        kwargs["hardware"] = hardware
    return SolverConfig(**kwargs)


def _sample_events() -> list[Any]:
    return [
        StageEvent(
            run_id="run_001",
            seq=0,
            timestamp=UTC_NOW,
            stage="meshing",
            status="started",
            message="Starting mesher",
            progress=0.0,
        ),
        MetricEvent(
            run_id="run_001",
            seq=1,
            timestamp=UTC_NOW,
            name="max_delta_s",
            value=0.0085,
            unit="1",
            step=2,
        ),
        ArtifactEvent(
            run_id="run_001",
            seq=2,
            timestamp=UTC_NOW,
            artifact_kind="touchstone",
            rel_path="outputs/sparams.s2p",
            sha256="a" * 64,
            size_bytes=4096,
        ),
        CompleteEvent(
            run_id="run_001",
            seq=3,
            timestamp=UTC_NOW,
            status="completed",
            exit_code=0,
            wall_time_s=12.34,
            peak_rss_mb=256.5,
        ),
        ErrorEvent(
            run_id="run_001",
            seq=4,
            timestamp=UTC_NOW,
            code=-32010,
            message="Solver exited with non-zero code",
            fatal=True,
            entity_ids=["node-1"],
            details={"exit_code": 139, "retryable": False, "note": None},
        ),
    ]


def test_run_spec_stub_validates_and_round_trips() -> None:
    spec = RunSpec(
        run_id="run_nec2c_001",
        runner="nec2c",
        engine="nec2c",
        solver=_make_solver_config(
            engine="nec2c",
            mesh_settings={"segments_per_wavelength": 20.0},
        ),
        expected_artifacts=[
            ExpectedArtifact(kind="touchstone", rel_path="outputs/sparams.s1p"),
            ExpectedArtifact(kind="log", rel_path="solver_raw.log", required=False),
        ],
    )
    dumped = spec.model_dump(mode="json")

    gen_schema = generate_run_contract_schemas()["runspec.schema.json"]
    disk_schema = _load_disk_schema("runspec.schema.json")
    Draft202012Validator(gen_schema).validate(dumped)
    Draft202012Validator(disk_schema).validate(dumped)

    assert RunSpec.model_validate(dumped) == spec

    hand_written_stub = {
        "schema_version": "1.0.1",
        "run_id": "0193a8b2-0000-7000-8000-000000000001",
        "runner": "nec2c",
        "engine": "nec2c",
        "solver": {
            "schema_version": "1.0.1",
            "engine": "nec2c",
            "analysis_type": "driven_frequency",
            "f_start_hz": 100000000.0,
            "f_stop_hz": 300000000.0,
            "f_points": 21,
            "adaptive_sweep": True,
            "mesh_settings": {"segments_per_wavelength": 20.0},
            "hardware": {"threads": 0, "gpu_backend": "auto", "ssh_profile_id": None},
        },
        "paths": {
            "input_snapshot_dir": "input_snapshot",
            "events_file": "progress.jsonl",
            "raw_log_file": "solver_raw.log",
            "metadata_file": "metadata.json",
            "output_dir": "outputs",
        },
        "expected_artifacts": [
            {"kind": "radiation", "rel_path": "outputs/pattern.json", "required": True}
        ],
    }
    Draft202012Validator(disk_schema).validate(hand_written_stub)
    assert RunSpec.model_validate(hand_written_stub).engine == "nec2c"


def test_all_five_event_kinds_validate_and_round_trip_single_line() -> None:
    events = _sample_events()
    assert tuple(e.kind for e in events) == EVENT_KINDS

    gen_schema = generate_run_contract_schemas()["event.schema.json"]
    disk_schema = _load_disk_schema("event.schema.json")
    gen_validator = Draft202012Validator(gen_schema)
    disk_validator = Draft202012Validator(disk_schema)

    for event in events:
        dumped_dict = event.model_dump(mode="json")
        gen_validator.validate(dumped_dict)
        disk_validator.validate(dumped_dict)

        validated_adapter = RUN_EVENT_ADAPTER.validate_python(dumped_dict)
        assert type(validated_adapter) is type(event)
        assert validated_adapter == event

        line = dump_event_line(event)
        assert "\n" not in line
        assert "\r" not in line
        assert parse_event_line(line) == event

    for empty_line in ("", "   ", "\n"):
        with pytest.raises(ValueError):
            parse_event_line(empty_line)


def test_unknown_and_missing_event_kind_rejected_in_pydantic_and_jsonschema() -> None:
    disk_validator = Draft202012Validator(_load_disk_schema("event.schema.json"))
    base = {
        "schema_version": SCHEMA_VERSION,
        "run_id": "run_001",
        "seq": 0,
        "timestamp": UTC_NOW_ISO,
        "stage": "solve",
        "status": "started",
    }

    unknown_kind = {**base, "kind": "progress"}
    with pytest.raises(ValidationError):
        RUN_EVENT_ADAPTER.validate_python(unknown_kind)
    with pytest.raises(jsonschema.ValidationError):
        disk_validator.validate(unknown_kind)

    missing_kind = dict(base)
    with pytest.raises(ValidationError):
        RUN_EVENT_ADAPTER.validate_python(missing_kind)
    with pytest.raises(jsonschema.ValidationError):
        disk_validator.validate(missing_kind)


@pytest.mark.parametrize(
    "bad_code", [-32000, -32017, 0, -32601, "-32001", 32001, -32001.5, True]
)
def test_out_of_set_error_codes_rejected_in_both(bad_code: Any) -> None:
    disk_validator = Draft202012Validator(_load_disk_schema("event.schema.json"))
    payload = {
        "schema_version": SCHEMA_VERSION,
        "run_id": "run_001",
        "seq": 0,
        "timestamp": UTC_NOW_ISO,
        "kind": "error",
        "code": bad_code,
        "message": "failure",
    }
    with pytest.raises(ValidationError):
        RUN_EVENT_ADAPTER.validate_python(payload)
    with pytest.raises(jsonschema.ValidationError):
        disk_validator.validate(payload)


@pytest.mark.parametrize("valid_code", list(range(-32016, -32000)))
def test_all_16_frozen_error_codes_accepted_in_both(valid_code: int) -> None:
    disk_validator = Draft202012Validator(_load_disk_schema("event.schema.json"))
    payload = {
        "schema_version": SCHEMA_VERSION,
        "run_id": "run_001",
        "seq": 0,
        "timestamp": UTC_NOW_ISO,
        "kind": "error",
        "code": valid_code,
        "message": f"error {valid_code}",
    }
    parsed = RUN_EVENT_ADAPTER.validate_python(payload)
    assert isinstance(parsed, ErrorEvent)
    assert parsed.code is ErrorCode(valid_code)
    assert run_contract.ErrorCode is errors.ErrorCode
    assert json.loads(dump_event_line(parsed))["code"] == valid_code
    disk_validator.validate(payload)


BAD_PATHS = (
    "/abs/progress.jsonl",
    "C:/runs/x",
    "C:\\runs\\x",
    "../escape",
    "outputs/../../etc",
    "~/x",
    "a\\b",
    "",
    "./x",
)

RUN_PATHS_FIELDS = (
    "input_snapshot_dir",
    "events_file",
    "raw_log_file",
    "metadata_file",
    "output_dir",
)


@pytest.mark.parametrize("field_name", RUN_PATHS_FIELDS)
@pytest.mark.parametrize("bad_path", BAD_PATHS)
def test_run_paths_rejects_unsafe_paths(field_name: str, bad_path: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        RunPaths(**{field_name: bad_path})
    assert exc_info.value.errors()[0]["loc"] == (field_name,)


@pytest.mark.parametrize("bad_path", BAD_PATHS)
def test_expected_artifact_and_artifact_event_reject_unsafe_paths(bad_path: str) -> None:
    with pytest.raises(ValidationError) as exc_exp:
        ExpectedArtifact(kind="mesh", rel_path=bad_path)
    assert exc_exp.value.errors()[0]["loc"] == ("rel_path",)

    with pytest.raises(ValidationError) as exc_evt:
        ArtifactEvent(
            run_id="run_001",
            seq=0,
            timestamp=UTC_NOW,
            artifact_kind="mesh",
            rel_path=bad_path,
        )
    assert exc_evt.value.errors()[0]["loc"] == ("rel_path",)


@pytest.mark.parametrize("bad_path", BAD_PATHS)
def test_generated_schemas_reject_unsafe_paths_without_pydantic(bad_path: str) -> None:
    """A shim validating with JSON Schema alone must reject the same unsafe paths."""
    runspec_validator = Draft202012Validator(_load_disk_schema("runspec.schema.json"))
    event_validator = Draft202012Validator(_load_disk_schema("event.schema.json"))

    spec = RunSpec(
        run_id="run_001",
        runner="nec2c",
        engine="nec2c",
        solver=_make_solver_config("nec2c"),
        expected_artifacts=[ExpectedArtifact(kind="log", rel_path="solver_raw.log")],
    ).model_dump(mode="json")
    runspec_validator.validate(spec)

    for field_name in RUN_PATHS_FIELDS:
        bad_spec = json.loads(json.dumps(spec))
        bad_spec["paths"][field_name] = bad_path
        errors_found = list(runspec_validator.iter_errors(bad_spec))
        assert errors_found, f"{field_name}={bad_path!r} accepted by runspec schema"
        assert list(errors_found[0].absolute_path) == ["paths", field_name]

    bad_spec = json.loads(json.dumps(spec))
    bad_spec["expected_artifacts"][0]["rel_path"] = bad_path
    with pytest.raises(jsonschema.ValidationError):
        runspec_validator.validate(bad_spec)

    artifact_event = ArtifactEvent(
        run_id="run_001",
        seq=0,
        timestamp=UTC_NOW,
        artifact_kind="mesh",
        rel_path="outputs/mesh.msh",
    ).model_dump(mode="json")
    event_validator.validate(artifact_event)
    artifact_event["rel_path"] = bad_path
    with pytest.raises(jsonschema.ValidationError):
        event_validator.validate(artifact_event)


def test_json_schema_path_pattern_agrees_with_pydantic_validator() -> None:
    pattern = re.compile(RUN_REL_PATH_JSON_PATTERN)
    alphabet = ("a", ".", "/", "\\", "~", ":", "C", "\x00")
    checked = 0
    for length in range(0, 6):
        for chars in itertools.product(alphabet, repeat=length):
            candidate = "".join(chars)
            try:
                RunPaths(output_dir=candidate)
                accepted = True
            except ValidationError:
                accepted = False
            assert accepted == (pattern.search(candidate) is not None), repr(candidate)
            checked += 1
    assert checked == sum(len(alphabet) ** n for n in range(0, 6))
    # "a.b/..c/d.." was in this list before CD-042: Windows drops trailing dots,
    # so "d.." names the same file as "d" and is now rejected by both sides.
    for good in ("outputs", "outputs/fields/e_10ghz.bin", "a.b/..c/d..e", "input_snapshot"):
        assert pattern.search(good) is not None
        assert RunPaths(output_dir=good).output_dir == good
    assert pattern.search("a.b/..c/d..") is None
    with pytest.raises(ValidationError):
        RunPaths(output_dir="a.b/..c/d..")


def test_dump_event_line_is_canonical() -> None:
    event = MetricEvent(
        run_id="run_001",
        seq=7,
        timestamp=UTC_NOW,
        name="residual",
        value=-0.0,
        unit="1",
    )
    line = dump_event_line(event)
    payload = json.loads(line)
    assert list(payload.keys()) == sorted(payload.keys())
    assert payload["value"] == 0.0
    assert '"value":0.0' in line
    assert " " not in line

    rounded = MetricEvent(
        run_id="run_001",
        seq=8,
        timestamp=UTC_NOW,
        name="residual",
        value=0.1234567890123456,
    )
    assert json.loads(dump_event_line(rounded))["value"] == 0.123456789012
    assert dump_event_line(rounded) == dump_event_line(rounded)


def test_generated_schemas_on_disk_match_fresh_generation_and_draft_2020_12(
    tmp_path: Path,
) -> None:
    schemas_a = generate_run_contract_schemas()
    schemas_b = generate_run_contract_schemas()
    assert schemas_a == schemas_b
    assert set(schemas_a.keys()) == set(RUN_CONTRACT_SCHEMA_FILES)
    for name in RUN_CONTRACT_SCHEMA_FILES:
        assert schemas_a[name] is not schemas_b[name]
        assert schemas_a[name]["$schema"] == JSON_SCHEMA_DIALECT
        assert schemas_a[name]["x-emengine-schema-version"] == RUN_CONTRACT_VERSION
        Draft202012Validator.check_schema(schemas_a[name])

    assert check_run_contract_schemas() == []

    for filename in RUN_CONTRACT_SCHEMA_FILES:
        disk_path = GENERATED_JSON_DIR / filename
        raw_bytes = disk_path.read_bytes()
        assert b"\r" not in raw_bytes
        expected_bytes = render_schema_json(schemas_a[filename]).encode("utf-8")
        assert raw_bytes == expected_bytes
        Draft202012Validator.check_schema(json.loads(raw_bytes.decode("utf-8")))

    # Structural checks on generated schemas
    event_schema = schemas_a["event.schema.json"]
    assert "oneOf" in event_schema
    assert event_schema["discriminator"]["propertyName"] == "kind"
    for event_def_name in ("StageEvent", "MetricEvent", "ArtifactEvent", "CompleteEvent", "ErrorEvent"):
        event_def = event_schema["$defs"][event_def_name]
        assert event_def["additionalProperties"] is False
        # CD-056: every exported pattern ends in ``$(?!\n)`` (no trailing newline in Python ``re``).
        assert event_def["properties"]["run_id"]["pattern"] == r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$(?!\n)"
    code_schema = event_schema["$defs"]["ErrorEvent"]["properties"]["code"]
    assert code_schema == {"$ref": "#/$defs/ErrorCode"}
    error_code_def = event_schema["$defs"]["ErrorCode"]
    assert error_code_def["type"] == "integer"
    assert sorted(error_code_def["enum"]) == list(range(-32016, -32000))
    assert sorted(error_code_def["enum"]) == sorted(int(c) for c in ErrorCode)

    runspec_schema = schemas_a["runspec.schema.json"]
    assert runspec_schema["additionalProperties"] is False
    assert runspec_schema["properties"]["run_id"]["pattern"] == r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$(?!\n)"  # CD-056
    for def_name in ("ExpectedArtifact", "RunPaths", "SolverConfig"):
        assert runspec_schema["$defs"][def_name]["additionalProperties"] is False

    metadata_schema = schemas_a["metadata.schema.json"]
    assert metadata_schema["additionalProperties"] is False

    # write_run_contract_schemas and check_run_contract_schemas round-trip in tmp_path
    written = write_run_contract_schemas(tmp_path)
    assert [p.name for p in written] == sorted(RUN_CONTRACT_SCHEMA_FILES)
    assert check_run_contract_schemas(tmp_path) == []
    for filename in RUN_CONTRACT_SCHEMA_FILES:
        assert (tmp_path / filename).read_bytes() == (GENERATED_JSON_DIR / filename).read_bytes()

    corrupted = tmp_path / "event.schema.json"
    corrupted.write_bytes(b"{}\n")
    assert check_run_contract_schemas(tmp_path) == ["event.schema.json"]

    (tmp_path / "runspec.schema.json").unlink()
    assert check_run_contract_schemas(tmp_path) == [
        "event.schema.json",
        "runspec.schema.json",
    ]


def test_schema_version_default_and_1_0_0_rejection() -> None:
    assert RUN_CONTRACT_VERSION == "1.0.1"
    spec = RunSpec(
        run_id="run_v1",
        runner="nec2c",
        engine="nec2c",
        solver=_make_solver_config("nec2c"),
    )
    assert spec.schema_version == "1.0.1"

    evt = StageEvent(
        run_id="run_v1",
        seq=0,
        timestamp=UTC_NOW,
        stage="init",
        status="started",
    )
    assert evt.schema_version == "1.0.1"

    runspec_validator = Draft202012Validator(_load_disk_schema("runspec.schema.json"))
    event_validator = Draft202012Validator(_load_disk_schema("event.schema.json"))

    bad_spec_dict = spec.model_dump(mode="json")
    bad_spec_dict["schema_version"] = "1.0.0"
    with pytest.raises(ValidationError):
        RunSpec.model_validate(bad_spec_dict)
    with pytest.raises(jsonschema.ValidationError):
        runspec_validator.validate(bad_spec_dict)

    bad_evt_dict = evt.model_dump(mode="json")
    bad_evt_dict["schema_version"] = "1.0.0"
    with pytest.raises(ValidationError):
        RUN_EVENT_ADAPTER.validate_python(bad_evt_dict)
    with pytest.raises(jsonschema.ValidationError):
        event_validator.validate(bad_evt_dict)


def test_run_spec_validators_and_extra_fields() -> None:
    # Engine / solver.engine mismatch
    with pytest.raises(ValidationError) as exc_engine:
        RunSpec(
            run_id="run_1",
            runner="nec2c",
            engine="nec2c",
            solver=_make_solver_config("emerge", mesh_settings={}),
        )
    assert "solver.engine" in str(exc_engine.value)

    # Runner mismatch
    with pytest.raises(ValidationError) as exc_runner:
        RunSpec(
            run_id="run_1",
            runner="openems",
            engine="nec2c",
            solver=_make_solver_config("nec2c"),
        )
    assert "incompatible" in str(exc_runner.value)

    # gmsh accepted with emerge
    gmsh_spec = RunSpec(
        run_id="run_mesh",
        runner="gmsh",
        engine="emerge",
        solver=_make_solver_config("emerge", mesh_settings={}),
    )
    assert gmsh_spec.runner == "gmsh"

    # palace accepted for palace_ssh and palace_local
    assert ENGINE_RUNNER["palace_ssh"] == "palace"
    palace_ssh_spec = RunSpec(
        run_id="run_palace",
        runner="palace",
        engine="palace_ssh",
        solver=_make_solver_config("palace_ssh", mesh_settings={}),
    )
    assert palace_ssh_spec.engine == "palace_ssh"

    # Disallowed hardware keys rejected
    assert ALLOWED_HARDWARE_KEYS == frozenset({"threads", "gpu_backend", "ssh_profile_id"})
    for bad_key in ("ssh_host", "password"):
        with pytest.raises(ValidationError) as exc_hw:
            RunSpec(
                run_id="run_hw",
                runner="palace",
                engine="palace_ssh",
                solver=_make_solver_config(
                    "palace_ssh",
                    mesh_settings={},
                    hardware={bad_key: "secret"},
                ),
            )
        assert bad_key in str(exc_hw.value)

    # Default hardware accepted
    default_hw_spec = RunSpec(
        run_id="run_def",
        runner="nec2c",
        engine="nec2c",
        solver=_make_solver_config("nec2c"),
    )
    assert set(default_hw_spec.solver.hardware.keys()) == ALLOWED_HARDWARE_KEYS

    # Unknown top-level field rejected in pydantic and jsonschema
    bad_extra = default_hw_spec.model_dump(mode="json")
    bad_extra["unexpected_top_field"] = 123
    with pytest.raises(ValidationError):
        RunSpec.model_validate(bad_extra)
    with pytest.raises(jsonschema.ValidationError):
        Draft202012Validator(_load_disk_schema("runspec.schema.json")).validate(bad_extra)


def _stub_spec_dict(engine: str = "nec2c", runner: str = "nec2c") -> dict[str, Any]:
    mesh = {"segments_per_wavelength": 20.0} if engine == "nec2c" else {}
    return RunSpec(
        run_id="run_001",
        runner=runner,
        engine=engine,
        solver=_make_solver_config(engine, mesh_settings=mesh),
    ).model_dump(mode="json")


def _agree(validator: Draft202012Validator, payload: dict[str, Any]) -> bool:
    """Return the shared verdict; fail if JSON Schema and Pydantic disagree."""
    schema_ok = validator.is_valid(payload)
    try:
        RunSpec.model_validate(payload)
        pydantic_ok = True
    except ValidationError:
        pydantic_ok = False
    assert schema_ok == pydantic_ok, (schema_ok, pydantic_ok, payload)
    return schema_ok


def test_run_spec_cross_field_invariants_enforced_by_json_schema_alone() -> None:
    """Shims validate with the schema file only, so it must carry the invariants."""
    validator = Draft202012Validator(_load_disk_schema("runspec.schema.json"))
    runners = ("emerge", "openems", "nec2c", "palace", "gmsh")
    accepted: set[tuple[str, str]] = set()
    for engine in ENGINE_RUNNER:
        base = _stub_spec_dict(engine, ENGINE_RUNNER[engine])
        for runner in runners:
            payload = json.loads(json.dumps(base))
            payload["runner"] = runner
            if _agree(validator, payload):
                accepted.add((engine, runner))
        for other_engine in ENGINE_RUNNER:
            payload = json.loads(json.dumps(base))
            payload["solver"]["engine"] = other_engine
            payload["solver"]["mesh_settings"] = {}
            assert _agree(validator, payload) == (other_engine == engine)
    assert accepted == {
        (engine, runner)
        for engine, own_runner in ENGINE_RUNNER.items()
        for runner in (own_runner, "gmsh")
    }
    assert len(accepted) == 10


@pytest.mark.parametrize(
    ("hardware", "valid"),
    [
        ({"threads": 0, "gpu_backend": "auto", "ssh_profile_id": None}, True),
        ({"threads": 8, "gpu_backend": "cuda", "ssh_profile_id": "cluster-a_01"}, True),
        ({}, True),
        ({"ssh_host": "host.example"}, False),
        ({"password": "hunter2"}, False),
        ({"username": "alice"}, False),
        ({"ssh_profile_id": "user@host.example"}, False),
        ({"ssh_profile_id": "host.example.com"}, False),
        ({"ssh_profile_id": "10.0.0.5"}, False),
        ({"ssh_profile_id": "ssh://host"}, False),
        ({"ssh_profile_id": "alice:secret"}, False),
        ({"ssh_profile_id": ""}, False),
        ({"ssh_profile_id": "profile\n"}, False),
        ({"gpu_backend": "user@gpu.example"}, False),
        ({"gpu_backend": "a b"}, False),
        ({"threads": 4, "Threads": 4}, False),
    ],
)
def test_run_spec_hardware_cannot_carry_hostnames_or_credentials(
    hardware: dict[str, Any], valid: bool
) -> None:
    validator = Draft202012Validator(_load_disk_schema("runspec.schema.json"))
    payload = _stub_spec_dict("palace_ssh", "palace")
    payload["solver"]["hardware"] = hardware
    try:
        RunSpec.model_validate(payload)
        pydantic_ok = True
    except ValidationError:
        pydantic_ok = False
    assert pydantic_ok is valid
    # Python's ``re`` lets ``$`` match before a trailing newline; ECMA-262 does not.
    if hardware != {"ssh_profile_id": "profile\n"}:
        assert validator.is_valid(payload) is valid


def test_run_metadata_reexport_and_schema_validation() -> None:
    assert RunMetadata is models.RunMetadata

    metadata_validator = Draft202012Validator(_load_disk_schema("metadata.schema.json"))
    valid_meta = {
        "run_id": "run_001",
        "timestamp": UTC_NOW_ISO,
        "solver_engine": "nec2c",
        "solver_version": "1.3.1",
        "platform": "win32-x86_64",
        "mesh_settings_hash": "deadbeef",
        "status": "completed",
        "wall_time_s": 1.25,
        "peak_rss_mb": 64.0,
        "exit_code": 0,
    }
    metadata_validator.validate(valid_meta)
    assert RunMetadata.model_validate(valid_meta).solver_version == "1.3.1"

    missing_solver_version = dict(valid_meta)
    missing_solver_version.pop("solver_version")
    with pytest.raises(ValidationError):
        RunMetadata.model_validate(missing_solver_version)
    with pytest.raises(jsonschema.ValidationError):
        metadata_validator.validate(missing_solver_version)


@pytest.mark.parametrize(
    "bad_run_id",
    ["run 1", "a/b", "..", "", "abc\n", "x" * 129],
)
def test_run_id_rejects_invalid_values(bad_run_id: str) -> None:
    with pytest.raises(ValidationError):
        RunSpec(
            run_id=bad_run_id,
            runner="nec2c",
            engine="nec2c",
            solver=_make_solver_config("nec2c"),
        )
    with pytest.raises(ValidationError):
        StageEvent(
            run_id=bad_run_id,
            seq=0,
            timestamp=UTC_NOW,
            stage="init",
            status="started",
        )


@pytest.mark.parametrize(
    "good_run_id",
    ["0193a8b2-0000-7000-8000-000000000001", "run_001"],
)
def test_run_id_accepts_valid_values(good_run_id: str) -> None:
    spec = RunSpec(
        run_id=good_run_id,
        runner="nec2c",
        engine="nec2c",
        solver=_make_solver_config("nec2c"),
    )
    assert spec.run_id == good_run_id
    Draft202012Validator(_load_disk_schema("runspec.schema.json")).validate(
        spec.model_dump(mode="json")
    )


def test_event_envelope_seq_timestamp_and_missing_run_id() -> None:
    for bad_seq in (-1, 1.5, True, False):
        with pytest.raises(ValidationError):
            StageEvent(
                run_id="run_001",
                seq=bad_seq,  # type: ignore[arg-type]
                timestamp=UTC_NOW,
                stage="init",
                status="started",
            )

    naive_dt = datetime(2026, 12, 14, 3, 45, 0)
    with pytest.raises(ValidationError):
        StageEvent(
            run_id="run_001",
            seq=0,
            timestamp=naive_dt,
            stage="init",
            status="started",
        )

    missing_run_id = {
        "schema_version": SCHEMA_VERSION,
        "seq": 0,
        "timestamp": UTC_NOW_ISO,
        "kind": "stage",
        "stage": "init",
        "status": "started",
    }
    with pytest.raises(ValidationError):
        RUN_EVENT_ADAPTER.validate_python(missing_run_id)
    with pytest.raises(jsonschema.ValidationError):
        Draft202012Validator(_load_disk_schema("event.schema.json")).validate(
            missing_run_id
        )

    # Inherited EMEngineModel config: extra="forbid" and allow_inf_nan=False
    with pytest.raises(ValidationError):
        StageEvent(
            run_id="run_001",
            seq=0,
            timestamp=UTC_NOW,
            stage="init",
            status="started",
            unknown_field=1,  # type: ignore[call-arg]
        )
    for bad_float in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValidationError):
            MetricEvent(
                run_id="run_001",
                seq=0,
                timestamp=UTC_NOW,
                name="loss",
                value=bad_float,
            )


def test_run_contract_source_isolation_ast() -> None:
    source_path = Path(run_contract.__file__)
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(source_path))

    forbidden_modules = {
        "emerge",
        "gmsh",
        "openems",
        "nec2c",
        "palace",
        "CSXCAD",
        "jsonschema",
        "importlib",
        "ctypes",
    }
    forbidden_calls = {"eval", "exec"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top_pkg = alias.name.split(".", 1)[0]
                assert top_pkg not in forbidden_modules, f"Forbidden import: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None:
                top_pkg = node.module.split(".", 1)[0]
                assert top_pkg not in forbidden_modules, (
                    f"Forbidden from-import: {node.module}"
                )
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in forbidden_calls:
                raise AssertionError(f"Forbidden call: {node.func.id}")
            if isinstance(node.func, ast.Attribute) and node.func.attr in forbidden_calls:
                raise AssertionError(f"Forbidden method call: {node.func.attr}")
        elif isinstance(node, ast.Name) and node.id in forbidden_modules:
            raise AssertionError(f"Forbidden identifier reference: {node.id}")


# ---------------------------------------------------------------------------
# 1R interim review (2026-12-14): CD-024 vocabulary and field pins.
# Written out from the CD-024 row, not read from the implementation.
# ---------------------------------------------------------------------------

_ENVELOPE_FIELDS = ["schema_version", "run_id", "seq", "timestamp"]

# model name -> (field names in order, required field names, defaults of the rest)
FROZEN_RUN_CONTRACT_FIELDS: dict[str, tuple[list[str], set[str], dict[str, Any]]] = {
    "RunPaths": (
        ["input_snapshot_dir", "events_file", "raw_log_file", "metadata_file", "output_dir"],
        set(),
        {
            "input_snapshot_dir": "input_snapshot",
            "events_file": "progress.jsonl",
            "raw_log_file": "solver_raw.log",
            "metadata_file": "metadata.json",
            "output_dir": "outputs",
        },
    ),
    "ExpectedArtifact": (
        ["kind", "rel_path", "required"],
        {"kind", "rel_path"},
        {"required": True},
    ),
    "RunSpec": (
        ["schema_version", "run_id", "runner", "engine", "solver", "paths", "expected_artifacts"],
        {"run_id", "runner", "engine", "solver"},
        {
            "schema_version": "1.0.1",
            "paths": {
                "input_snapshot_dir": "input_snapshot",
                "events_file": "progress.jsonl",
                "raw_log_file": "solver_raw.log",
                "metadata_file": "metadata.json",
                "output_dir": "outputs",
            },
            "expected_artifacts": [],
        },
    ),
    "StageEvent": (
        [*_ENVELOPE_FIELDS, "kind", "stage", "status", "message", "progress"],
        {"run_id", "seq", "timestamp", "stage", "status"},
        {"schema_version": "1.0.1", "kind": "stage", "message": "", "progress": None},
    ),
    "MetricEvent": (
        [*_ENVELOPE_FIELDS, "kind", "name", "value", "unit", "step"],
        {"run_id", "seq", "timestamp", "name", "value"},
        {"schema_version": "1.0.1", "kind": "metric", "unit": "", "step": None},
    ),
    "ArtifactEvent": (
        [*_ENVELOPE_FIELDS, "kind", "artifact_kind", "rel_path", "sha256", "size_bytes"],
        {"run_id", "seq", "timestamp", "artifact_kind", "rel_path"},
        {"schema_version": "1.0.1", "kind": "artifact", "sha256": None, "size_bytes": None},
    ),
    "CompleteEvent": (
        [*_ENVELOPE_FIELDS, "kind", "status", "exit_code", "wall_time_s", "peak_rss_mb"],
        {"run_id", "seq", "timestamp", "status", "exit_code", "wall_time_s"},
        {"schema_version": "1.0.1", "kind": "complete", "peak_rss_mb": None},
    ),
    "ErrorEvent": (
        [*_ENVELOPE_FIELDS, "kind", "code", "message", "fatal", "entity_ids", "details"],
        {"run_id", "seq", "timestamp", "code", "message"},
        {
            "schema_version": "1.0.1",
            "kind": "error",
            "fatal": True,
            "entity_ids": [],
            "details": {},
        },
    ),
}


@pytest.mark.parametrize("model_name", sorted(FROZEN_RUN_CONTRACT_FIELDS))
def test_run_contract_fields_and_defaults_match_the_cd024_table(model_name: str) -> None:
    names, required, defaults = FROZEN_RUN_CONTRACT_FIELDS[model_name]
    model = getattr(run_contract, model_name)
    assert list(model.model_fields) == names
    assert {n for n, f in model.model_fields.items() if f.is_required()} == required
    actual_defaults: dict[str, Any] = {}
    for name, field in model.model_fields.items():
        if not field.is_required():
            value = field.get_default(call_default_factory=True)
            actual_defaults[name] = (
                value.model_dump(mode="json") if hasattr(value, "model_dump") else value
            )
    assert actual_defaults == defaults


def test_run_contract_vocabularies_match_cd024() -> None:
    from typing import get_args

    assert get_args(run_contract.ArtifactKind) == (
        "mesh",
        "mesh_preview",
        "touchstone",
        "sparam",
        "radiation",
        "field_slice",
        "sar",
        "emc",
        "log",
        "other",
    )
    assert get_args(run_contract.RunnerName) == ("emerge", "openems", "nec2c", "palace", "gmsh")
    assert get_args(run_contract.SolverEngine) == (
        "emerge",
        "openems",
        "nec2c",
        "palace_local",
        "palace_ssh",
    )
    assert EVENT_KINDS == ("stage", "metric", "artifact", "complete", "error")
    assert get_args(StageEvent.model_fields["status"].annotation) == ("started", "completed")
    assert get_args(CompleteEvent.model_fields["status"].annotation) == (
        "completed",
        "failed",
        "cancelled",
        "oom_killed",
    )
    assert dict(ENGINE_RUNNER) == {
        "emerge": "emerge",
        "openems": "openems",
        "nec2c": "nec2c",
        "palace_local": "palace",
        "palace_ssh": "palace",
    }
    assert ALLOWED_HARDWARE_KEYS == frozenset({"threads", "gpu_backend", "ssh_profile_id"})


def _event_payload(kind: str, **fields: Any) -> dict[str, Any]:
    return {
        "schema_version": "1.0.1",
        "run_id": "run_001",
        "seq": 0,
        "timestamp": UTC_NOW_ISO,
        "kind": kind,
        **fields,
    }


@pytest.mark.parametrize(
    "payload",
    [
        _event_payload("stage", stage="mesh", status="started", progress=1.5),
        _event_payload("stage", stage="mesh", status="started", progress=-0.1),
        _event_payload("stage", stage="mesh", status="running"),
        _event_payload("stage", stage="", status="started"),
        _event_payload("artifact", artifact_kind="vtk", rel_path="outputs/a.vtk"),
        _event_payload("artifact", artifact_kind="mesh", rel_path="outputs/a", size_bytes=-1),
        _event_payload("artifact", artifact_kind="mesh", rel_path="outputs/a", sha256="ABC"),
        _event_payload("complete", status="timeout", exit_code=0, wall_time_s=1.0),
        _event_payload("complete", status="completed", exit_code=0, wall_time_s=-1.0),
        _event_payload("metric", name="", value=1.0),
        _event_payload("metric", name="residual", value=1.0, step=-1),
        {**_event_payload("metric", name="residual", value=1.0), "seq": -1},
    ],
    ids=lambda payload: f"{payload['kind']}-" + "-".join(
        f"{k}={v!r}" for k, v in payload.items() if k not in ("schema_version", "run_id", "timestamp", "kind")
    ),
)
def test_event_value_limits_of_cd024_are_enforced_in_pydantic_and_json_schema(
    payload: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError):
        RUN_EVENT_ADAPTER.validate_python(payload)
    validator = Draft202012Validator(_load_disk_schema("event.schema.json"))
    assert list(validator.iter_errors(payload)), payload


def test_event_progress_bounds_are_inclusive() -> None:
    validator = Draft202012Validator(_load_disk_schema("event.schema.json"))
    for progress in (0.0, 0.5, 1.0, None):
        payload = _event_payload("stage", stage="solve", status="started", progress=progress)
        assert RUN_EVENT_ADAPTER.validate_python(payload).progress == progress
        validator.validate(payload)


# CD-042: samples that the old pattern judged differently from the validator,
# or differently in Python ``re`` and ECMA-262 (trailing newline after "." / "..").
@pytest.mark.parametrize(
    "bad_path",
    ["..\n", "a/.\n", ".\n", "a/..\n", "outputs\n", "1:/x", "NUL", "sub/nul.txt", "x.", "x ", "a:b"],
)
def test_cd042_run_paths_reject_newline_device_and_alias_forms(bad_path: str) -> None:
    with pytest.raises(ValidationError):
        RunPaths(events_file=bad_path)
    assert re.search(RUN_REL_PATH_JSON_PATTERN, bad_path) is None
    validator = Draft202012Validator({"type": "string", "pattern": RUN_REL_PATH_JSON_PATTERN})
    assert not validator.is_valid(bad_path)
    assert RUN_REL_PATH_JSON_PATTERN == models.PROJECT_REL_PATH_JSON_PATTERN
    assert run_contract.RunId is models.RunId


# --- 1R-13 reopen review: CD-057, CD-058, CD-061, CD-063 ---------------------


def _run_spec_payload(hardware: dict[str, Any]) -> dict[str, Any]:
    solver = _make_solver_config().model_dump(mode="json")
    solver["hardware"] = hardware
    return {"run_id": "run_001", "runner": "nec2c", "engine": "nec2c", "solver": solver}


@pytest.mark.parametrize("bad_threads", ["many", "4", -1, 1.5, None])
def test_cd057_run_spec_threads_is_a_non_negative_integer(bad_threads: Any) -> None:
    good = _run_spec_payload({"threads": 8})
    assert RunSpec.model_validate(good).solver.hardware["threads"] == 8
    assert RunSpec.model_validate(_run_spec_payload({"threads": 0})).solver.hardware["threads"] == 0
    validator = Draft202012Validator(_load_disk_schema("runspec.schema.json"))
    assert not list(validator.iter_errors(good))
    bad = _run_spec_payload({"threads": bad_threads})
    with pytest.raises(ValidationError):
        RunSpec.model_validate(bad)
    assert list(validator.iter_errors(bad)), bad_threads


def test_cd058_event_integers_stay_within_the_safe_range() -> None:
    from emengine.schema import serialize

    limit = serialize.MAX_SAFE_INTEGER
    assert limit == 2**53 - 1 == 9007199254740991
    base = {"run_id": "run_001", "timestamp": UTC_NOW_ISO}
    validator = Draft202012Validator(_load_disk_schema("event.schema.json"))
    cases = [
        ({**base, "kind": "stage", "stage": "s", "status": "started"}, "seq"),
        ({**base, "kind": "metric", "seq": 0, "name": "n", "value": 1.0, "unit": ""}, "step"),
        ({**base, "kind": "artifact", "seq": 0, "artifact_kind": "touchstone", "rel_path": "outputs/a.s2p"},
         "size_bytes"),
    ]
    for payload, field in cases:
        at_limit = {**payload, field: limit}
        assert getattr(RUN_EVENT_ADAPTER.validate_python(at_limit), field) == limit
        assert not list(validator.iter_errors(at_limit)), field
        over = {**payload, field: limit + 1}
        with pytest.raises(ValidationError):
            RUN_EVENT_ADAPTER.validate_python(over)
        assert list(validator.iter_errors(over)), field


def test_cd058_event_line_escapes_unicode_line_separators() -> None:
    event = StageEvent(run_id="run_001", seq=0, timestamp=UTC_NOW, stage="solve", status="started",
                       message="line one line two para\u0085next")
    line = dump_event_line(event)
    assert "\\u2028" in line and "\\u2029" in line and "\\u0085" in line
    assert not any(char in line for char in "  \u0085\n\r")
    assert len(line.splitlines()) == 1, "one event is one line for str.splitlines"
    assert parse_event_line(line) == event
    assert dump_event_line(parse_event_line(line)) == line
    # Two events written to a file and split the way a reader does.
    text = line + "\n" + dump_event_line(_sample_events()[1]) + "\n"
    assert [parse_event_line(part) for part in text.splitlines()] == [event, _sample_events()[1]]


def test_cd061_stage_status_vocabulary_and_repeated_started() -> None:
    from typing import get_args

    assert get_args(StageEvent.model_fields["status"].annotation) == ("started", "completed")
    with pytest.raises(ValidationError):
        StageEvent(run_id="r", seq=0, timestamp=UTC_NOW, stage="solve", status="failed")
    # A repeated "started" for the same stage is a progress update and is valid.
    updates = [StageEvent(run_id="r", seq=n, timestamp=UTC_NOW, stage="solve", status="started", progress=p)
               for n, p in enumerate((0.1, 0.5, 0.9))]
    assert [parse_event_line(dump_event_line(e)).progress for e in updates] == [0.1, 0.5, 0.9]
    # The CD-061 stream rules live in this docstring and in runners/README.md (no validator).
    doc = " ".join((run_contract.RunEventBase.__doc__ or "").split())
    for phrase in ("``seq`` starts at 0", "increases by exactly 1", "exactly one ``complete`` event",
                   "nothing follows it", "the kernel appends the fatal ``error`` event and the ``complete`` event",
                   "next ``seq`` values", "integer literal", "at LF only"):
        assert phrase in doc, phrase
    readme = " ".join((Path(__file__).resolve().parents[3] / "runners" / "README.md").read_text(encoding="utf-8").split())
    for phrase in ("`seq` starts at 0 and increases by exactly 1", "exactly one `complete` event, last",
                   "the kernel appends the fatal `error` event and the `complete` event"):
        assert phrase in readme, phrase


def test_cd061_complete_event_and_run_metadata_agree_on_nullable_memory() -> None:
    complete = CompleteEvent(run_id="r", seq=5, timestamp=UTC_NOW, status="failed", exit_code=139,
                             wall_time_s=9.0, peak_rss_mb=None)
    metadata = RunMetadata.model_validate({
        "run_id": "r", "timestamp": UTC_NOW_ISO, "solver_engine": "openems", "solver_version": "1",
        "platform": "p", "status": complete.status, "wall_time_s": complete.wall_time_s,
        "peak_rss_mb": complete.peak_rss_mb, "exit_code": complete.exit_code})
    assert metadata.peak_rss_mb is None and metadata.schema_version == SCHEMA_VERSION
    validator = Draft202012Validator(_load_disk_schema("metadata.schema.json"))
    assert not list(validator.iter_errors(metadata.model_dump(mode="json")))
    for model, name in ((CompleteEvent, "complete"), (RunMetadata, "metadata")):
        for field in ("wall_time_s", "peak_rss_mb"):
            bounds = [m for m in model.model_fields[field].metadata if hasattr(m, "ge")]
            assert [b.ge for b in bounds] == [0.0], (name, field)


def test_cd063_missing_schema_version_is_read_as_1_0_1_and_always_written() -> None:
    """Recorded rule: a document without the field is 1.0.1; a writer always writes it."""
    line = '{"kind":"stage","run_id":"r","seq":0,"stage":"s","status":"started","timestamp":"2026-12-14T03:45:00Z"}'
    event = parse_event_line(line)
    assert event.schema_version == "1.0.1"
    assert '"schema_version":"1.0.1"' in dump_event_line(event)
    spec = RunSpec.model_validate(_run_spec_payload({"threads": 1}))
    assert spec.schema_version == "1.0.1" and spec.model_dump(mode="json")["schema_version"] == "1.0.1"
    metadata = {"run_id": "r", "timestamp": UTC_NOW_ISO, "solver_engine": "nec2c", "solver_version": "1",
                "platform": "p", "status": "completed", "wall_time_s": 1.0, "peak_rss_mb": 1.0, "exit_code": 0}
    assert RunMetadata.model_validate(metadata).model_dump(mode="json")["schema_version"] == "1.0.1"
    for model in (models.ProjectManifest, models.ParameterTable, models.GeometryDAG, models.StackupSpec,
                  models.MaterialLibrary, models.ExcitationBoundarySetup, models.SolverConfig,
                  models.PostProcessConfig, RunMetadata, RunSpec, StageEvent, MetricEvent, ArtifactEvent,
                  CompleteEvent, ErrorEvent):
        field = model.model_fields["schema_version"]
        assert field.default == "1.0.1" and not field.is_required(), model.__name__
    # Any other stated version is refused, so "missing" can never mean a later version.
    for other in ("1.0.0", "1.0.2", "2.0.0", ""):
        with pytest.raises(ValidationError):
            parse_event_line(line[:-1] + f',"schema_version":"{other}"}}')
