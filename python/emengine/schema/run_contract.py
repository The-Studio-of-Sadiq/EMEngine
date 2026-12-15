"""Process 2 -> Process 3 subprocess run contract and JSON Schema generation (v1.0.1)."""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, Final, Literal, Optional, Union

from pydantic import (
    ConfigDict,
    Field,
    TypeAdapter,
    field_validator,
    model_validator,
)

from emengine.schema import serialize
from emengine.schema.errors import ErrorCode
from emengine.schema.models import (
    MAX_SAFE_INTEGER,
    PROJECT_REL_PATH_JSON_PATTERN,
    SCHEMA_VERSION,
    EMEngineModel,
    ProjectRelPath,
    RunId,
    RunMetadata,
    SchemaVersion,
    Sha256Hex,
    SolverConfig,
    Timestamp,
    _require_kind_in_json_schema,
)

RUN_CONTRACT_VERSION: Final[str] = SCHEMA_VERSION

RUN_SPEC_FILENAME: Final[str] = "run_spec.json"
EVENTS_FILENAME: Final[str] = "progress.jsonl"
RAW_LOG_FILENAME: Final[str] = "solver_raw.log"
METADATA_FILENAME: Final[str] = "metadata.json"
INPUT_SNAPSHOT_DIRNAME: Final[str] = "input_snapshot"
OUTPUT_DIRNAME: Final[str] = "outputs"

# ``RunId`` lives in ``models`` (``RunMetadata.run_id`` uses it) and is re-exported
# here, where CD-024 defines it.

# ECMA-262 / Python ``re`` compatible mirror of the ``ProjectRelPath`` validator, so
# that shims validating with JSON Schema alone reject the same unsafe paths: no
# leading "~" or "/", no backslash, ":" or control character, no empty segment,
# no segment ending in "." or " " (so no "." or ".."), and no Windows device
# name. One pattern, defined next to the validator (CD-042).
RUN_REL_PATH_JSON_PATTERN: Final[str] = PROJECT_REL_PATH_JSON_PATTERN

# Every path in the run contract is relative to the run directory
# ``runs/<run_id>/`` (the shim only receives ``--run-dir``); see CD-025.
RunRelPath = Annotated[
    ProjectRelPath,
    Field(json_schema_extra={"pattern": RUN_REL_PATH_JSON_PATTERN}),
]

RunnerName = Literal["emerge", "openems", "nec2c", "palace", "gmsh"]
SolverEngine = Literal["emerge", "openems", "nec2c", "palace_local", "palace_ssh"]

ENGINE_RUNNER: Final[dict[str, str]] = {
    "emerge": "emerge",
    "openems": "openems",
    "nec2c": "nec2c",
    "palace_local": "palace",
    "palace_ssh": "palace",
}

ArtifactKind = Literal[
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
]

ALLOWED_HARDWARE_KEYS: Final[frozenset[str]] = frozenset(
    {"threads", "gpu_backend", "ssh_profile_id"}
)

# String hardware values in a run spec are opaque tokens (e.g. "auto", "cuda", a
# user-local SSH profile id). The token alphabet excludes ".", "@", ":", "/" and
# whitespace, so "user@host", FQDNs, IP addresses and URLs cannot be embedded.
HARDWARE_TOKEN_JSON_PATTERN: Final[str] = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$(?!\n)"
_HARDWARE_TOKEN_EXACT_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}"
)

class RunPaths(EMEngineModel):
    """Run-directory-relative paths passed to a runner shim in ``run_spec.json``."""

    input_snapshot_dir: RunRelPath = INPUT_SNAPSHOT_DIRNAME
    events_file: RunRelPath = EVENTS_FILENAME
    raw_log_file: RunRelPath = RAW_LOG_FILENAME
    metadata_file: RunRelPath = METADATA_FILENAME
    output_dir: RunRelPath = OUTPUT_DIRNAME


class ExpectedArtifact(EMEngineModel):
    """Artifact expected to be produced by a runner shim in ``outputs/``."""

    kind: ArtifactKind
    rel_path: RunRelPath
    required: bool = True


