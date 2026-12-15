"""Frozen JSON-RPC 2.0 wire contracts, registry, and validation helpers (v1.0.1).

Path classification:
- ``HostPath``: user-selected or kernel-reported paths on the local host
  (absolute paths, drive letters, and backslashes permitted; ``..`` segments,
  NUL bytes, empty strings, and leading/trailing whitespace rejected).
- ``ProjectPath``: project-relative paths inside a project directory
  (forward slashes only; no absolute paths, drive letters, ``~``, backslashes,
  or empty/``.``/``..`` segments).

The classification of every path field is ``PATH_FIELD_KINDS`` (CD-032). Other
decisions taken where master plan 6.1-6.3 is looser than a closed contract
needs are CD-033..CD-038, CD-054 and CD-060..CD-062 in
``plan/design/contract-decisions.md``.

Versioning and serialization:
- The wire version is stated once per session, by ``HealthResult.schema_version``
  (CD-054). No other request or response carries a ``schema_version`` field of
  its own; persisted module roots and ``RunMetadata`` carry one.
- All wire dumps must use ``model_dump(mode="json")`` via ``dump_wire()`` so
  ``face_map`` keys become strings, tuples become lists, and UUIDs/datetimes
  serialize to JSON primitives.
"""

from __future__ import annotations

import enum
import functools
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated, Any, Final, Literal, Optional, Union, get_args

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    TypeAdapter,
    field_validator,
    model_validator,
)

from emengine.schema.errors import Diagnostic, EMEngineError, ErrorCode
from emengine.schema.models import (
    CAPABILITY_MATRIX,
    MESH_SETTING_STRING_VALUES,
    MESH_SETTINGS_TABLE,
    PRIMITIVE_PARAM_TABLE,
    PROJECT_NAME_JSON_PATTERN,
    SHA256_HEX_JSON_PATTERN,
    TRANSFORM_REQUIRED_FIELDS,
    BoundingBoxSI,
    EMEngineModel,
    ExcitationBoundarySetup,
    FaceMap,
    GeometryDAG,
    ImportEdaNode,
    MaterialLibrary,
    PackageManifest,
    ParameterTable,
    PortSpec,
    PostProcessConfig,
    ProjectManifest,
    ProjectName,
    ProjectRelPath,
    RunMetadata,
    SchemaVersion,
    SolverConfig,
    StackupSpec,
    TopologicalRef,
    UuidV7,
    _JsonPattern,
    _validate_project_rel_path,
)
from emengine.schema.run_contract import (
    ENGINE_RUNNER,
    RUN_REL_PATH_JSON_PATTERN,
    RunEvent,
    RunId,
    SolverEngine,
)

# The two exported patterns avoid ``\s`` and ``.`` (whose meaning differs between
# Python ``re`` and ECMA-262) and spell the rejected edge characters out, so a
# JSON-Schema-only validator in TypeScript gives the same verdict as the Python
# validators below. ``$(?!\n)`` makes Python's ``$`` as strict as ECMA-262's.
_EDGE_WHITESPACE: Final[str] = " \t\n\r\x0b\x0c"
HOST_PATH_JSON_PATTERN: Final[str] = (
    r"^(?!(?:[^\x00]*[/\\])?\.\.(?:[/\\]|$))"
    r"(?:[^ \t\n\r\x0b\x0c\x00][^\x00]*[^ \t\n\r\x0b\x0c\x00]|[^ \t\n\r\x0b\x0c\x00])$(?!\n)"
)
_HOST_PATH_SPLIT_PATTERN: Final[re.Pattern[str]] = re.compile(r"[/\\]")

# ``ProjectName`` and ``PROJECT_NAME_JSON_PATTERN`` live in ``models`` (the
# manifest uses them, CD-057) and are re-exported from this module.

_ETAG_PATTERN: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{64}")

# The etag of a module file that does not exist: SHA-256 of zero bytes (CD-054).
# ``module/save`` returns it when a save is rejected and no file is on disk, and
# a client sends it as ``expected_etag`` to say "create only if absent". A real
# module file is never empty, so no file has this etag.
ABSENT_ETAG: Final[str] = (
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
)


def validate_host_path(value: str) -> str:
    """Validate a host path: non-empty, no NUL, no ASCII whitespace at either end, no '..' segment."""
    if not isinstance(value, str):
        raise ValueError(f"host path must be str, got {type(value).__name__}")
    if value == "":
        raise ValueError("host path must be non-empty")
    if "\x00" in value:
        raise ValueError("host path must not contain NUL bytes")
    if value[0] in _EDGE_WHITESPACE or value[-1] in _EDGE_WHITESPACE:
        raise ValueError("host path must not have leading or trailing whitespace")
    if ".." in _HOST_PATH_SPLIT_PATTERN.split(value):
        raise ValueError(f"host path must not contain '..' segment: {value!r}")
    return value


def validate_wire_path(value: str, *, kind: Literal["project", "host"]) -> str:
    """Validate a wire path using the shared project-relative or host validator."""
    if not isinstance(value, str):
        raise ValueError(f"wire path must be str, got {type(value).__name__}")
    if kind == "project":
        return _validate_project_rel_path(value)
    if kind == "host":
        return validate_host_path(value)
    raise ValueError(f"unknown path kind {kind!r}; expected 'project' or 'host'")


def _validate_etag(value: str) -> str:
    """Reject non-canonical etags including trailing newlines."""
    if _ETAG_PATTERN.fullmatch(value) is None:
        raise ValueError("etag must be exactly 64 lowercase hexadecimal characters")
    return value


ProjectPath = Annotated[
    ProjectRelPath,
    Field(json_schema_extra={"pattern": RUN_REL_PATH_JSON_PATTERN}),
]

HostPath = Annotated[
    str,
    AfterValidator(validate_host_path),
    Field(json_schema_extra={"pattern": HOST_PATH_JSON_PATTERN}),
]

