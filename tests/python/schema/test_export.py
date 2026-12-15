"""Tests for the schema export + TypeScript codegen pipeline (task 1R-06, CD-039).

Covers ``python -m emengine.schema.export`` (deterministic draft 2020-12 JSON
Schema, ``--check`` drift detection) and ``node scripts/codegen_ts.mjs``
(TypeScript generation, ``--check``, strict ``tsc`` compilation).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError as JsonSchemaValidationError
from pydantic import BaseModel

from emengine.schema import errors, models, run_contract, serialize, wire
from emengine.schema import export as schema_export
from emengine.schema.export import (
    check_schemas,
    generate_schemas,
    main,
    render_schemas,
    write_schemas,
)

ROOT = Path(__file__).resolve().parents[3]
JSON_DIR = ROOT / "python" / "emengine" / "schema" / "generated" / "json"
TS_DIR = ROOT / "python" / "emengine" / "schema" / "generated" / "typescript"
CODEGEN = "scripts/codegen_ts.mjs"
TSC = ROOT / "node_modules" / "typescript" / "bin" / "tsc"

RUN_CONTRACT_FILES = {"event.schema.json", "metadata.schema.json", "runspec.schema.json"}
EXPORT_OWNED_FILES = {
    "manifest.schema.json",
    "parameters.schema.json",
    "geometry.schema.json",
    "stackup.schema.json",
    "materials.schema.json",
    "setup.schema.json",
    "solver.schema.json",
    "post.schema.json",
    "package_manifest.schema.json",
    "errors.schema.json",
    "wire.schema.json",
}
EXPECTED_JSON_FILES = EXPORT_OWNED_FILES | RUN_CONTRACT_FILES
EXPECTED_TS_FILES = {
    "errors.ts",
    "index.ts",
    "methods.ts",
    "models.ts",
    "run_contract.ts",
    "wire.ts",
}
PAYLOAD_NAMES = (
    "SparamPayload",
    "RadiationPayload",
    "FieldSlicePayload",
    "SarPayload",
    "EmcPayload",
)
UUID_A = "0193a8b2-0000-7000-8000-000000000001"


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, cwd=ROOT, timeout=300)


def _node() -> str:
    node = shutil.which("node")
    if node is None:
        pytest.fail("node is required for the TypeScript codegen tests but was not found on PATH")
    return node


def _codegen(*args: str) -> subprocess.CompletedProcess[str]:
    return _run([_node(), CODEGEN, *args])


def _read_dir(directory: Path) -> dict[str, bytes]:
    return {entry.name: entry.read_bytes() for entry in directory.iterdir()}


def _strip_comments_and_strings(text: str) -> str:
    pattern = r"/\*[\s\S]*?\*/|//[^\n]*|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'"
    return re.sub(pattern, "", text)


def _ts_exports(text: str) -> list[str]:
    return re.findall(r"^export (?:interface|type|const|enum) (\w+)", text, re.MULTILINE)


def _wire_validator(type_name: str) -> Draft202012Validator:
    bundle = generate_schemas()["wire.schema.json"]
    schema = {
        "$schema": run_contract.JSON_SCHEMA_DIALECT,
        "$ref": f"#/$defs/{type_name}",
        "$defs": bundle["$defs"],
    }
    return Draft202012Validator(schema)


# --------------------------------------------------------------------------- JSON Schema


def test_export_file_set_is_exactly_the_fourteen_schema_files() -> None:
    assert set(generate_schemas()) == EXPECTED_JSON_FILES
    assert len(EXPECTED_JSON_FILES) == 14
    assert {entry.name for entry in JSON_DIR.iterdir()} == EXPECTED_JSON_FILES


def test_export_twice_is_byte_identical_and_matches_committed_files(tmp_path: Path) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    written = write_schemas(first)
    write_schemas(second)
    assert {path.name for path in written} == EXPECTED_JSON_FILES
    assert _read_dir(first) == _read_dir(second)
    assert _read_dir(first) == _read_dir(JSON_DIR)
    assert render_schemas() == _read_dir(JSON_DIR)


def test_rendered_bytes_are_canonical_and_order_independent() -> None:
    for filename, data in render_schemas().items():
        assert b"\r" not in data, filename
        assert data.endswith(b"\n") and not data.endswith(b"\n\n"), filename
        assert not data.startswith(b"\xef\xbb\xbf"), filename
        parsed = json.loads(data)
        # Re-serializing with reversed key order must give the same bytes.
        reordered = json.loads(
            json.dumps(parsed), object_pairs_hook=lambda pairs: dict(reversed(pairs))
        )
        assert serialize.dumps(reordered).encode("utf-8") == data, filename


def test_export_survives_registry_dict_reordering(monkeypatch: pytest.MonkeyPatch) -> None:
    baseline = render_schemas()
    monkeypatch.setattr(
        schema_export, "ROOT_MODELS", dict(reversed(list(schema_export.ROOT_MODELS.items())))
    )
    monkeypatch.setattr(wire, "WIRE_TYPES", dict(reversed(list(wire.WIRE_TYPES.items()))))
    monkeypatch.setattr(wire, "METHODS", dict(reversed(list(wire.METHODS.items()))))
    assert render_schemas() == baseline


def test_check_passes_on_clean_tree(capsys: pytest.CaptureFixture[str]) -> None:
    assert check_schemas() == []
    assert main(["--check"]) == 0
    assert "up to date" in capsys.readouterr().out
    proc = _run([sys.executable, "-m", "emengine.schema.export", "--check"])
    assert proc.returncode == 0, proc.stderr
    assert "schema export: up to date" in proc.stdout


def test_check_reports_stale_missing_and_unexpected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    copy = tmp_path / "copy"
    shutil.copytree(JSON_DIR, copy)
    assert check_schemas(copy) == []

    manifest = copy / "manifest.schema.json"
    manifest.write_bytes(manifest.read_bytes().replace(b'"1.0.1"', b'"1.0.0"', 1))
    assert check_schemas(copy) == ["stale: manifest.schema.json"]

    (copy / "parameters.schema.json").unlink()
    (copy / "stray.schema.json").write_bytes(b"{}\n")
    assert check_schemas(copy) == [
        "missing: parameters.schema.json",
        "stale: manifest.schema.json",
        "unexpected: stray.schema.json",
    ]
    before = _read_dir(copy)
    capsys.readouterr()
    assert main(["--check", "--out-dir", str(copy)]) == 1
    err = capsys.readouterr().err
    assert "stale: manifest.schema.json" in err
    assert "missing: parameters.schema.json" in err
    assert "unexpected: stray.schema.json" in err
    assert _read_dir(copy) == before, "--check must not write"

    proc = _run([sys.executable, "-m", "emengine.schema.export", "--check", "--out-dir", str(copy)])
    assert proc.returncode == 1
    assert "stale: manifest.schema.json" in proc.stderr


def test_check_detects_crlf_conversion(tmp_path: Path) -> None:
    copy = tmp_path / "copy"
    shutil.copytree(JSON_DIR, copy)
    target = copy / "solver.schema.json"
    target.write_bytes(target.read_bytes().replace(b"\n", b"\r\n"))
    assert check_schemas(copy) == ["stale: solver.schema.json"]


def test_every_schema_file_is_valid_draft_2020_12() -> None:
    for filename in sorted(EXPECTED_JSON_FILES):
        schema = json.loads((JSON_DIR / filename).read_bytes())
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema", filename
        Draft202012Validator.check_schema(schema)
        assert schema["x-emengine-schema-version"] == "1.0.1", filename


def test_manifest_schema_version_const_and_banner() -> None:
    schemas = generate_schemas()
    manifest = schemas["manifest.schema.json"]
    assert manifest["title"] == "ProjectManifest"
    assert manifest["properties"]["schema_version"]["const"] == "1.0.1"
    assert models.SCHEMA_VERSION == "1.0.1"
    for filename in sorted(EXPORT_OWNED_FILES):
        assert "DO NOT EDIT" in schemas[filename]["$comment"], filename
        assert schemas[filename]["x-emengine-schema-version"] == "1.0.1", filename


def test_module_roots_match_wire_module_registry() -> None:
    schemas = generate_schemas()
    for module, model in wire.MODULE_MODELS.items():
        filename = f"{module}.schema.json"
        assert schemas[filename]["title"] == model.__name__
        assert schemas[filename]["properties"]["schema_version"]["const"] == "1.0.1"


def test_run_contract_files_come_from_the_run_contract_generator() -> None:
    generated = run_contract.generate_run_contract_schemas()
    assert set(generated) == RUN_CONTRACT_FILES
    rendered = render_schemas()
    for filename, schema in generated.items():
        expected = run_contract.render_schema_json(schema).encode("utf-8")
        assert rendered[filename] == expected
        assert (JSON_DIR / filename).read_bytes() == expected
    assert run_contract.check_run_contract_schemas() == []


def test_wire_bundle_carries_the_method_registry() -> None:
    bundle = generate_schemas()["wire.schema.json"]
    defs = bundle["$defs"]
    methods = bundle["x-emengine-methods"]
    assert len(methods) == 14
    assert set(methods) == set(wire.METHOD_NAMES)
    for name, spec in wire.METHODS.items():
        assert methods[name] == {"params": spec.params_name, "result": spec.result_name}
        assert spec.params_name in defs and spec.result_name in defs

    notifications = bundle["x-emengine-notifications"]
    assert set(notifications) == set(wire.NOTIFICATION_NAMES)
    assert len(notifications) == 3
    # CD-062: ``schema`` names the generated file that defines the params type, because
    # ``RunEvent`` is the root of event.schema.json and is not in this file's ``$defs``.
    assert notifications["emengine/solve/event"] == {"params": "RunEvent", "schema": "event.schema.json"}
    assert notifications["emengine/project/diagnostics"] == {
        "params": "ProjectDiagnosticsParams", "schema": "wire.schema.json"}
    assert notifications["emengine/geometry/updated"] == {
        "params": "GeometryUpdatedParams", "schema": "wire.schema.json"}
    all_schemas = generate_schemas()
    for name, entry in notifications.items():
        target = all_schemas[entry["schema"]]
        assert entry["params"] in target.get("$defs", {}) or target.get("title") == entry["params"], name
    assert "RunEvent" not in defs
    assert "SolveEventParams" not in defs
    assert generate_schemas()["event.schema.json"]["title"] == "RunEvent"

    assert set(wire.WIRE_TYPES) - {"SolveEventParams"} <= set(defs)
    assert bundle["x-emengine-results-payloads"] == {
        query: model.__name__ for query, model in wire.RESULTS_PAYLOAD_MODELS.items()
    }
    assert set(bundle["x-emengine-results-payloads"]) == set(wire.RESULTS_QUERIES)
    assert defs["ResultsPayload"]["anyOf"] == [{"$ref": f"#/$defs/{name}"} for name in PAYLOAD_NAMES]
    assert bundle["x-emengine-protocol-error-codes"] == {
        "PARSE_ERROR": -32700,
        "INVALID_REQUEST": -32600,
        "METHOD_NOT_FOUND": -32601,
        "INVALID_PARAMS": -32602,
        "INTERNAL_ERROR": -32603,
    }


def test_error_codes_are_the_closed_set_of_sixteen() -> None:
    schema = generate_schemas()["errors.schema.json"]
    codes = schema["x-emengine-error-codes"]
    assert codes == {code.name: int(code) for code in errors.ErrorCode}
    assert sorted(codes.values()) == list(range(-32016, -32000))
    assert sorted(schema["$defs"]["ErrorCode"]["enum"]) == list(range(-32016, -32000))
    assert schema["title"] == "Diagnostic"


def test_same_named_definitions_are_identical_across_files() -> None:
    seen: dict[str, tuple[str, str]] = {}
    for filename, schema in generate_schemas().items():
        for name, definition in schema.get("$defs", {}).items():
            text = json.dumps(definition, sort_keys=True)
            if name in seen:
                assert seen[name][1] == text, f"{name}: {seen[name][0]} vs {filename}"
            else:
                seen[name] = (filename, text)
    assert "TopologicalRef" in seen and "ErrorCode" in seen


def test_exported_manifest_schema_validates_real_instances() -> None:
    validator = Draft202012Validator(generate_schemas()["manifest.schema.json"])
    manifest = models.ProjectManifest(
        project_id=UUID_A,
        name="Demo",
        domain_profile="rf_3d",
        active_solver="nec2c",
        created_at="2026-12-14T00:00:00Z",
    ).model_dump(mode="json")
    assert manifest["schema_version"] == "1.0.1"
    validator.validate(manifest)
    with pytest.raises(JsonSchemaValidationError):
        validator.validate({**manifest, "schema_version": "1.0.0"})
    with pytest.raises(JsonSchemaValidationError):
        validator.validate({**manifest, "unknown_field": 1})


def test_exported_wire_schemas_validate_real_instances() -> None:
    runtimes = dict.fromkeys(("kernel", "emerge", "openems", "nec2c", "gmsh", "build123d"), True)
    health = {"schema_version": "1.0.1", "python_version": "3.12.8", "runtimes": runtimes}  # CD-054
    wire.validate_result("emengine/health", health)
    health_validator = _wire_validator("HealthResult")
    health_validator.validate(health)
    with pytest.raises(JsonSchemaValidationError):
        health_validator.validate({**health, "runtimes": {"kernel": True}})
    with pytest.raises(JsonSchemaValidationError):
        health_validator.validate({"python_version": "3.12.8", "runtimes": runtimes})
    with pytest.raises(JsonSchemaValidationError):
        health_validator.validate({**health, "schema_version": "1.0.0"})

    error_validator = _wire_validator("JsonRpcError")
    error = {"code": -32001, "message": "bad", "data": {"diagnostics": []}}
    wire.JsonRpcError.model_validate(error)
    error_validator.validate(error)
    error_validator.validate({**error, "code": -32602})
    with pytest.raises(JsonSchemaValidationError):
        error_validator.validate({**error, "code": -32017})

    params_validator = _wire_validator("ResultsLoadParams")
    with pytest.raises(JsonSchemaValidationError):
        params_validator.validate({"project_dir": "p", "run_id": "r1", "query": "currents"})


def test_exported_event_schema_validates_real_event() -> None:
    validator = Draft202012Validator(json.loads((JSON_DIR / "event.schema.json").read_bytes()))
    event = {
        "schema_version": "1.0.1",
        "kind": "stage",
        "run_id": "run-1",
        "seq": 0,
        "timestamp": "2026-12-14T00:00:00Z",
        "stage": "mesh",
        "status": "started",
    }
    run_contract.RUN_EVENT_ADAPTER.validate_python(event)
    validator.validate(event)
    with pytest.raises(JsonSchemaValidationError):
        validator.validate({**event, "kind": "bogus"})


def test_export_module_does_not_import_solver_packages() -> None:
    source = (ROOT / "python" / "emengine" / "schema" / "export.py").read_text(encoding="utf-8")
    for banned in ("emerge", "gmsh", "openems", "nec2c", "palace", "CSXCAD"):
        assert not re.search(rf"^\s*(?:import|from)\s+{banned}\b", source, re.MULTILINE), banned
    assert not re.search(r"\b(?:eval|exec|__import__)\s*\(|importlib|ctypes", source)


# --------------------------------------------------------------------------- TypeScript


def test_typescript_check_passes_on_clean_tree() -> None:
    proc = _codegen("--check")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "typescript codegen: up to date" in proc.stdout
    assert {entry.name for entry in TS_DIR.iterdir()} == EXPECTED_TS_FILES


def test_typescript_generation_is_byte_identical(tmp_path: Path) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    for out_dir in (first, second):
        proc = _codegen("--out-dir", str(out_dir))
        assert proc.returncode == 0, proc.stdout + proc.stderr
    assert set(_read_dir(first)) == EXPECTED_TS_FILES
    assert _read_dir(first) == _read_dir(second)
    assert _read_dir(first) == _read_dir(TS_DIR)


def test_typescript_check_fails_on_stale_missing_and_unexpected(tmp_path: Path) -> None:
    copy = tmp_path / "copy"
    shutil.copytree(TS_DIR, copy)
    assert _codegen("--check", "--out-dir", str(copy)).returncode == 0

    models_ts = copy / "models.ts"
    models_ts.write_bytes(models_ts.read_bytes() + b"// drift\n")
    (copy / "methods.ts").unlink()
    (copy / "extra.ts").write_bytes(b"export {};\n")
    before = _read_dir(copy)
    proc = _codegen("--check", "--out-dir", str(copy))
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "stale: models.ts" in proc.stderr
    assert "missing: methods.ts" in proc.stderr
    assert "unexpected: extra.ts" in proc.stderr
    assert _read_dir(copy) == before, "--check must not write"


def test_typescript_check_fails_when_schema_input_changes(tmp_path: Path) -> None:
    json_copy = tmp_path / "json"
    shutil.copytree(JSON_DIR, json_copy)
    # RunSpec is declared only by runspec.schema.json, so this is drift, not a conflict.
    target = json_copy / "runspec.schema.json"
    schema = json.loads(target.read_bytes())
    schema["properties"]["extra_field"] = {"type": "string"}
    target.write_bytes(serialize.dumps(schema).encode("utf-8"))
    proc = _codegen("--check", "--json-dir", str(json_copy))
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert proc.stderr.splitlines()[0] == "stale: run_contract.ts"


def test_typescript_codegen_rejects_conflicting_definitions(tmp_path: Path) -> None:
    json_copy = tmp_path / "json"
    shutil.copytree(JSON_DIR, json_copy)
    target = json_copy / "wire.schema.json"
    schema = json.loads(target.read_bytes())
    schema["$defs"]["TopologicalRef"]["properties"]["only_in_wire"] = {"type": "string"}
    target.write_bytes(serialize.dumps(schema).encode("utf-8"))
    proc = _codegen("--check", "--json-dir", str(json_copy))
    assert proc.returncode not in (0, 1), proc.stdout + proc.stderr
    assert "TopologicalRef" in proc.stderr and "differs" in proc.stderr


def test_typescript_files_have_banner_lf_and_no_any() -> None:
    for name in sorted(EXPECTED_TS_FILES):
        data = (TS_DIR / name).read_bytes()
        text = data.decode("utf-8")
        assert b"\r" not in data, name
        assert not data.startswith(b"\xef\xbb\xbf"), name
        assert data.endswith(b"\n") and not data.endswith(b"\n\n"), name
        assert "GENERATED FILE - DO NOT EDIT." in text.split("*/", 2)[1], name
        assert not re.search(r"[ \t]+$", text, re.MULTILINE), name
        assert not re.search(r"\bany\b", _strip_comments_and_strings(text)), name


def test_only_the_freeform_module_payload_is_typed_unknown() -> None:
    # ModuleSaveParams.payload is dict[str, Any] in wire.py (validated per module by the
    # kernel); it is the only place where the generated types may fall back to unknown.
    hits: list[tuple[str, str]] = []
    for name in sorted(EXPECTED_TS_FILES):
        code = _strip_comments_and_strings((TS_DIR / name).read_text(encoding="utf-8"))
        hits.extend((name, line.strip()) for line in code.splitlines() if "unknown" in line)
    assert hits == [("wire.ts", "[k: string]: unknown;")]
    wire_ts = (TS_DIR / "wire.ts").read_text(encoding="utf-8")
    block = wire_ts.split("export interface ModuleSaveParams {", 1)[1].split("\n}", 1)[0]
    assert "payload: {\n    [k: string]: unknown;\n  };" in block


def test_typescript_declares_every_model_exactly_once() -> None:
    owner: dict[str, str] = {}
    for name in sorted(EXPECTED_TS_FILES - {"index.ts"}):
        for export_name in _ts_exports((TS_DIR / name).read_text(encoding="utf-8")):
            assert export_name not in owner, f"{export_name} in {owner.get(export_name)} and {name}"
            owner[export_name] = name

    model_classes = [
        name
        for name in models.__all__
        if isinstance(getattr(models, name), type)
        and issubclass(getattr(models, name), BaseModel)
        and name not in {"EMEngineModel", "GeometryNodeBase"}
    ]
    assert len(model_classes) >= 24
    for name in model_classes:
        assert owner.get(name) == "models.ts", name
    assert owner["Diagnostic"] == "errors.ts"
    assert owner["ErrorCode"] == "errors.ts"
    assert owner["RunEvent"] == "run_contract.ts"
    assert owner["RunSpec"] == "run_contract.ts"
    for name in PAYLOAD_NAMES:
        assert owner.get(name) == "wire.ts", name
    for name in wire.WIRE_TYPES:
        if name != "SolveEventParams":
            assert owner.get(name) == "wire.ts", name
    assert "SolveEventParams" not in owner

    index = (TS_DIR / "index.ts").read_text(encoding="utf-8")
    for module in ("errors", "models", "run_contract", "wire", "methods"):
        assert f'export * from "./{module}";' in index


def test_typescript_method_map_matches_the_registry() -> None:
    text = (TS_DIR / "methods.ts").read_text(encoding="utf-8")
    assert 'export const SCHEMA_VERSION = "1.0.1" as const;' in text

    method_block = text.split("export interface EMEngineMethodMap {", 1)[1].split("\n}", 1)[0]
    parsed = dict(
        (name, (params, result))
        for name, params, result in re.findall(
            r'^  "([^"]+)": \{ params: (\w+); result: (\w+) \};$', method_block, re.MULTILINE
        )
    )
    assert parsed == {
        name: (spec.params_name, spec.result_name) for name, spec in wire.METHODS.items()
    }
    assert len(parsed) == 14

    note_block = text.split("export interface EMEngineNotificationMap {", 1)[1].split("\n}", 1)[0]
    notes = dict(re.findall(r'^  "([^"]+)": \{ params: (\w+) \};$', note_block, re.MULTILINE))
    assert notes == {
        "emengine/solve/event": "RunEvent",
        "emengine/project/diagnostics": "ProjectDiagnosticsParams",
        "emengine/geometry/updated": "GeometryUpdatedParams",
    }
    assert set(notes) == set(wire.NOTIFICATION_NAMES)

    payload_block = text.split("export interface ResultsPayloadByQuery {", 1)[1].split("\n}", 1)[0]
    payloads = dict(re.findall(r'^  "(\w+)": (\w+);$', payload_block, re.MULTILINE))
    assert payloads == {q: m.__name__ for q, m in wire.RESULTS_PAYLOAD_MODELS.items()}

    names_block = text.split("export const EMENGINE_METHOD_NAMES = [", 1)[1].split("]", 1)[0]
    assert sorted(re.findall(r'"([^"]+)"', names_block)) == sorted(wire.METHOD_NAMES)


def test_typescript_error_codes_match_python() -> None:
    text = (TS_DIR / "errors.ts").read_text(encoding="utf-8")
    block = text.split("export const ERROR_CODES = {", 1)[1].split("} as const;", 1)[0]
    parsed = {name: int(value) for name, value in re.findall(r"^  (\w+): (-\d+),$", block, re.M)}
    assert parsed == {code.name: int(code) for code in errors.ErrorCode}
    assert len(parsed) == 16

    union = text.split("export type ErrorCode =", 1)[1].split(";", 1)[0]
    assert sorted(int(v) for v in re.findall(r"-\d+", union)) == list(range(-32016, -32000))

    wire_ts = (TS_DIR / "wire.ts").read_text(encoding="utf-8")
    block = wire_ts.split("export const PROTOCOL_ERROR_CODES = {", 1)[1].split("} as const;", 1)[0]
    parsed = {name: int(value) for name, value in re.findall(r"^  (\w+): (-\d+),$", block, re.M)}
    assert parsed == {code.name: int(code) for code in wire.ProtocolErrorCode}


def _tsc(*args: str) -> subprocess.CompletedProcess[str]:
    if not TSC.is_file():
        pytest.fail("node_modules/typescript is missing: run `npm ci` in the repository root")
    return _run([_node(), str(TSC), *args])


def test_generated_typescript_compiles_under_strict_tsc() -> None:
    proc = _tsc("--noEmit", "--strict", "-p", "tsconfig.codegen.json")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_method_map_is_usable_and_strictly_typed_by_a_client(tmp_path: Path) -> None:
    index = (TS_DIR / "index.ts").as_posix().removesuffix(".ts")
    consumer = tmp_path / "consumer.ts"
    consumer.write_text(
        "\n".join(
            [
                "import type {",
                "  EMEngineMethodMap, EMEngineMethodName, EMEngineNotificationMap,",
                "  ErrorCode, ResultsPayloadByQuery, RunEvent, SparamPayload,",
                f'}} from "{index}";',
                f'import {{ ERROR_CODES, EMENGINE_METHOD_NAMES }} from "{index}";',
                "import type {",
                "  ArtifactKind, DomainProfile, GeometryNode, ModuleName, ModulePayloadByName,",
                "  RunnerName, SlicePlane, SolverConfig, SolverEngine,",
                f'}} from "{index}";',
                "import {",
                "  ABSENT_ETAG, CAPABILITY_MATRIX, ENGINE_RUNNER, MESH_SETTING_STRING_VALUES, MODULE_FILES,",
                "  PRIMITIVE_PARAMS, PROTOCOL_ERROR_CONDITIONS, TRANSFORM_REQUIRED_FIELDS,",
                f'}} from "{index}";',
                "declare function request<M extends EMEngineMethodName>(",
                '  method: M, params: EMEngineMethodMap[M]["params"],',
                '): EMEngineMethodMap[M]["result"];',
                'const health = request("emengine/health", {});',
                "export const kernelOk: boolean = health.runtimes.kernel;",
                "export const code: ErrorCode = ERROR_CODES.SCHEMA_INVALID;",
                "export const first: EMEngineMethodName = EMENGINE_METHOD_NAMES[0];",
                'export type Sparam = ResultsPayloadByQuery["sparam"];',
                "export const same = (p: Sparam): SparamPayload => p;",
                'export const ev = (p: EMEngineNotificationMap["emengine/solve/event"]["params"])'
                ": RunEvent => p;",
                "// CD-054 and CD-062: the wire version, etags and the exported tables.",
                'export const kernelVersion: "1.0.1" = health.schema_version;',
                'const loaded = request("emengine/project/load", { project_dir: "p" });',
                "export const firstEtag: string | undefined = loaded.etags.parameters;",
                "export const stackupFile: string = MODULE_FILES.stackup;",
                'export const moduleName: ModuleName = "solver";',
                'export const solverRoot = (m: ModulePayloadByName["solver"]): SolverConfig => m;',
                'export const engine: SolverEngine = "nec2c";',
                "export const runner: RunnerName = ENGINE_RUNNER[engine];",
                'export const node = (n: GeometryNode): string => n.kind;',
                'export const plane: SlicePlane = "xy";',
                'export const profile: DomainProfile = "bio_sar";',
                'export const artifact: ArtifactKind = "sparam";',
                'export const nec2cPorts: readonly string[] = CAPABILITY_MATRIX.nec2c.port_kinds;',
                'export const boxKeys: readonly string[] = PRIMITIVE_PARAMS.box.required;',
                'export const absent: string = ABSENT_ETAG;',
                'export const notFound: -32602 = PROTOCOL_ERROR_CONDITIONS.run_not_found;',
                'export const rotateNeeds: readonly string[] = TRANSFORM_REQUIRED_FIELDS.rotate;',
                'export const coord: readonly string[] = MESH_SETTING_STRING_VALUES.coordinate_system;',
                "// @ts-expect-error palace is a runner name, not an engine",
                'export const badEngine: SolverEngine = "palace";',
                "// @ts-expect-error manifest is not a saveable module",
                'export const badModule: ModuleName = "manifest";',
                "// @ts-expect-error the health version is the literal 1.0.1",
                'export const oldVersion: "1.0.0" = health.schema_version;',
                "// @ts-expect-error unknown method name",
                'request("emengine/nope", {});',
                "// @ts-expect-error missing required params",
                'request("emengine/project/load", {});',
                "// @ts-expect-error -32017 is outside the closed error-code set",
                "export const bad: ErrorCode = -32017;",
                "// @ts-expect-error runtimes values are booleans",
                "export const wrong: string = health.runtimes.kernel;",
                "",
            ]
        ),
        encoding="utf-8",
    )
    proc = _tsc(
        "--noEmit",
        "--strict",
        "--target",
        "ES2022",
        "--module",
        "ESNext",
        "--moduleResolution",
        "Bundler",
        "--skipLibCheck",
        str(consumer),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


# --------------------------------------------------------------------------- 1R-13 reopen review


def _walk_schema(node: object, path: str = "$"):  # type: ignore[no-untyped-def]
    """Yield ``(path, dict)`` for every JSON object inside a schema document."""
    if isinstance(node, dict):
        yield path, node
        for key, value in node.items():
            yield from _walk_schema(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk_schema(value, f"{path}[{index}]")


def _is_schema_keyword_position(path: str) -> bool:
    """False when the object is a ``properties`` map or an annotation, not a schema."""
    last = path.rsplit(".", 1)[-1]
    return last not in ("properties", "$defs") and "x-emengine-" not in path


def _all_patterns() -> dict[str, set[str]]:
    """Every ``pattern`` of the 14 committed schema files -> the places that use it."""
    found: dict[str, set[str]] = {}
    for name in sorted(EXPECTED_JSON_FILES):
        document = json.loads((JSON_DIR / name).read_bytes())
        for path, node in _walk_schema(document):
            if _is_schema_keyword_position(path) and isinstance(node.get("pattern"), str):
                found.setdefault(node["pattern"], set()).add(f"{name}:{path}")
    return found


CD056_SAMPLE_POOL = [
    "", "0", "7", "-3", "01", "abc", "run_1", "a/b.json", "01_Geometry/stackup.json", "../x", "NUL",
    "0193a8b2-0000-7000-8000-000000000001", "0193A8B2-0000-7000-8000-000000000001",
    "0193a8b2-0000-4000-8000-000000000001", "0123456789abcdef" * 4, "0123456789ABCDEF" * 4,
    "2026-12-14T00:00:00Z", "2026-12-14T00:00:00", "2026-12-14T06:00:00.5+06:00", "/a/0/b", "/a~2",
    "a~1", "My Project", " lead", "trail ", "a:b", "threads", "auto", "gpu 0", "x" * 129,
]


def test_cd056_every_exported_pattern_is_anchored_and_refuses_a_trailing_newline() -> None:
    patterns = _all_patterns()
    assert {
        models.PROJECT_REL_PATH_JSON_PATTERN, models.RUN_ID_JSON_PATTERN, models.SHA256_HEX_JSON_PATTERN,
        models.UUID7_JSON_PATTERN, models.RFC3339_JSON_PATTERN, models.INT_KEY_JSON_PATTERN,
        models.FACE_ID_JSON_PATTERN, models.PROJECT_NAME_JSON_PATTERN, errors.JSON_POINTER_JSON_PATTERN,
        run_contract.HARDWARE_TOKEN_JSON_PATTERN,
    } <= set(patterns)
    for pattern, places in patterns.items():
        assert pattern.startswith("^") and pattern.endswith("$(?!\\n)"), (pattern, sorted(places)[:2])
        compiled = re.compile(pattern)
        for sample in CD056_SAMPLE_POOL:
            if compiled.search(sample) is not None:
                assert compiled.search(sample + "\n") is None or pattern == errors.JSON_POINTER_JSON_PATTERN, (
                    pattern, sample)
    # A JSON Pointer token may hold a newline (RFC 6901), so "/a\n" is itself a pointer;
    # a bare trailing newline after a non-pointer is still refused.
    assert re.search(errors.JSON_POINTER_JSON_PATTERN, "a\n") is None


def test_cd056_every_exported_pattern_gives_the_same_verdict_in_ecma_262() -> None:
    """Python ``re`` (jsonschema) and ECMA-262 (a TypeScript-side validator) must agree."""
    patterns = sorted(_all_patterns())
    samples = CD056_SAMPLE_POOL + [sample + "\n" for sample in CD056_SAMPLE_POOL]
    script = (
        "const [patterns, samples] = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
        "process.stdout.write(JSON.stringify(patterns.map((p) => {"
        " const re = new RegExp(p, 'u'); return samples.map((s) => re.test(s)); })));"
    )
    proc = subprocess.run([_node(), "-e", script], input=json.dumps([patterns, samples]),
                          capture_output=True, text=True, encoding="utf-8", check=True)
    ecma = json.loads(proc.stdout)
    for pattern, ecma_row in zip(patterns, ecma, strict=True):
        python_row = [re.search(pattern, sample) is not None for sample in samples]
        assert python_row == ecma_row, (pattern, [s for s, a, b in zip(samples, python_row, ecma_row) if a != b])
        assert any(python_row), f"no sample exercises {pattern}"


def test_cd056_ids_timestamps_and_paths_carry_their_pattern_in_every_schema() -> None:
    project_path_names = {"file_rel_path", "stackup_ref"} | {
        name for name, kind in wire.PATH_FIELD_KINDS.items() if kind == "project"}
    counts = {"uuid7": 0, "date-time": 0, "path": 0, "sha": 0}
    for name in sorted(EXPECTED_JSON_FILES):
        document = json.loads((JSON_DIR / name).read_bytes())
        for path, node in _walk_schema(document):
            if not _is_schema_keyword_position(path):
                continue
            if node.get("format") == "uuid7":
                assert node.get("pattern") == models.UUID7_JSON_PATTERN, f"{name}:{path}"
                counts["uuid7"] += 1
            if node.get("format") == "date-time":
                assert node.get("pattern") == models.RFC3339_JSON_PATTERN, f"{name}:{path}"
                counts["date-time"] += 1
            for prop_name, prop in (node.get("properties") or {}).items():
                branches = [prop] + list(prop.get("anyOf", []))
                strings = [b for b in branches if b.get("type") == "string"]
                if prop_name in project_path_names:
                    assert strings, f"{name}:{path}.{prop_name}"
                    for branch in strings:
                        assert branch.get("pattern") == models.PROJECT_REL_PATH_JSON_PATTERN, (
                            f"{name}:{path}.{prop_name}")
                    counts["path"] += 1
                # ``PackageManifest.sha256`` is a free string in master plan 5.2 and is not covered.
                is_package = name == "package_manifest.schema.json" or "PackageManifest" in path
                if prop_name in ("etag", "expected_etag", "sha256") and not is_package:
                    for branch in strings:
                        assert branch.get("pattern") == models.SHA256_HEX_JSON_PATTERN, f"{name}:{path}.{prop_name}"
                    counts["sha"] += 1
                if prop_name == "json_pointer":
                    assert prop.get("pattern") == errors.JSON_POINTER_JSON_PATTERN, f"{name}:{path}"
    assert counts["uuid7"] >= 20 and counts["date-time"] >= 7 and counts["path"] >= 12 and counts["sha"] >= 3
    # CD-047: the field CD-042 names is in the list.
    geometry = json.loads((JSON_DIR / "geometry.schema.json").read_bytes())
    stackup_ref = geometry["$defs"]["ImportEdaNode"]["properties"]["stackup_ref"]
    assert {"type": "string", "pattern": models.PROJECT_REL_PATH_JSON_PATTERN} in stackup_ref["anyOf"]


def test_cd062_wire_bundle_exports_the_module_table_and_constants() -> None:
    bundle = json.loads((JSON_DIR / "wire.schema.json").read_bytes())
    assert bundle == generate_schemas()["wire.schema.json"]
    modules = bundle["x-emengine-modules"]
    assert modules == {
        name: {"file": wire.MODULE_FILES[name], "type": wire.MODULE_MODELS[name].__name__}
        for name in wire.MODULE_MODELS}
    assert len(modules) == 7 and all(entry["type"] in bundle["$defs"] for entry in modules.values())
    constants = bundle["x-emengine-constants"]
    assert constants == serialize.to_canonical_data(dict(wire.WIRE_CONSTANTS))
    assert constants["ABSENT_ETAG"] == wire.ABSENT_ETAG
    assert set(constants["CAPABILITY_MATRIX"]) == set(run_contract.ENGINE_RUNNER)
    assert sorted(k for k in bundle if k.startswith("x-emengine-")) == [
        "x-emengine-constants", "x-emengine-methods", "x-emengine-modules", "x-emengine-notifications",
        "x-emengine-protocol-error-codes", "x-emengine-results-payloads", "x-emengine-schema-version"]


def test_cd062_typescript_carries_the_tables_and_named_aliases() -> None:
    text = (TS_DIR / "methods.ts").read_text(encoding="utf-8")
    module_block = text.split("export interface ModulePayloadByName {", 1)[1].split("\n}", 1)[0]
    assert dict(re.findall(r'^  "(\w+)": (\w+);$', module_block, re.MULTILINE)) == {
        name: model.__name__ for name, model in wire.MODULE_MODELS.items()}
    files_block = text.split("export const MODULE_FILES = {", 1)[1].split("} as const;", 1)[0]
    assert dict(re.findall(r'^  "(\w+)": "([^"]+)",$', files_block, re.MULTILINE)) == dict(wire.MODULE_FILES)
    expected = serialize.to_canonical_data(dict(wire.WIRE_CONSTANTS))
    for name, value in expected.items():
        head = f"export const {name} = "
        assert text.count(head) == 1, name
        body = text.split(head, 1)[1].split(" as const;", 1)[0]
        assert json.loads(body) == value, name
    exports = set(_ts_exports(text))
    assert {"ModuleName", "GeometryNode", "SolverEngine", "DomainProfile", "SlicePlane", "ArtifactKind",
            "RunnerName", "FaceMap", "ModulePayloadByName", "MODULE_FILES", *expected} <= exports
    # An alias is an indexed access into a generated interface, never a retyped union.
    for alias in ("GeometryNode", "SolverEngine", "DomainProfile", "SlicePlane", "ArtifactKind", "RunnerName", "FaceMap"):
        (line,) = re.findall(rf"^export type {alias} = (.+);$", text, re.MULTILINE)
        assert re.fullmatch(r'NonNullable<\w+\["\w+"\]>(\[number\])?', line), line


def test_documented_rules_reach_the_generated_schema_descriptions() -> None:
    """Rules that have no validator (deferred kinds, conventions) must reach the generated files."""
    def description(file_name: str, type_name: str) -> str:
        document = json.loads((JSON_DIR / file_name).read_bytes())
        node = document if document.get("title") == type_name else document["$defs"][type_name]
        return " ".join(node["description"].split())

    expectations = {
        ("geometry.schema.json", "TransformNode"): [
            "world origin", "right-hand rule", "in degrees", "UNSUPPORTED_FEATURE", "CD-048", "CD-049"],
        ("setup.schema.json", "BoundarySpec"): ["impedance", "periodic", "UNSUPPORTED_FEATURE", "CD-050"],
        ("setup.schema.json", "ProbeSpec"): ["position_si", "bbox_si", "CD-052"],
        ("setup.schema.json", "PortSpec"): ["plane_wave", "outer domain", "CD-052"],
        ("materials.schema.json", "MaterialSpec"): [
            "eps_infinity", "static ionic conductivity", "1 / (sigma_s_m * t)", "CD-031", "CD-051"],
        ("solver.schema.json", "SolverConfig"): ["CAPABILITY_MATRIX", "eigenmode", "CD-053"],
        ("parameters.schema.json", "ParameterEntry"): ["PARAM_SYNTAX", "12 decimals", "CD-057", "CD-059"],
        ("metadata.schema.json", "RunMetadata"): ["last fatal", "CD-057", "CD-061"],
        ("event.schema.json", "StageEvent"): ["progress update", "no ``failed`` status", "CD-061"],
        ("wire.schema.json", "HealthResult"): ["wire version", "Palace", "CD-054", "CD-061"],
        ("wire.schema.json", "ProjectLoadResult"): ["etag", "CD-054"],
        ("wire.schema.json", "ModuleSaveParams"): ["do not check", "ABSENT_ETAG", "WRITE_CONFLICT"],
        ("wire.schema.json", "ModuleSaveResult"): ["ABSENT_ETAG", "CD-060"],
        ("wire.schema.json", "SolveCancelResult"): ["not an error", "CD-060"],
        ("wire.schema.json", "RunsListResult"): ["finished runs only", "CD-061"],
        ("wire.schema.json", "ProjectDiagnosticsParams"): ["complete current set", "CD-060"],
        ("wire.schema.json", "ResultsLoadParams"): ["e_mag", "CD-064"],
        ("wire.schema.json", "RadiationPayload"): ["finite", "-40", "CD-065"],
        ("wire.schema.json", "FieldSlicePayload"): ["i + nx*j", "CD-041"],
        ("errors.schema.json", "Diagnostic"): ["empty ``diagnostics`` list", "solver.json", "CD-060"],
    }
    for (file_name, type_name), phrases in expectations.items():
        text = description(file_name, type_name)
        for phrase in phrases:
            assert phrase in text, (file_name, type_name, phrase)
    # The same text travels to TypeScript as doc comments.
    ts = " ".join((TS_DIR / "wire.ts").read_text(encoding="utf-8").replace(" * ", " ").split())
    assert "ABSENT_ETAG" in ts and "complete current set" in ts