def _add_run_spec_invariants_to_json_schema(schema: dict[str, Any]) -> None:
    """Mirror the ``RunSpec`` cross-field validators in the generated JSON Schema."""
    hardware_rule: dict[str, Any] = {
        "propertyNames": {"enum": sorted(ALLOWED_HARDWARE_KEYS)},
        "properties": {"threads": {"type": "integer", "minimum": 0}},
        "additionalProperties": {
            "anyOf": [
                {"type": "integer"},
                {"type": "null"},
                {"type": "string", "pattern": HARDWARE_TOKEN_JSON_PATTERN},
            ]
        },
    }
    all_of: list[dict[str, Any]] = [
        {"properties": {"solver": {"properties": {"hardware": hardware_rule}}}}
    ]
    for engine in sorted(ENGINE_RUNNER):
        all_of.append(
            {
                "if": {
                    "properties": {"engine": {"const": engine}},
                    "required": ["engine"],
                },
                "then": {
                    "properties": {
                        "runner": {"enum": sorted({ENGINE_RUNNER[engine], "gmsh"})},
                        "solver": {"properties": {"engine": {"const": engine}}},
                    }
                },
            }
        )
    schema["allOf"] = all_of


class RunSpec(EMEngineModel):
    """Self-contained execution specification written to ``runs/<run_id>/run_spec.json``."""

    model_config = ConfigDict(json_schema_extra=_add_run_spec_invariants_to_json_schema)

    schema_version: SchemaVersion = SCHEMA_VERSION
    run_id: RunId
    runner: RunnerName
    engine: SolverEngine
    solver: SolverConfig
    paths: RunPaths = Field(default_factory=RunPaths)
    expected_artifacts: list[ExpectedArtifact] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_run_spec_invariants(self) -> RunSpec:
        if self.solver.engine != self.engine:
            raise ValueError(
                f"RunSpec engine {self.engine!r} does not match solver.engine {self.solver.engine!r}"
            )
        expected_runner = ENGINE_RUNNER[self.engine]
        if self.runner not in (expected_runner, "gmsh"):
            raise ValueError(
                f"Runner {self.runner!r} is incompatible with engine {self.engine!r}; "
                f"expected {expected_runner!r} or 'gmsh'"
            )
        disallowed_keys = sorted(set(self.solver.hardware.keys()) - ALLOWED_HARDWARE_KEYS)
        if disallowed_keys:
            raise ValueError(
                f"Disallowed solver.hardware key(s) {disallowed_keys!r}; "
                f"only {sorted(ALLOWED_HARDWARE_KEYS)!r} are permitted in run_spec.json"
            )
        if "threads" in self.solver.hardware:
            threads = self.solver.hardware["threads"]
            if isinstance(threads, bool) or not isinstance(threads, int) or threads < 0:
                raise ValueError(
                    "solver.hardware['threads'] must be a non-negative integer in "
                    f"run_spec.json, got {threads!r}"
                )
        for key in sorted(self.solver.hardware):
            value = self.solver.hardware[key]
            if isinstance(value, str) and (
                _HARDWARE_TOKEN_EXACT_PATTERN.fullmatch(value) is None
            ):
                raise ValueError(
                    f"solver.hardware[{key!r}] must be an opaque token matching "
                    f"{HARDWARE_TOKEN_JSON_PATTERN}; hostnames, user@host targets and "
                    "credentials are not permitted in run_spec.json"
                )
        return self


class RunEventBase(EMEngineModel):
    """Common envelope fields shared by all ``progress.jsonl`` event records.

    Stream rules (CD-061): ``seq`` starts at 0 and increases by exactly 1 per
    event of a run; exactly one ``complete`` event ends the stream and nothing
    follows it. A runner may write any valid JSON line (key order and number
    text are free, except that ``seq`` is validated in strict mode and must be
    an integer literal: ``1.0`` is refused although the JSON Schema accepts it,
    CD-064); a reader ends a record at LF only (CD-058), so U+2028 inside a
    runner's line does not split it. The kernel validates each line and forwards the canonical
    one-line form of ``dump_event_line``, in which every float is rounded to
    12 decimals (so CD-030 applies to ``metric.value``). When a runner ends
    without a ``complete`` event (crash, kill, cancel), the kernel appends the
    fatal ``error`` event and the ``complete`` event to the same file with the
    next ``seq`` values. Integers stay within ``MAX_SAFE_INTEGER`` (CD-058).
    """

    model_config = ConfigDict(json_schema_extra=_require_kind_in_json_schema)

    schema_version: SchemaVersion = SCHEMA_VERSION
    run_id: RunId
    seq: int = Field(ge=0, le=MAX_SAFE_INTEGER, strict=True)
    timestamp: Timestamp