Etag = Annotated[
    str,
    AfterValidator(_validate_etag),
    _JsonPattern(SHA256_HEX_JSON_PATTERN),
]

PATH_FIELD_KINDS: Final[Mapping[str, Literal["project", "host"]]] = MappingProxyType(
    {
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
)

DomainProfile = Literal["rf_3d", "pcb_rfic", "bio_sar", "emc_emi"]
if get_args(DomainProfile) != get_args(
    ProjectManifest.model_fields["domain_profile"].annotation
):
    raise RuntimeError(
        "DomainProfile literal does not match ProjectManifest.domain_profile"
    )

if get_args(SolverEngine) != get_args(
    ProjectManifest.model_fields["active_solver"].annotation
):
    raise RuntimeError(
        "SolverEngine literal does not match ProjectManifest.active_solver"
    )

EdaFormat = Literal["kicad_pcb", "gdsii"]
if get_args(EdaFormat) != get_args(ImportEdaNode.model_fields["format"].annotation):
    raise RuntimeError("EdaFormat literal does not match ImportEdaNode.format")

ModuleName = Literal[
    "parameters", "geometry", "stackup", "materials", "setup", "solver", "post"
]
MODULE_NAMES: Final[tuple[str, ...]] = get_args(ModuleName)

MODULE_MODELS: Final[Mapping[str, type[EMEngineModel]]] = MappingProxyType(
    {
        "parameters": ParameterTable,
        "geometry": GeometryDAG,
        "stackup": StackupSpec,
        "materials": MaterialLibrary,
        "setup": ExcitationBoundarySetup,
        "solver": SolverConfig,
        "post": PostProcessConfig,
    }
)

MODULE_FILES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "parameters": "01_Geometry/parameters.json",
        "geometry": "01_Geometry/geometry.json",
        "stackup": "01_Geometry/stackup.json",
        "materials": "02_Materials/materials.json",
        "setup": "03_Boundaries_Ports/setup.json",
        "solver": "04_Mesh_Solver/solver.json",
        "post": "05_PostProcessing/post.json",
    }
)


def validate_module_payload(module: str, payload: Mapping[str, Any]) -> EMEngineModel:
    """Validate a raw module mapping against the schema model for ``module``."""
    if not isinstance(module, str) or module not in MODULE_MODELS:
        raise ValueError(f"unknown module {module!r}")
    return MODULE_MODELS[module].model_validate(payload)


ResultsQuery = Literal["sparam", "radiation", "field_slice", "sar", "emc"]
RESULTS_QUERIES: Final[tuple[str, ...]] = get_args(ResultsQuery)
SlicePlane = Literal["xy", "yz", "xz"]


class HealthParams(EMEngineModel):
    """Parameters for ``emengine/health`` (empty object)."""


class HealthRuntimes(EMEngineModel):
    """Availability flags for the isolated kernel and solver runtimes."""

    kernel: StrictBool
    emerge: StrictBool
    openems: StrictBool
    nec2c: StrictBool
    gmsh: StrictBool
    build123d: StrictBool


class HealthResult(EMEngineModel):
    """Response payload for ``emengine/health``.

    ``schema_version`` is the wire version the kernel speaks (CD-054); the
    client compares it with its own generated ``SCHEMA_VERSION`` in the startup
    handshake. It is required: a kernel must state its version. There is no
    negotiation in 1.0.1: a document or payload that states another
    ``schema_version`` is refused as ``SCHEMA_INVALID`` at the pointer of that
    member, so a client tells a version mismatch from corrupt data by the
    pointer ``/schema_version``. ``runtimes``
    has no Palace flag; a client must not gate ``palace_local``/``palace_ssh``
    on this response (CD-061).
    """

    schema_version: SchemaVersion
    python_version: str = Field(min_length=1)
    runtimes: HealthRuntimes


class ProjectCreateParams(EMEngineModel):
    """Parameters for ``emengine/project/create``."""

    target_dir: HostPath
    name: ProjectName
    domain_profile: DomainProfile
    template_id: Optional[str] = Field(default=None, min_length=1)


class ProjectCreateResult(EMEngineModel):
    """Response payload for ``emengine/project/create``."""

    project_file: HostPath
    manifest: ProjectManifest


class ProjectLoadParams(EMEngineModel):
    """Parameters for ``emengine/project/load``."""

    project_dir: HostPath


class ProjectLoadResult(EMEngineModel):
    """Response payload for ``emengine/project/load``.

    ``etags`` holds the etag (SHA-256 of the file bytes on disk) of every module
    file that was loaded: one entry per module that is present, so ``stackup``
    has an entry exactly when ``stackup`` is not null (CD-054). A client sends
    the value back as ``module/save.expected_etag`` to guard its first save.
    """

    manifest: ProjectManifest
    parameters: ParameterTable
    geometry: GeometryDAG
    stackup: Optional[StackupSpec] = None
    materials: MaterialLibrary
    setup: ExcitationBoundarySetup
    solver: SolverConfig
    post: PostProcessConfig
    etags: dict[ModuleName, Etag]

    @model_validator(mode="after")
    def _validate_etags_cover_loaded_modules(self) -> ProjectLoadResult:
        loaded = {name for name in MODULE_NAMES if getattr(self, name) is not None}
        if set(self.etags) != loaded:
            missing = sorted(loaded - set(self.etags))
            extra = sorted(set(self.etags) - loaded)
            raise ValueError(
                "etags must have exactly one entry per loaded module "
                f"(missing {missing!r}, not loaded {extra!r})"
            )
        return self


class ModuleSaveParams(EMEngineModel):
    """Parameters for ``emengine/module/save``.

    ``expected_etag`` null means "do not check". ``ABSENT_ETAG`` means "write
    only if the module file does not exist yet" (CD-054). A mismatch answers
    the error ``WRITE_CONFLICT``; the error carries no etag, so the client
    calls ``project/load`` again to read the current ones.
    """

    project_dir: HostPath
    module: ModuleName
    payload: dict[str, Any]
    expected_etag: Optional[Etag] = None


