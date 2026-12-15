"""Deterministic JSON Schema export for the EMEngine contract (task 1R-06, CD-039).

Step 1 of the one schema pipeline::

    python -m emengine.schema.export            # write generated/json/*.schema.json
    python -m emengine.schema.export --check    # drift check, exit 1 when stale
    node scripts/codegen_ts.mjs                 # step 2: TypeScript from these files

Files (draft 2020-12, self-contained, only ``#/$defs/`` references):

* one file per project module root, the package manifest and ``Diagnostic``;
* ``wire.schema.json``: a ``$defs`` bundle of every wire type plus the method,
  notification, results-payload and protocol-error-code registries as
  ``x-emengine-*`` annotation keys;
* ``event``/``metadata``/``runspec``: produced by ``run_contract`` and written
  byte-for-byte as that module renders them, so they keep one source.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

from pydantic import BaseModel, TypeAdapter

from emengine.schema import errors, models, run_contract, serialize, wire

__all__ = [
    "BANNER",
    "ROOT_MODELS",
    "WIRE_SCHEMA_FILE",
    "check_schemas",
    "generate_schemas",
    "main",
    "render_schemas",
    "write_schemas",
]

BANNER: Final[str] = (
    "GENERATED FILE - DO NOT EDIT. Regenerate with: python -m emengine.schema.export"
)
WIRE_SCHEMA_FILE: Final[str] = "wire.schema.json"
ERRORS_SCHEMA_FILE: Final[str] = "errors.schema.json"
_WIRE_TITLE: Final[str] = "EMEngineWire"
_REF_TEMPLATE: Final[str] = "#/$defs/{model}"
# SolveEventParams is run_contract.RunEvent, already exported as event.schema.json.
_RUN_EVENT_ALIAS: Final[str] = "SolveEventParams"
_RUN_EVENT_TITLE: Final[str] = "RunEvent"

ROOT_MODELS: Final[dict[str, type[BaseModel]]] = {
    "manifest.schema.json": models.ProjectManifest,
    "parameters.schema.json": models.ParameterTable,
    "geometry.schema.json": models.GeometryDAG,
    "stackup.schema.json": models.StackupSpec,
    "materials.schema.json": models.MaterialLibrary,
    "setup.schema.json": models.ExcitationBoundarySetup,
    "solver.schema.json": models.SolverConfig,
    "post.schema.json": models.PostProcessConfig,
    "package_manifest.schema.json": models.PackageManifest,
    ERRORS_SCHEMA_FILE: errors.Diagnostic,
}


def _annotate(schema: dict[str, Any], title: str) -> dict[str, Any]:
    """Add the dialect, title, schema version and do-not-edit banner to a root schema."""
    schema["$schema"] = run_contract.JSON_SCHEMA_DIALECT
    schema["$comment"] = BANNER
    schema["title"] = title
    schema["x-emengine-schema-version"] = models.SCHEMA_VERSION
    schema.setdefault("$defs", {})
    return schema


def _add_definition(defs: dict[str, Any], name: str, schema: dict[str, Any]) -> None:
    """Add one definition; the same name with different content is an error."""
    if name in defs and defs[name] != schema:
        raise ValueError(f"conflicting JSON Schema definitions for {name!r}")
    defs[name] = schema


def _root_model_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Return the annotated root schema of one domain model."""
    schema = model.model_json_schema(mode="validation", ref_template=_REF_TEMPLATE)
    return _annotate(schema, model.__name__)