class StageEvent(RunEventBase):
    """Execution lifecycle stage transition event.

    A repeated ``started`` for the same ``stage`` is a progress update, not a
    second start. There is no ``failed`` status: a stage that has no
    ``completed`` event before the terminal ``complete`` event did not finish
    (CD-061).
    """

    kind: Literal["stage"] = "stage"
    stage: str = Field(min_length=1)
    status: Literal["started", "completed"]
    message: str = ""
    progress: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class MetricEvent(RunEventBase):
    """Scalar solver or mesher telemetry metric event."""

    kind: Literal["metric"] = "metric"
    name: str = Field(min_length=1)
    value: float
    unit: str = ""
    step: Optional[int] = Field(default=None, ge=0, le=MAX_SAFE_INTEGER)


class ArtifactEvent(RunEventBase):
    """Artifact creation notification event with run-relative path and optional digest."""

    kind: Literal["artifact"] = "artifact"
    artifact_kind: ArtifactKind
    rel_path: RunRelPath
    sha256: Optional[Sha256Hex] = None
    size_bytes: Optional[int] = Field(default=None, ge=0, le=MAX_SAFE_INTEGER)


class CompleteEvent(RunEventBase):
    """Terminal run completion status and resource summary event."""

    kind: Literal["complete"] = "complete"
    status: Literal["completed", "failed", "cancelled", "oom_killed"]
    exit_code: int
    wall_time_s: float = Field(ge=0.0)
    peak_rss_mb: Optional[float] = Field(default=None, ge=0.0)


class ErrorEvent(RunEventBase):
    """Structured error event carrying a frozen EMEngine error code."""

    kind: Literal["error"] = "error"
    code: ErrorCode
    message: str = Field(min_length=1)
    fatal: bool = True
    entity_ids: list[str] = Field(default_factory=list)
    details: dict[str, Union[str, int, float, bool, None]] = Field(default_factory=dict)

    @field_validator("code", mode="before")
    @classmethod
    def _validate_code(cls, value: object) -> ErrorCode:
        """Accept only ``ErrorCode`` members or exact ``int`` codes (no bool/str/float)."""
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(
                f"code must be an integer or ErrorCode member, got {type(value).__name__}"
            )
        return ErrorCode(value)


RunEvent = Annotated[
    Union[StageEvent, MetricEvent, ArtifactEvent, CompleteEvent, ErrorEvent],
    Field(discriminator="kind"),
]

RUN_EVENT_ADAPTER: Final[TypeAdapter[Any]] = TypeAdapter(RunEvent)

EVENT_KINDS: Final[tuple[str, ...]] = (
    "stage",
    "metric",
    "artifact",
    "complete",
    "error",
)


def parse_event_line(line: str) -> RunEvent:
    """Validate and parse a single JSON-lines event string into a concrete ``RunEvent``."""
    if not isinstance(line, str) or line.strip() == "":
        raise ValueError("Event line must be a non-empty JSON string")
    return RUN_EVENT_ADAPTER.validate_json(line)


def dump_event_line(event: RunEvent) -> str:
    """Serialize a ``RunEvent`` as a compact deterministic single-line JSON string.

    The line holds no character that a line splitter reads as a line end:
    U+0085, U+2028 and U+2029 are written as escapes (CD-058).
    """
    return serialize.dumps_line(event)


GENERATED_JSON_DIR: Final[Path] = Path(__file__).resolve().parent / "generated" / "json"

EVENT_SCHEMA_FILE: Final[str] = "event.schema.json"
METADATA_SCHEMA_FILE: Final[str] = "metadata.schema.json"
RUN_SPEC_SCHEMA_FILE: Final[str] = "runspec.schema.json"
RUN_CONTRACT_SCHEMA_FILES: Final[tuple[str, ...]] = (
    EVENT_SCHEMA_FILE,
    METADATA_SCHEMA_FILE,
    RUN_SPEC_SCHEMA_FILE,
)