class ModuleSaveResult(EMEngineModel):
    """Response payload for ``emengine/module/save``.

    ``etag`` is the etag of the module file after the call: the new file when
    ``saved`` is true, the unchanged file on disk when it is false, and
    ``ABSENT_ETAG`` when it is false and no file exists (CD-037, CD-054).
    ``saved`` false carries at least one diagnostic of severity ``error``
    saying why (CD-060).
    """

    saved: StrictBool
    etag: Etag
    diagnostics: list[Diagnostic]

    @model_validator(mode="after")
    def _validate_saved_diagnostics(self) -> ModuleSaveResult:
        has_error = any(diag.severity == "error" for diag in self.diagnostics)
        if self.saved and has_error:
            raise ValueError(
                "saved=True is not allowed when diagnostics contain severity 'error'"
            )
        if not self.saved and not has_error:
            raise ValueError(
                "saved=False requires at least one diagnostic of severity 'error'"
            )
        if self.saved and self.etag == ABSENT_ETAG:
            raise ValueError("saved=True cannot report the etag of an absent file")
        return self


class ProjectValidateParams(EMEngineModel):
    """Parameters for ``emengine/project/validate``."""

    project_dir: HostPath


class ProjectValidateResult(EMEngineModel):
    """Response payload for ``emengine/project/validate``.

    A problem in the content of the project is a result, not a JSON-RPC
    error: ``valid`` false carries at least one diagnostic of severity
    ``error``, and ``valid`` true carries none of that severity (CD-037,
    CD-060).
    """

    valid: StrictBool
    diagnostics: list[Diagnostic]
    estimated_ram_mb: float = Field(ge=0.0)
    warnings: list[str]

    @model_validator(mode="after")
    def _validate_valid_diagnostics(self) -> ProjectValidateResult:
        has_error = any(diag.severity == "error" for diag in self.diagnostics)
        if self.valid and has_error:
            raise ValueError(
                "valid=True is not allowed when diagnostics contain severity 'error'"
            )
        if not self.valid and not has_error:
            raise ValueError(
                "valid=False requires at least one diagnostic of severity 'error'"
            )
        return self


class GeometryBuildParams(EMEngineModel):
    """Parameters for ``emengine/geometry/build``."""

    project_dir: HostPath
    changed_node_ids: Optional[list[UuidV7]] = None


class GeometryBuildResult(EMEngineModel):
    """Response payload for ``emengine/geometry/build``."""

    mesh_binary_path: ProjectPath
    face_map: FaceMap
    bbox_si: BoundingBoxSI
    build_ms: float = Field(ge=0.0)


class MeshPreviewParams(EMEngineModel):
    """Parameters for ``emengine/mesh/preview``."""

    project_dir: HostPath
    solver_engine: SolverEngine


class MeshPreviewResult(EMEngineModel):
    """Response payload for ``emengine/mesh/preview``."""

    preview_mesh_path: ProjectPath
    cell_count: int = Field(ge=0)
    min_quality: float
    est_ram_mb: float = Field(ge=0.0)


class EdaImportParams(EMEngineModel):
    """Parameters for ``emengine/eda/import``."""

    project_dir: HostPath
    file_path: ProjectPath
    format: EdaFormat
    stackup_preset: Optional[str] = Field(default=None, min_length=1)


class EdaImportResult(EMEngineModel):
    """Response payload for ``emengine/eda/import``."""

    stackup_path: ProjectPath
    imported_layers: list[str]
    geometry_node_id: UuidV7
    candidate_ports: list[PortSpec]


class SolveStartParams(EMEngineModel):
    """Parameters for ``emengine/solve/start``."""

    project_dir: HostPath
    override_solver: Optional[SolverEngine] = None


class SolveStartResult(EMEngineModel):
    """Response payload for ``emengine/solve/start``."""

    run_id: RunId
    pid: int = Field(ge=0)
    log_path: ProjectPath
    snapshot_dir: ProjectPath


class SolveCancelParams(EMEngineModel):
    """Parameters for ``emengine/solve/cancel``."""

    run_id: RunId


class SolveCancelResult(EMEngineModel):
    """Response payload for ``emengine/solve/cancel``.

    ``cancelled`` true: a running run was signalled; its stream ends with a
    fatal ``SOLVER_CANCELLED`` error event and a ``complete`` event of status
    ``cancelled``. False: nothing was running under that ``run_id`` (unknown
    id, or the run had already ended); this is not an error (CD-060).
    """

    cancelled: StrictBool


class RunsListParams(EMEngineModel):
    """Parameters for ``emengine/runs/list``."""

    project_dir: HostPath


class RunsListResult(EMEngineModel):
    """Response payload for ``emengine/runs/list``.

    Lists finished runs only: a run appears once its ``metadata.json`` exists.
    A run that is still active, or whose directory has no ``metadata.json``,
    is omitted (CD-061).
    """

    runs: list[RunMetadata]


_NON_SLICE_QUERIES: Final[tuple[str, ...]] = ("sparam", "radiation", "sar", "emc")
_SWEEP_QUERIES: Final[tuple[str, ...]] = ("sparam", "emc")


def _add_results_load_rules_to_json_schema(schema: dict[str, Any]) -> None:
    """Mirror the CD-035(b) option rules of ``ResultsLoadParams`` in the JSON Schema."""
    null_schema: dict[str, Any] = {"type": "null"}
    schema.setdefault("allOf", []).extend(
        [
            {
                "if": {
                    "properties": {"query": {"enum": list(_NON_SLICE_QUERIES)}},
                    "required": ["query"],
                },
                "then": {
                    "properties": {
                        "plane": dict(null_schema),
                        "offset_si": dict(null_schema),
                        "component": dict(null_schema),
                    }
                },
            },
            {
                "if": {
                    "properties": {"query": {"enum": list(_SWEEP_QUERIES)}},
                    "required": ["query"],
                },
                "then": {"properties": {"freq_hz": dict(null_schema)}},
            },
        ]
    )