def _wire_schema() -> dict[str, Any]:
    """Return the wire ``$defs`` bundle with the method registry annotations."""
    defs: dict[str, Any] = {}
    for name in sorted(wire.WIRE_TYPES):
        if name == _RUN_EVENT_ALIAS:
            continue
        schema = TypeAdapter(wire.WIRE_TYPES[name]).json_schema(
            mode="validation", ref_template=_REF_TEMPLATE
        )
        nested = schema.pop("$defs", {})
        for nested_name in sorted(nested):
            _add_definition(defs, nested_name, nested[nested_name])
        _add_definition(defs, name, schema)

    methods = {
        name: {"params": spec.params_name, "result": spec.result_name}
        for name, spec in wire.METHODS.items()
    }
    # ``schema`` names the generated file that defines the params type. The
    # files carry no ``$id`` and no ``$ref`` between them, so this is the only
    # statement of where ``RunEvent`` lives (CD-062).
    notifications = {
        name: {
            "params": _RUN_EVENT_TITLE,
            "schema": run_contract.EVENT_SCHEMA_FILE,
        }
        if spec.params_name == _RUN_EVENT_ALIAS
        else {"params": spec.params_name, "schema": WIRE_SCHEMA_FILE}
        for name, spec in wire.NOTIFICATIONS.items()
    }
    modules = {
        name: {"file": wire.MODULE_FILES[name], "type": wire.MODULE_MODELS[name].__name__}
        for name in wire.MODULE_MODELS
    }
    payloads = {query: model.__name__ for query, model in wire.RESULTS_PAYLOAD_MODELS.items()}
    referenced = {entry[key] for entry in methods.values() for key in ("params", "result")}
    referenced |= {entry["params"] for entry in notifications.values()} - {_RUN_EVENT_TITLE}
    referenced |= set(payloads.values())
    referenced |= {entry["type"] for entry in modules.values()}
    missing = sorted(referenced - defs.keys())
    if missing:
        raise ValueError(f"method registry names types missing from $defs: {missing}")

    schema = _annotate({"$defs": defs}, _WIRE_TITLE)
    schema["x-emengine-methods"] = methods
    schema["x-emengine-notifications"] = notifications
    schema["x-emengine-results-payloads"] = payloads
    schema["x-emengine-modules"] = modules
    schema["x-emengine-constants"] = serialize.to_canonical_data(dict(wire.WIRE_CONSTANTS))
    schema["x-emengine-protocol-error-codes"] = {
        code.name: int(code) for code in wire.ProtocolErrorCode
    }
    return schema


def generate_schemas() -> dict[str, dict[str, Any]]:
    """Return every generated schema document keyed by file name (14 files)."""
    result: dict[str, dict[str, Any]] = {
        filename: _root_model_schema(model) for filename, model in ROOT_MODELS.items()
    }
    result[ERRORS_SCHEMA_FILE]["x-emengine-error-codes"] = {
        code.name: int(code) for code in errors.ErrorCode
    }
    result[WIRE_SCHEMA_FILE] = _wire_schema()
    for filename, schema in run_contract.generate_run_contract_schemas().items():
        if filename in result:
            raise ValueError(f"duplicate schema file name {filename!r}")
        result[filename] = schema
    return {filename: result[filename] for filename in sorted(result)}


def render_schemas() -> dict[str, bytes]:
    """Render every schema as canonical UTF-8 bytes (sorted keys, LF, trailing newline)."""
    run_contract_files = set(run_contract.RUN_CONTRACT_SCHEMA_FILES)
    rendered: dict[str, bytes] = {}
    for filename, schema in generate_schemas().items():
        if filename in run_contract_files:
            text = run_contract.render_schema_json(schema)
        else:
            text = serialize.dumps(schema)
        rendered[filename] = text.encode("utf-8")
    return rendered


def _resolve_dir(out_dir: Path | None) -> Path:
    return run_contract.GENERATED_JSON_DIR if out_dir is None else Path(out_dir)


def write_schemas(out_dir: Path | None = None) -> list[Path]:
    """Atomically write every schema file as bytes; return the written paths."""
    target_dir = _resolve_dir(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for filename, payload in render_schemas().items():
        dest_path = target_dir / filename
        fd, tmp_name = tempfile.mkstemp(prefix=f".{filename}.", suffix=".tmp", dir=target_dir)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
            os.replace(tmp_name, dest_path)
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        written.append(dest_path)
    return written


def check_schemas(out_dir: Path | None = None) -> list[str]:
    """Return sorted ``missing:``/``stale:``/``unexpected:`` problems; writes nothing."""
    target_dir = _resolve_dir(out_dir)
    expected = render_schemas()
    existing = {entry.name: entry for entry in target_dir.iterdir()} if target_dir.is_dir() else {}
    problems: list[str] = []
    for filename, payload in expected.items():
        entry = existing.get(filename)
        if entry is None:
            problems.append(f"missing: {filename}")
        elif not entry.is_file() or entry.read_bytes() != payload:
            problems.append(f"stale: {filename}")
    problems.extend(f"unexpected: {name}" for name in existing.keys() - expected.keys())
    return sorted(problems)


def main(argv: Sequence[str] | None = None) -> int:
    """Command line entry point: write the schema files, or verify them with ``--check``."""
    parser = argparse.ArgumentParser(
        prog="python -m emengine.schema.export",
        description="Export the EMEngine JSON Schema files (draft 2020-12).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing; exit 1 and list stale, missing or unexpected files",
    )
    parser.add_argument("--out-dir", type=Path, default=None, help="output directory")
    args = parser.parse_args(argv)
    if args.check:
        problems = check_schemas(args.out_dir)
        if problems:
            for problem in problems:
                print(problem, file=sys.stderr)
            print(
                'schema export: out of date; run "python -m emengine.schema.export"',
                file=sys.stderr,
            )
            return 1
        print("schema export: up to date")
        return 0
    for path in write_schemas(args.out_dir):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