JSON_SCHEMA_DIALECT: Final[str] = "https://json-schema.org/draft/2020-12/schema"


def _finalize_schema(schema: dict[str, Any], title: str) -> dict[str, Any]:
    """Attach standard Draft 2020-12 dialect, title, and schema-version metadata."""
    schema["$schema"] = JSON_SCHEMA_DIALECT
    schema["title"] = title
    schema["x-emengine-schema-version"] = RUN_CONTRACT_VERSION
    return schema


def generate_run_contract_schemas() -> dict[str, dict[str, Any]]:
    """Generate fresh Draft 2020-12 JSON Schema mappings for all three run-contract files."""
    return {
        RUN_SPEC_SCHEMA_FILE: _finalize_schema(
            RunSpec.model_json_schema(mode="validation"),
            "RunSpec",
        ),
        EVENT_SCHEMA_FILE: _finalize_schema(
            RUN_EVENT_ADAPTER.json_schema(mode="validation"),
            "RunEvent",
        ),
        METADATA_SCHEMA_FILE: _finalize_schema(
            RunMetadata.model_json_schema(mode="validation"),
            "RunMetadata",
        ),
    }


def render_schema_json(schema: Mapping[str, Any]) -> str:
    """Render a JSON Schema mapping to deterministic sorted JSON with a trailing LF."""
    return serialize.dumps(schema)


def write_run_contract_schemas(out_dir: Optional[Path] = None) -> list[Path]:
    """Atomically write the three generated JSON Schema files as UTF-8 LF bytes."""
    target_dir = GENERATED_JSON_DIR if out_dir is None else Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    schemas = generate_run_contract_schemas()
    written: list[Path] = []
    for filename in sorted(schemas):
        dest_path = target_dir / filename
        payload = render_schema_json(schemas[filename]).encode("utf-8")
        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=target_dir,
                prefix=f".{filename}.",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
                tmp_file.write(payload)
                tmp_file.flush()
            os.replace(tmp_path, dest_path)
            tmp_path = None
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
        written.append(dest_path)
    return written


def check_run_contract_schemas(out_dir: Optional[Path] = None) -> list[str]:
    """Return sorted schema filenames that are missing or out of date on disk."""
    target_dir = GENERATED_JSON_DIR if out_dir is None else Path(out_dir)
    schemas = generate_run_contract_schemas()
    stale: list[str] = []
    for filename in sorted(schemas):
        dest_path = target_dir / filename
        expected_bytes = render_schema_json(schemas[filename]).encode("utf-8")
        if not dest_path.is_file() or dest_path.read_bytes() != expected_bytes:
            stale.append(filename)
    return stale


__all__ = [
    "RUN_CONTRACT_VERSION",
    "RUN_SPEC_FILENAME",
    "EVENTS_FILENAME",
    "RAW_LOG_FILENAME",
    "METADATA_FILENAME",
    "INPUT_SNAPSHOT_DIRNAME",
    "OUTPUT_DIRNAME",
    "RunId",
    "RUN_REL_PATH_JSON_PATTERN",
    "RunRelPath",
    "RunnerName",
    "SolverEngine",
    "ENGINE_RUNNER",
    "ArtifactKind",
    "ALLOWED_HARDWARE_KEYS",
    "HARDWARE_TOKEN_JSON_PATTERN",
    "ErrorCode",
    "RunPaths",
    "ExpectedArtifact",
    "RunSpec",
    "RunMetadata",
    "RunEventBase",
    "StageEvent",
    "MetricEvent",
    "ArtifactEvent",
    "CompleteEvent",
    "ErrorEvent",
    "RunEvent",
    "RUN_EVENT_ADAPTER",
    "EVENT_KINDS",
    "parse_event_line",
    "dump_event_line",
    "GENERATED_JSON_DIR",
    "EVENT_SCHEMA_FILE",
    "METADATA_SCHEMA_FILE",
    "RUN_SPEC_SCHEMA_FILE",
    "RUN_CONTRACT_SCHEMA_FILES",
    "JSON_SCHEMA_DIALECT",
    "generate_run_contract_schemas",
    "render_schema_json",
    "write_run_contract_schemas",
    "check_run_contract_schemas",
]


if __name__ == "__main__":
    for path in write_run_contract_schemas():
        print(path)