class ResultsLoadParams(EMEngineModel):
    """Parameters for ``emengine/results/load``.

    ``component`` is a free non-empty string in 1.0.1. The one name with a
    defined meaning is ``e_mag``: the magnitude of the electric field in V/m.
    Mock, panels and kernel support it; other names are deferred (CD-064).
    """

    model_config = ConfigDict(json_schema_extra=_add_results_load_rules_to_json_schema)

    project_dir: HostPath
    run_id: RunId
    query: ResultsQuery
    freq_hz: Optional[float] = Field(default=None, gt=0.0)
    plane: Optional[SlicePlane] = None
    offset_si: Optional[float] = None
    component: Optional[str] = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _validate_query_options(self) -> ResultsLoadParams:
        if self.query in _NON_SLICE_QUERIES:
            for field_name in ("plane", "offset_si", "component"):
                if getattr(self, field_name) is not None:
                    raise ValueError(
                        f"{field_name} is only permitted when query == 'field_slice'"
                    )
        if self.query in _SWEEP_QUERIES and self.freq_hz is not None:
            raise ValueError(
                f"freq_hz is not permitted for query {self.query!r}"
            )
        return self


class PackagesListParams(EMEngineModel):
    """Parameters for ``emengine/packages/list``."""

    filter: Optional[str] = None
    domain: Optional[DomainProfile] = None


class PackagesListResult(EMEngineModel):
    """Response payload for ``emengine/packages/list``."""

    packages: list[PackageManifest]


class PackagesInstallParams(EMEngineModel):
    """Parameters for ``emengine/packages/install``."""

    package_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    target_project_dir: Optional[HostPath] = None


class PackagesInstallResult(EMEngineModel):
    """Response payload for ``emengine/packages/install``."""

    installed_path: HostPath
    verified_ed25519: StrictBool
    verified_sha256: StrictBool


def _validate_sparam_matrix(
    field_name: str,
    matrix: list[list[list[float]]],
    n_freqs: int,
    n_ports: int,
) -> None:
    """Validate that a 3D S-parameter matrix has shape ``[n_freqs][n_ports][n_ports]``."""
    if len(matrix) != n_freqs:
        raise ValueError(
            f"{field_name} length {len(matrix)} must equal len(freqs_hz) ({n_freqs})"
        )
    for f_idx, port_mat in enumerate(matrix):
        if len(port_mat) != n_ports:
            raise ValueError(
                f"{field_name}[{f_idx}] length {len(port_mat)} must equal n_ports ({n_ports})"
            )
        for p_idx, row in enumerate(port_mat):
            if len(row) != n_ports:
                raise ValueError(
                    f"{field_name}[{f_idx}][{p_idx}] length {len(row)} must equal n_ports ({n_ports})"
                )


class SparamPayload(EMEngineModel):
    """S-parameter frequency sweep payload returned for ``query='sparam'``."""

    freqs_hz: list[float] = Field(min_length=1)
    n_ports: int = Field(ge=1)
    z0_ohm: list[float]
    s_re: list[list[list[float]]]
    s_im: list[list[list[float]]]

    @model_validator(mode="after")
    def _validate_shapes(self) -> SparamPayload:
        n_freqs = len(self.freqs_hz)
        if len(self.z0_ohm) != self.n_ports:
            raise ValueError(
                f"z0_ohm length {len(self.z0_ohm)} must equal n_ports ({self.n_ports})"
            )
        _validate_sparam_matrix("s_re", self.s_re, n_freqs, self.n_ports)
        _validate_sparam_matrix("s_im", self.s_im, n_freqs, self.n_ports)
        return self


class RadiationPayload(EMEngineModel):
    """3D far-field radiation pattern payload returned for ``query='radiation'``.

    Every ``gain_dbi`` sample is finite. A direction whose gain is zero or
    below what the producer resolves is stored at the producer's floor, a
    value not above ``-40`` dBi. The floor value itself is not fixed in 1.0.1,
    so a null depth read from stored samples is a lower bound whenever the
    minimum is ``-40`` dBi or less, and a client clamps its own colour scale
    (CD-065).
    """

    freq_hz: float = Field(gt=0.0)
    theta_rad: list[float] = Field(min_length=1)
    phi_rad: list[float] = Field(min_length=1)
    gain_dbi: list[list[float]]
    peak_gain_dbi: float
    efficiency: float = Field(ge=0.0)

    @model_validator(mode="after")
    def _validate_shapes(self) -> RadiationPayload:
        n_theta = len(self.theta_rad)
        n_phi = len(self.phi_rad)
        if len(self.gain_dbi) != n_theta:
            raise ValueError(
                f"gain_dbi length {len(self.gain_dbi)} must equal len(theta_rad) ({n_theta})"
            )
        for t_idx, row in enumerate(self.gain_dbi):
            if len(row) != n_phi:
                raise ValueError(
                    f"gain_dbi[{t_idx}] length {len(row)} must equal len(phi_rad) ({n_phi})"
                )
        return self


class FieldSlicePayload(EMEngineModel):
    """2D field slice descriptor returned for ``query='field_slice'``.

    ``u_axis_m`` and ``v_axis_m`` are per-sample step vectors in metres:
    sample ``(i, j)`` sits at ``origin_m + i*u_axis_m + j*v_axis_m`` and is
    stored at index ``i + nx*j`` of the little-endian float32 file (CD-041).
    """

    freq_hz: float = Field(gt=0.0)
    nx: int = Field(ge=1)
    ny: int = Field(ge=1)
    origin_m: tuple[float, float, float]
    u_axis_m: tuple[float, float, float]
    v_axis_m: tuple[float, float, float]
    min_val: float
    max_val: float
    data_f32_path: ProjectPath

    @model_validator(mode="after")
    def _validate_range(self) -> FieldSlicePayload:
        if self.min_val > self.max_val:
            raise ValueError(
                f"min_val ({self.min_val}) must be <= max_val ({self.max_val})"
            )
        return self


class SarPayload(EMEngineModel):
    """Spatial-average SAR volume payload returned for ``query='sar'``."""

    mass_g: Literal[1, 10]
    peak_w_kg: float = Field(ge=0.0)
    peak_location_m: tuple[float, float, float]
    volume_f32_path: ProjectPath
    dims: tuple[
        Annotated[int, Field(ge=1)],
        Annotated[int, Field(ge=1)],
        Annotated[int, Field(ge=1)],
    ]
    bbox_si: BoundingBoxSI

    @field_validator("mass_g", mode="before")
    @classmethod
    def _validate_mass_g(cls, value: object) -> int:
        """Accept only exact integers (reject booleans, floats, and strings)."""
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(
                f"mass_g must be an exact integer (1 or 10), got {type(value).__name__}"
            )
        return value


class EmcPayload(EMEngineModel):
    """EMC radiated emission spectrum payload returned for ``query='emc'``."""

    freqs_hz: list[float] = Field(min_length=1)
    e_field_dbuv_m: list[float]
    limit_mask_id: str = Field(min_length=1)
    limit_dbuv_m: list[float]
    min_margin_db: float
    worst_freq_hz: float

    @model_validator(mode="after")
    def _validate_lengths(self) -> EmcPayload:
        n_freqs = len(self.freqs_hz)
        if len(self.e_field_dbuv_m) != n_freqs:
            raise ValueError(
                f"e_field_dbuv_m length {len(self.e_field_dbuv_m)} must equal len(freqs_hz) ({n_freqs})"
            )
        if len(self.limit_dbuv_m) != n_freqs:
            raise ValueError(
                f"limit_dbuv_m length {len(self.limit_dbuv_m)} must equal len(freqs_hz) ({n_freqs})"
            )
        return self


ResultsPayload = Union[
    SparamPayload, RadiationPayload, FieldSlicePayload, SarPayload, EmcPayload
]
RESULTS_PAYLOAD_ADAPTER: Final[TypeAdapter[Any]] = TypeAdapter(ResultsPayload)
RESULTS_PAYLOAD_MODELS: Final[Mapping[str, type[EMEngineModel]]] = MappingProxyType(
    {
        "sparam": SparamPayload,
        "radiation": RadiationPayload,
        "field_slice": FieldSlicePayload,
        "sar": SarPayload,
        "emc": EmcPayload,
    }
)


def validate_results_payload(query: str, data: Any) -> EMEngineModel:
    """Validate a results payload using the model selected by ``query``."""
    if not isinstance(query, str) or query not in RESULTS_PAYLOAD_MODELS:
        raise ValueError(f"unknown results query {query!r}")
    return RESULTS_PAYLOAD_MODELS[query].model_validate(data)


SolveEventParams = RunEvent


class ProjectDiagnosticsParams(EMEngineModel):
    """Parameters for ``emengine/project/diagnostics`` notification.

    ``diagnostics`` is the complete current set for the project: it replaces
    every diagnostic the client holds for ``project_dir``, and an empty list
    clears them (CD-060).
    """

    project_dir: HostPath
    diagnostics: list[Diagnostic]


class GeometryUpdatedParams(EMEngineModel):
    """Parameters for ``emengine/geometry/updated`` notification."""

    project_dir: HostPath
    mesh_binary_path: ProjectPath
    face_map: FaceMap
    bbox_si: BoundingBoxSI


class ProtocolErrorCode(enum.IntEnum):
    """Standard JSON-RPC 2.0 protocol error codes."""

    PARSE_ERROR = -32700
    INVALID_REQUEST = -32600
    METHOD_NOT_FOUND = -32601
    INVALID_PARAMS = -32602
    INTERNAL_ERROR = -32603


# Conditions that none of the 16 domain codes names, and the protocol code that
# answers each (CD-060). ``data.diagnostics`` is empty for all of them; the
# ``message`` says which field, id or state was wrong. The mock (2-03) and the
# kernel (3-01, 3-02, 3-06, 3-15) both read this table.
PROTOCOL_ERROR_CONDITIONS: Final[Mapping[str, ProtocolErrorCode]] = MappingProxyType(
    {
        # The bytes are not JSON / the JSON is not a JSON-RPC request object.
        "parse_error": ProtocolErrorCode.PARSE_ERROR,
        "invalid_request": ProtocolErrorCode.INVALID_REQUEST,
        # The method is not one of ``METHODS``.
        "method_not_found": ProtocolErrorCode.METHOD_NOT_FOUND,
        # ``params`` fail the method's params model (type, missing or unknown
        # field, value outside a pattern or enum).
        "params_invalid": ProtocolErrorCode.INVALID_PARAMS,
        # ``project_dir`` does not exist or holds no ``<name>.emengine`` manifest.
        "project_not_found": ProtocolErrorCode.INVALID_PARAMS,
        # ``results/load`` names a ``run_id`` with no run directory in the project.
        "run_not_found": ProtocolErrorCode.INVALID_PARAMS,
        # ``results/load`` on a completed run that produced no payload for
        # ``query``, or on a run that has not ended yet. (A run that ended
        # failed, cancelled or oom_killed answers the domain code of its last
        # fatal error event instead.)
        "result_not_available": ProtocolErrorCode.INVALID_PARAMS,
        # ``packages/install`` names a ``package_id``/``version`` not in the index.
        "package_not_found": ProtocolErrorCode.INVALID_PARAMS,
        # ``solve/start`` refused because the kernel will not start another run
        # for this project now; the message names the active ``run_id``.
        "run_already_active": ProtocolErrorCode.INVALID_PARAMS,
        # Any failure of the kernel itself. The message carries no traceback.
        "internal_error": ProtocolErrorCode.INTERNAL_ERROR,
    }
)

_ERROR_CODE_VALUES: Final[frozenset[int]] = frozenset(int(c) for c in ErrorCode)
_PROTOCOL_ERROR_CODE_VALUES: Final[frozenset[int]] = frozenset(
    int(c) for c in ProtocolErrorCode
)
ALLOWED_ERROR_CODES: Final[frozenset[int]] = (
    _ERROR_CODE_VALUES | _PROTOCOL_ERROR_CODE_VALUES
)


class JsonRpcErrorData(EMEngineModel):
    """Optional structured error data carrying EMEngine diagnostics."""

    diagnostics: list[Diagnostic] = Field(default_factory=list)


class JsonRpcError(EMEngineModel):
    """Frozen JSON-RPC 2.0 error object constrained to the 21 allowed codes.

    Which protocol code answers which condition is ``PROTOCOL_ERROR_CONDITIONS``
    (CD-060). No other code and no other ``data`` shape leaves the kernel. A
    protocol code concerns no project file, so its ``data.diagnostics`` is empty
    (CD-060 (c); enforced in Pydantic only).
    """

    code: Union[ErrorCode, ProtocolErrorCode]
    message: str = Field(min_length=1)
    data: Optional[JsonRpcErrorData] = None

    @model_validator(mode="after")
    def _validate_protocol_code_has_no_diagnostics(self) -> JsonRpcError:
        if (
            isinstance(self.code, ProtocolErrorCode)
            and self.data is not None
            and self.data.diagnostics
        ):
            raise ValueError(
                f"protocol error code {int(self.code)} carries no diagnostics (CD-060)"
            )
        return self

    @field_validator("code", mode="before")
    @classmethod
    def _validate_code(cls, value: object) -> Union[ErrorCode, ProtocolErrorCode]:
        """Accept only exact integers or members of ErrorCode / ProtocolErrorCode."""
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(
                f"JSON-RPC error code must be an integer, got {type(value).__name__}"
            )
        if isinstance(value, ErrorCode):
            return value
        if isinstance(value, ProtocolErrorCode):
            return value
        raw = int(value)
        if raw in _ERROR_CODE_VALUES:
            return ErrorCode(raw)
        if raw in _PROTOCOL_ERROR_CODE_VALUES:
            return ProtocolErrorCode(raw)
        raise ValueError(f"Unknown JSON-RPC error code: {raw}")


class JsonRpcErrorResponse(EMEngineModel):
    """JSON-RPC 2.0 error response envelope.

    ``jsonrpc`` has no default: JSON-RPC 2.0 requires the member, so it is
    required in Pydantic, the JSON Schema and TypeScript (CD-043).
    """

    jsonrpc: Literal["2.0"]
    id: Union[StrictInt, StrictStr, None]
    error: JsonRpcError


def error_from_exception(exc: EMEngineError) -> JsonRpcError:
    """Build a ``JsonRpcError`` from a typed ``EMEngineError`` instance."""
    return JsonRpcError(
        code=exc.code,
        message=exc.message,
        data=JsonRpcErrorData(diagnostics=list(exc.diagnostics)),
    )


@functools.lru_cache(maxsize=None)
def _adapter(tp: Any) -> TypeAdapter[Any]:
    """Return a cached Pydantic TypeAdapter for ``tp``."""
    return TypeAdapter(tp)


@dataclass(frozen=True, slots=True)
class MethodSpec:
    """Registry entry binding a JSON-RPC method name to its params and result types."""

    name: str
    params: Any
    result: Any
    params_name: str
    result_name: str

    def validate_params(self, data: Any) -> Any:
        """Validate request params data against ``self.params``."""
        return _adapter(self.params).validate_python(data)

    def validate_result(self, data: Any, *, query: Optional[str] = None) -> Any:
        """Validate response result data; ``query`` selects the results/load payload model.

        ``emengine/results/load`` has a union result whose members carry no
        discriminator, so the request's ``query`` is required there and is
        rejected for every other method.
        """
        if self.result is ResultsPayload:
            if query is None:
                raise ValueError(
                    f"query is required when validating a result for {self.name!r}"
                )
            return validate_results_payload(query, data)
        if query is not None:
            raise ValueError(
                f"query is only supported for 'emengine/results/load', not {self.name!r}"
            )
        return _adapter(self.result).validate_python(data)

    def params_json_schema(self) -> dict[str, Any]:
        """Return the validation JSON Schema for ``self.params``."""
        return _adapter(self.params).json_schema(mode="validation")

    def result_json_schema(self) -> dict[str, Any]:
        """Return the validation JSON Schema for ``self.result``."""
        return _adapter(self.result).json_schema(mode="validation")


@dataclass(frozen=True, slots=True)
class NotificationSpec:
    """Registry entry binding a JSON-RPC notification name to its params type."""

    name: str
    params: Any
    params_name: str

    def validate_params(self, data: Any) -> Any:
        """Validate notification params data against ``self.params``."""
        return _adapter(self.params).validate_python(data)

    def params_json_schema(self) -> dict[str, Any]:
        """Return the validation JSON Schema for ``self.params``."""
        return _adapter(self.params).json_schema(mode="validation")


METHODS: Final[Mapping[str, MethodSpec]] = MappingProxyType(
    {
        "emengine/health": MethodSpec(
            name="emengine/health",
            params=HealthParams,
            result=HealthResult,
            params_name="HealthParams",
            result_name="HealthResult",
        ),
        "emengine/project/create": MethodSpec(
            name="emengine/project/create",
            params=ProjectCreateParams,
            result=ProjectCreateResult,
            params_name="ProjectCreateParams",
            result_name="ProjectCreateResult",
        ),
        "emengine/project/load": MethodSpec(
            name="emengine/project/load",
            params=ProjectLoadParams,
            result=ProjectLoadResult,
            params_name="ProjectLoadParams",
            result_name="ProjectLoadResult",
        ),
        "emengine/module/save": MethodSpec(
            name="emengine/module/save",
            params=ModuleSaveParams,
            result=ModuleSaveResult,
            params_name="ModuleSaveParams",
            result_name="ModuleSaveResult",
        ),
        "emengine/project/validate": MethodSpec(
            name="emengine/project/validate",
            params=ProjectValidateParams,
            result=ProjectValidateResult,
            params_name="ProjectValidateParams",
            result_name="ProjectValidateResult",
        ),
        "emengine/geometry/build": MethodSpec(
            name="emengine/geometry/build",
            params=GeometryBuildParams,
            result=GeometryBuildResult,
            params_name="GeometryBuildParams",
            result_name="GeometryBuildResult",
        ),
        "emengine/mesh/preview": MethodSpec(
            name="emengine/mesh/preview",
            params=MeshPreviewParams,
            result=MeshPreviewResult,
            params_name="MeshPreviewParams",
            result_name="MeshPreviewResult",
        ),
        "emengine/eda/import": MethodSpec(
            name="emengine/eda/import",
            params=EdaImportParams,
            result=EdaImportResult,
            params_name="EdaImportParams",
            result_name="EdaImportResult",
        ),
        "emengine/solve/start": MethodSpec(
            name="emengine/solve/start",
            params=SolveStartParams,
            result=SolveStartResult,
            params_name="SolveStartParams",
            result_name="SolveStartResult",
        ),
        "emengine/solve/cancel": MethodSpec(
            name="emengine/solve/cancel",
            params=SolveCancelParams,
            result=SolveCancelResult,
            params_name="SolveCancelParams",
            result_name="SolveCancelResult",
        ),
        "emengine/runs/list": MethodSpec(
            name="emengine/runs/list",
            params=RunsListParams,
            result=RunsListResult,
            params_name="RunsListParams",
            result_name="RunsListResult",
        ),
        "emengine/results/load": MethodSpec(
            name="emengine/results/load",
            params=ResultsLoadParams,
            result=ResultsPayload,
            params_name="ResultsLoadParams",
            result_name="ResultsPayload",
        ),
        "emengine/packages/list": MethodSpec(
            name="emengine/packages/list",
            params=PackagesListParams,
            result=PackagesListResult,
            params_name="PackagesListParams",
            result_name="PackagesListResult",
        ),
        "emengine/packages/install": MethodSpec(
            name="emengine/packages/install",
            params=PackagesInstallParams,
            result=PackagesInstallResult,
            params_name="PackagesInstallParams",
            result_name="PackagesInstallResult",
        ),
    }
)

NOTIFICATIONS: Final[Mapping[str, NotificationSpec]] = MappingProxyType(
    {
        "emengine/solve/event": NotificationSpec(
            name="emengine/solve/event",
            params=SolveEventParams,
            params_name="SolveEventParams",
        ),
        "emengine/project/diagnostics": NotificationSpec(
            name="emengine/project/diagnostics",
            params=ProjectDiagnosticsParams,
            params_name="ProjectDiagnosticsParams",
        ),
        "emengine/geometry/updated": NotificationSpec(
            name="emengine/geometry/updated",
            params=GeometryUpdatedParams,
            params_name="GeometryUpdatedParams",
        ),
    }
)

METHOD_NAMES: Final[tuple[str, ...]] = tuple(METHODS.keys())
NOTIFICATION_NAMES: Final[tuple[str, ...]] = tuple(NOTIFICATIONS.keys())


def validate_params(method: str, data: Any) -> Any:
    """Validate request parameters for ``method`` using the method registry."""
    if not isinstance(method, str) or method not in METHODS:
        raise ValueError(f"unknown method {method!r}")
    return METHODS[method].validate_params(data)


def validate_result(
    method: str, data: Any, *, query: Optional[str] = None
) -> Any:
    """Validate response result for ``method``; ``query`` is required for results/load."""
    if not isinstance(method, str) or method not in METHODS:
        raise ValueError(f"unknown method {method!r}")
    return METHODS[method].validate_result(data, query=query)


def validate_notification(name: str, data: Any) -> Any:
    """Validate notification parameters for ``name`` using the notification registry."""
    if not isinstance(name, str) or name not in NOTIFICATIONS:
        raise ValueError(f"unknown notification {name!r}")
    return NOTIFICATIONS[name].validate_params(data)


def dump_wire(value: Any) -> Any:
    """Dump a wire model or RunEvent to JSON-mode Python primitives."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return _adapter(type(value)).dump_python(value, mode="json")


def normalize_face_map(value: Mapping[Any, Any]) -> dict[int, TopologicalRef]:
    """Validate and normalize a wire face map to integer keys in memory."""
    return _adapter(FaceMap).validate_python(value)


def _wire_constants() -> dict[str, Any]:
    """Build the constant tables exported to JSON Schema and TypeScript (CD-062)."""
    type_names = {float: "float", int: "int", bool: "bool", str: "str"}
    return {
        "ABSENT_ETAG": ABSENT_ETAG,
        "CAPABILITY_MATRIX": {
            engine: {key: list(values) for key, values in sorted(cells.items())}
            for engine, cells in sorted(CAPABILITY_MATRIX.items())
        },
        "ENGINE_RUNNER": dict(sorted(ENGINE_RUNNER.items())),
        "MESH_SETTINGS": {
            engine: {key: type_names[kind] for key, kind in sorted(keys.items())}
            for engine, keys in sorted(MESH_SETTINGS_TABLE.items())
        },
        "MESH_SETTING_STRING_VALUES": {
            key: list(values) for key, values in sorted(MESH_SETTING_STRING_VALUES.items())
        },
        "PATH_FIELD_KINDS": dict(sorted(PATH_FIELD_KINDS.items())),
        "PROTOCOL_ERROR_CONDITIONS": {
            condition: int(code) for condition, code in sorted(PROTOCOL_ERROR_CONDITIONS.items())
        },
        "PRIMITIVE_PARAMS": {
            primitive_type: {
                "optional": sorted(rule.optional),
                "required": sorted(rule.required),
            }
            for primitive_type, rule in sorted(PRIMITIVE_PARAM_TABLE.items())
        },
        "TRANSFORM_REQUIRED_FIELDS": {
            transform_type: list(fields)
            for transform_type, fields in sorted(TRANSFORM_REQUIRED_FIELDS.items())
        },
    }


# Tables a client needs to validate edits before dispatch and that no generated
# type can express. ``export`` writes them as the ``x-emengine-constants``
# annotation of ``wire.schema.json`` and the codegen emits each as an
# ``as const`` object, so they are never copied by hand (CD-062).
WIRE_CONSTANTS: Final[Mapping[str, Any]] = MappingProxyType(_wire_constants())

WIRE_TYPES: Final[Mapping[str, Any]] = MappingProxyType(
    {
        "HealthParams": HealthParams,
        "HealthRuntimes": HealthRuntimes,
        "HealthResult": HealthResult,
        "ProjectCreateParams": ProjectCreateParams,
        "ProjectCreateResult": ProjectCreateResult,
        "ProjectLoadParams": ProjectLoadParams,
        "ProjectLoadResult": ProjectLoadResult,
        "ModuleSaveParams": ModuleSaveParams,
        "ModuleSaveResult": ModuleSaveResult,
        "ProjectValidateParams": ProjectValidateParams,
        "ProjectValidateResult": ProjectValidateResult,
        "GeometryBuildParams": GeometryBuildParams,
        "GeometryBuildResult": GeometryBuildResult,
        "MeshPreviewParams": MeshPreviewParams,
        "MeshPreviewResult": MeshPreviewResult,
        "EdaImportParams": EdaImportParams,
        "EdaImportResult": EdaImportResult,
        "SolveStartParams": SolveStartParams,
        "SolveStartResult": SolveStartResult,
        "SolveCancelParams": SolveCancelParams,
        "SolveCancelResult": SolveCancelResult,
        "RunsListParams": RunsListParams,
        "RunsListResult": RunsListResult,
        "ResultsLoadParams": ResultsLoadParams,
        "SparamPayload": SparamPayload,
        "RadiationPayload": RadiationPayload,
        "FieldSlicePayload": FieldSlicePayload,
        "SarPayload": SarPayload,
        "EmcPayload": EmcPayload,
        "ResultsPayload": ResultsPayload,
        "PackagesListParams": PackagesListParams,
        "PackagesListResult": PackagesListResult,
        "PackagesInstallParams": PackagesInstallParams,
        "PackagesInstallResult": PackagesInstallResult,
        "SolveEventParams": SolveEventParams,
        "ProjectDiagnosticsParams": ProjectDiagnosticsParams,
        "GeometryUpdatedParams": GeometryUpdatedParams,
        "JsonRpcErrorData": JsonRpcErrorData,
        "JsonRpcError": JsonRpcError,
        "JsonRpcErrorResponse": JsonRpcErrorResponse,
    }
)

__all__ = [
    "HOST_PATH_JSON_PATTERN",
    "PROJECT_NAME_JSON_PATTERN",
    "PATH_FIELD_KINDS",
    "ProjectPath",
    "HostPath",
    "validate_host_path",
    "validate_wire_path",
    "DomainProfile",
    "EdaFormat",
    "ModuleName",
    "MODULE_NAMES",
    "MODULE_MODELS",
    "MODULE_FILES",
    "validate_module_payload",
    "ResultsQuery",
    "RESULTS_QUERIES",
    "SlicePlane",
    "Etag",
    "ABSENT_ETAG",
    "ProjectName",
    "WIRE_CONSTANTS",
    "HealthParams",
    "HealthRuntimes",
    "HealthResult",
    "ProjectCreateParams",
    "ProjectCreateResult",
    "ProjectLoadParams",
    "ProjectLoadResult",
    "ModuleSaveParams",
    "ModuleSaveResult",
    "ProjectValidateParams",
    "ProjectValidateResult",
    "GeometryBuildParams",
    "GeometryBuildResult",
    "MeshPreviewParams",
    "MeshPreviewResult",
    "EdaImportParams",
    "EdaImportResult",
    "SolveStartParams",
    "SolveStartResult",
    "SolveCancelParams",
    "SolveCancelResult",
    "RunsListParams",
    "RunsListResult",
    "ResultsLoadParams",
    "PackagesListParams",
    "PackagesListResult",
    "PackagesInstallParams",
    "PackagesInstallResult",
    "SparamPayload",
    "RadiationPayload",
    "FieldSlicePayload",
    "SarPayload",
    "EmcPayload",
    "ResultsPayload",
    "RESULTS_PAYLOAD_ADAPTER",
    "RESULTS_PAYLOAD_MODELS",
    "validate_results_payload",
    "SolveEventParams",
    "ProjectDiagnosticsParams",
    "GeometryUpdatedParams",
    "ProtocolErrorCode",
    "PROTOCOL_ERROR_CONDITIONS",
    "ALLOWED_ERROR_CODES",
    "JsonRpcErrorData",
    "JsonRpcError",
    "JsonRpcErrorResponse",
    "error_from_exception",
    "MethodSpec",
    "NotificationSpec",
    "METHODS",
    "NOTIFICATIONS",
    "METHOD_NAMES",
    "NOTIFICATION_NAMES",
    "validate_params",
    "validate_result",
    "validate_notification",
    "dump_wire",
    "normalize_face_map",
    "WIRE_TYPES",
]
