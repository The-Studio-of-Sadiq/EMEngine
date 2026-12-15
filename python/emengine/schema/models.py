"""Frozen Pydantic v2 wire and persistence contracts for EMEngine (v1.0.1)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Final, Literal, Optional, TypeVar, Union, get_args

from pydantic import (
    UUID7,
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    GetJsonSchemaHandler,
    WrapSerializer,
    field_validator,
    model_validator,
)
from pydantic.json_schema import JsonSchemaValue

from emengine import SCHEMA_VERSION
from emengine.schema.serialize import FLOAT_DECIMALS, MAX_SAFE_INTEGER

# Every persisted root, ``RunSpec``, ``RunMetadata`` and every event carries
# ``schema_version`` with the default ``"1.0.1"``. A document without the field
# is read as ``"1.0.1"`` (never as "the reader's version"); writers always write
# it (CD-014, CD-063).
SchemaVersion = Literal["1.0.1"]
if get_args(SchemaVersion) != (SCHEMA_VERSION,):
    raise RuntimeError(
        f"SchemaVersion literal {get_args(SchemaVersion)!r} does not match "
        f"emengine.SCHEMA_VERSION {SCHEMA_VERSION!r}"
    )

class _JsonPattern:
    r"""JSON Schema hook adding a ``pattern`` to a string type in any position.

    The Python rule is enforced by a validator next to each use; the pattern is
    the mirror a JSON-Schema-only validator sees. Every exported pattern ends
    in ``$(?!\n)`` so that Python ``re`` (whose ``$`` also matches before a
    trailing newline) and ECMA-262 give the same verdict (CD-042, CD-056).
    """

    def __init__(self, pattern: str) -> None:
        self.pattern = pattern

    def __get_pydantic_json_schema__(
        self, core_schema: Any, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        json_schema = handler(core_schema)
        json_schema["pattern"] = self.pattern
        return json_schema


# The one accepted text form of an id (CD-055): 36 characters, lower-case
# hexadecimal, hyphens after 8, 12, 16 and 20 digits. The JSON pattern also
# fixes the version nibble (7) and the RFC 9562 variant (8, 9, a or b), which
# ``pydantic.UUID7`` checks in Python.
UUID7_JSON_PATTERN: Final[str] = (
    r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$(?!\n)"
)
_UUID_TEXT_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
)


def _require_canonical_uuid_text(value: object) -> object:
    """Reject every spelling of a UUID except the canonical lower-case hyphenated one."""
    if isinstance(value, str):
        if _UUID_TEXT_PATTERN.fullmatch(value) is None:
            raise ValueError(
                "UUID text must be 36 lower-case hexadecimal characters with hyphens "
                "(8-4-4-4-12); upper case, braces, 'urn:uuid:' and unhyphenated forms "
                "are not accepted"
            )
    elif isinstance(value, (bytes, bytearray)):
        raise ValueError("UUID must be given as text, not bytes")
    return value


UuidV7 = Annotated[
    UUID7,
    BeforeValidator(_require_canonical_uuid_text),
    _JsonPattern(UUID7_JSON_PATTERN),
]

INT_KEY_JSON_PATTERN: Final[str] = r"^(0|-?[1-9][0-9]*)$(?!\n)"
_INT_KEY_PATTERN: Final[re.Pattern[str]] = re.compile(r"(0|-?[1-9][0-9]*)")
# ``face_map`` keys are glTF ``_FACE_ID`` values (UNSIGNED_INT, master plan
# 6.3), so they are never negative (CD-052). Tissue labels keep the signed rule.
FACE_ID_JSON_PATTERN: Final[str] = r"^(0|[1-9][0-9]*)$(?!\n)"
_POLYGON_VERTEX_PATTERN: Final[re.Pattern[str]] = re.compile(r"^([xy])(0|[1-9][0-9]*)_m\Z")

_V = TypeVar("_V")


# Windows reserved device names (CD-042). A segment whose stem (the text before
# the first ".", trailing spaces ignored, ASCII case-insensitive) is one of
# these opens a device instead of a file under the project root. The
# alternation is written with explicit character classes and ``\uXXXX`` escapes
# so that Python ``re`` and ECMA-262 read it the same way without flags.
_WINDOWS_DEVICE_ALTERNATION: Final[str] = (
    r"(?:[Cc][Oo][Nn]|[Pp][Rr][Nn]|[Aa][Uu][Xx]|[Nn][Uu][Ll]"
    r"|[Cc][Oo][Mm][0-9\u00b2\u00b3\u00b9]|[Ll][Pp][Tt][0-9\u00b2\u00b3\u00b9]"
    r"|[Cc][Oo][Nn][Ii][Nn]\$|[Cc][Oo][Nn][Oo][Uu][Tt]\$)"
)
_WINDOWS_DEVICE_SEGMENT_PATTERN: Final[re.Pattern[str]] = re.compile(
    _WINDOWS_DEVICE_ALTERNATION + r" *(?:\.|\Z)"
)

# JSON Schema mirror of ``_validate_project_rel_path`` (CD-021, CD-025, CD-042),
# written without ``\s`` or ``.`` wildcards so Python ``re`` and ECMA-262 agree:
# no leading "~", no "/" at either end, no backslash, ":" or character below
# U+0020 anywhere, no empty segment, no segment that ends in "." or " " (this
# covers "." and ".."), and no Windows device-name segment. ``$(?!\n)`` makes
# Python's ``$`` as strict as ECMA-262's.
_REL_PATH_SEGMENT_JSON: Final[str] = (
    r"(?!" + _WINDOWS_DEVICE_ALTERNATION + r" *(?:[./]|$))"
    r"[^/\\:\x00-\x1f]*[^/\\:\x00-\x1f. ]"
)
PROJECT_REL_PATH_JSON_PATTERN: Final[str] = (
    r"^(?!~)" + _REL_PATH_SEGMENT_JSON + r"(?:/" + _REL_PATH_SEGMENT_JSON + r")*$(?!\n)"
)


def _validate_project_rel_path(value: str) -> str:
    """Validate that a path is non-empty, forward-slash-only, and project-relative.

    The rules are platform-independent on purpose: a project written on Linux
    must not carry a path that Windows resolves outside the project root or
    maps onto another file (drive-relative ``X:``, NTFS streams, device names,
    trailing dots or spaces).
    """
    if value == "":
        raise ValueError("file_rel_path must be non-empty")
    if "\x00" in value:
        raise ValueError("file_rel_path must not contain NUL bytes")
    if "\\" in value:
        raise ValueError("file_rel_path must use forward slashes only")
    if value.startswith("/"):
        raise ValueError("file_rel_path must not be absolute (leading '/')")
    if value.startswith("~"):
        raise ValueError("file_rel_path must not start with '~'")
    if len(value) >= 2 and value[1] == ":" and value[0].isascii() and value[0].isalpha():
        raise ValueError("file_rel_path must not contain a drive letter")
    if ":" in value:
        raise ValueError(
            "file_rel_path must not contain ':' (drive-relative paths and NTFS streams)"
        )
    for ch in value:
        if ord(ch) < 0x20:
            raise ValueError(
                f"file_rel_path must not contain control character {ch!r}"
            )
    for segment in value.split("/"):
        if segment in ("", ".", ".."):
            raise ValueError(
                f"file_rel_path contains invalid segment {segment!r} in {value!r}"
            )
        if segment[-1] in (".", " "):
            raise ValueError(
                f"file_rel_path segment {segment!r} must not end in '.' or a space"
            )
        if _WINDOWS_DEVICE_SEGMENT_PATTERN.match(segment) is not None:
            raise ValueError(
                f"file_rel_path segment {segment!r} is a reserved Windows device name"
            )
    return value


# The JSON pattern travels with the type, so every field typed ``ProjectRelPath``
# (``file_rel_path``, ``stackup_ref``, ``Diagnostic.file_rel_path``, the wire and
# run-contract paths) carries it in the exported JSON Schema (CD-047, CD-056).
ProjectRelPath = Annotated[
    str,
    AfterValidator(_validate_project_rel_path),
    _JsonPattern(PROJECT_REL_PATH_JSON_PATTERN),
]

RUN_ID_JSON_PATTERN: Final[str] = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$(?!\n)"
_RUN_ID_EXACT_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}"
)


def _validate_run_id(value: str) -> str:
    """Reject trailing newlines and characters outside the safe run_id segment."""
    if _RUN_ID_EXACT_PATTERN.fullmatch(value) is None:
        raise ValueError(
            f"run_id {value!r} must match ^[A-Za-z0-9][A-Za-z0-9_-]{{0,127}}$ "
            "with no trailing newline"
        )
    return value


# One safe path segment (CD-024). Defined here, not in ``run_contract``, so that
# ``RunMetadata.run_id`` can use it without an import cycle (CD-034, CD-043).
RunId = Annotated[
    str,
    AfterValidator(_validate_run_id),
    _JsonPattern(RUN_ID_JSON_PATTERN),
]

SHA256_HEX_JSON_PATTERN: Final[str] = r"^[0-9a-f]{64}$(?!\n)"
_SHA256_HEX_EXACT_PATTERN: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{64}")


def _validate_sha256_hex(value: str) -> str:
    """Accept exactly 64 lower-case hexadecimal characters (no trailing newline)."""
    if _SHA256_HEX_EXACT_PATTERN.fullmatch(value) is None:
        raise ValueError("sha256 must be exactly 64 lowercase hexadecimal characters")
    return value


Sha256Hex = Annotated[
    str,
    AfterValidator(_validate_sha256_hex),
    _JsonPattern(SHA256_HEX_JSON_PATTERN),
]

# RFC 3339 date-time with a mandatory offset, the form ``model_dump(mode="json")``
# writes. Draft 2020-12 treats ``format: date-time`` as an annotation, so without
# this pattern a JSON-Schema-only validator (a runner shim) accepts a timestamp
# with no offset that the kernel then rejects (CD-020, CD-056).
RFC3339_JSON_PATTERN: Final[str] = (
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]+)?"
    r"(?:Z|[+-][0-9]{2}:[0-9]{2})$(?!\n)"
)
Timestamp = Annotated[AwareDatetime, _JsonPattern(RFC3339_JSON_PATTERN)]

# One safe path segment used as ``<name>/<name>.emengine`` (CD-037). Defined
# here so that ``ProjectManifest.name`` and ``project/create.name`` share one
# rule (CD-057); ``wire`` re-exports it.
PROJECT_NAME_JSON_PATTERN: Final[str] = (
    r'^(?!\.\.?$)(?:[^ \x00-\x1f/\\:*?"<>|][^\x00-\x1f/\\:*?"<>|]{0,126}'
    r'[^ \x00-\x1f/\\:*?"<>|]|[^ \x00-\x1f/\\:*?"<>|])$(?!\n)'
)
_PROJECT_NAME_FORBIDDEN_CHARS: Final[frozenset[str]] = frozenset('/\\:*?"<>|')


def _validate_project_name(value: str) -> str:
    """Validate a project name safe for use as a directory and manifest filename."""
    if not isinstance(value, str):
        raise ValueError(f"project name must be str, got {type(value).__name__}")
    if value == "" or len(value) > 128:
        raise ValueError("project name length must be between 1 and 128 characters")
    if value[0] == " " or value[-1] == " ":
        raise ValueError("project name must not have a leading or trailing space")
    if value in (".", ".."):
        raise ValueError(f"project name must not be {value!r}")
    for ch in value:
        if ord(ch) < 32 or ch in _PROJECT_NAME_FORBIDDEN_CHARS:
            raise ValueError(f"project name contains forbidden character {ch!r}")
    return value


ProjectName = Annotated[
    str,
    AfterValidator(_validate_project_name),
    Field(
        min_length=1,
        max_length=128,
        json_schema_extra={"pattern": PROJECT_NAME_JSON_PATTERN},
    ),
]

# The nine unit suffixes of the expression language (master plan 5.3). The
# factor table is ``expression.UNIT_FACTORS``; an import guard there keeps the
# two lists equal.
UNIT_SUFFIXES: Final[tuple[str, ...]] = (
    "mm", "um", "cm", "in", "mil", "kHz", "MHz", "GHz", "deg",
)
_UNIT_SUFFIXED_LITERAL_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"(?<![A-Za-z0-9_.])(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?[ \t]*"
    r"(?:" + "|".join(UNIT_SUFFIXES) + r")(?![A-Za-z0-9_])"
)


def _reject_blank_expression(value: str) -> str:
    """An expression string must hold at least one non-blank character (CD-017, CD-049)."""
    if value.strip() == "":
        raise ValueError("expression string must be non-empty")
    return value


ExpressionText = Annotated[str, Field(min_length=1), AfterValidator(_reject_blank_expression)]
NumberOrExpression = Union[float, ExpressionText]


def _require_kind_in_json_schema(schema: dict[str, Any]) -> None:
    """Require the discriminator field ``kind`` in a generated JSON Schema.

    Draft 2020-12 ignores ``discriminator``, and a field with a default is not
    ``required`` in a validation-mode schema, so without this hook a member of a
    ``kind``-discriminated union validates in JSON Schema (and is typed
    ``kind?:`` in TypeScript) without the tag that Pydantic requires.
    """
    required = schema.setdefault("required", [])
    if "kind" not in required:
        required.append("kind")


def _append_all_of(schema: dict[str, Any], rule: dict[str, Any]) -> None:
    """Append one ``allOf`` member to a generated JSON Schema."""
    schema.setdefault("allOf", []).append(rule)


def normalize_int_keys(value: object) -> object:
    """Normalize integer or canonical decimal-string mapping keys to ``int``."""
    if not isinstance(value, Mapping):
        return value
    normalized: dict[int, object] = {}
    for raw_key, item_value in value.items():
        if isinstance(raw_key, bool):
            raise ValueError(f"Mapping key cannot be bool: {raw_key!r}")
        if isinstance(raw_key, int):
            int_key = raw_key
        elif isinstance(raw_key, str):
            if _INT_KEY_PATTERN.fullmatch(raw_key) is None:
                raise ValueError(
                    f"Invalid integer string key {raw_key!r}; expected canonical decimal integer"
                )
            int_key = int(raw_key)
        else:
            raise ValueError(
                f"Invalid mapping key {raw_key!r} of type {type(raw_key).__name__}"
            )
        if int_key in normalized:
            raise ValueError(f"Duplicate integer key after normalization: {int_key}")
        normalized[int_key] = item_value
    return normalized


def normalize_face_id_keys(value: object) -> object:
    """Normalize ``face_map`` keys to ``int`` and reject negative face ids (CD-052)."""
    normalized = normalize_int_keys(value)
    if isinstance(normalized, dict):
        negative = sorted(key for key in normalized if key < 0)
        if negative:
            raise ValueError(
                f"face_map key {negative[0]} is negative; a face id is an unsigned integer"
            )
    return normalized


class _IntKeyMapSchema:
    """JSON Schema hook adding canonical integer propertyNames pattern."""

    def __init__(self, pattern: str = INT_KEY_JSON_PATTERN) -> None:
        self.pattern = pattern

    def __get_pydantic_json_schema__(
        self, core_schema: Any, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        json_schema = handler(core_schema)
        json_schema["propertyNames"] = {"pattern": self.pattern}
        return json_schema


IntKeyMap = Annotated[
    dict[int, _V],
    BeforeValidator(normalize_int_keys),
    WrapSerializer(
        lambda value, handler: {str(key): item for key, item in handler(value).items()},
        when_used="json",
    ),
    _IntKeyMapSchema(),
]


class EMEngineModel(BaseModel):
    """Shared base model rejecting unknown fields and non-finite floats."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


@dataclass(frozen=True)
class PrimitiveParamRule:
    """Allowed and required parameter keys for a geometry primitive type."""

    required: frozenset[str]
    optional: frozenset[str] = frozenset()


PRIMITIVE_PARAM_TABLE: Final[dict[str, PrimitiveParamRule]] = {
    "box": PrimitiveParamRule(
        required=frozenset({"size_x_m", "size_y_m", "size_z_m"}),
        optional=frozenset({"center_x_m", "center_y_m", "center_z_m"}),
    ),
    "cylinder": PrimitiveParamRule(
        required=frozenset({"radius_m", "height_m"}),
        optional=frozenset({"center_x_m", "center_y_m", "center_z_m"}),
    ),
    "cone": PrimitiveParamRule(
        required=frozenset({"radius_bottom_m", "radius_top_m", "height_m"}),
        optional=frozenset({"center_x_m", "center_y_m", "center_z_m"}),
    ),
    "sphere": PrimitiveParamRule(
        required=frozenset({"radius_m"}),
        optional=frozenset({"center_x_m", "center_y_m", "center_z_m"}),
    ),
    "wire_segment": PrimitiveParamRule(
        required=frozenset(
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
        optional=frozenset(),
    ),
    "polygon_extrude": PrimitiveParamRule(
        required=frozenset({"height_m"}),
        optional=frozenset({"z_base_m"}),
    ),
}

_PALACE_MESH_SETTINGS: Final[dict[str, type]] = {
    "max_element_size_m": float,
    "min_element_size_m": float,
    "elements_per_wavelength": float,
    "element_order": int,
    "amr_max_passes": int,
    "amr_tolerance": float,
}

MESH_SETTINGS_TABLE: Final[dict[str, dict[str, type]]] = {
    "emerge": {
        "max_element_size_m": float,
        "min_element_size_m": float,
        "elements_per_wavelength": float,
        "element_order": int,
        "amr_max_passes": int,
        "amr_delta_s": float,
        "curvature_refinement": bool,
    },
    "openems": {
        "cells_per_wavelength": float,
        "max_cell_size_m": float,
        "min_cell_size_m": float,
        "grading_ratio": float,
        "thirds_rule": bool,
        "end_criteria_db": float,
        "max_timesteps": int,
        "coordinate_system": str,
    },
    "nec2c": {
        "segments_per_wavelength": float,
        "min_segments_per_wire": int,
    },
    "palace_local": dict(_PALACE_MESH_SETTINGS),
    "palace_ssh": dict(_PALACE_MESH_SETTINGS),
}

# Closed value lists of string-typed mesh settings (CD-053). Master plan
# section 4 names the two openEMS mesh types.
MESH_SETTING_STRING_VALUES: Final[dict[str, tuple[str, ...]]] = {
    "coordinate_system": ("cartesian", "cylindrical"),
}

_ALL_GEOMETRY_KINDS: Final[tuple[str, ...]] = (
    "primitive", "boolean", "transform", "import_cad", "import_eda",
)
_ALL_PRIMITIVE_TYPES: Final[tuple[str, ...]] = (
    "box", "cylinder", "cone", "sphere", "wire_segment", "polygon_extrude",
)
_PALACE_CAPABILITY: Final[dict[str, tuple[str, ...]]] = {
    "analysis_types": ("driven_frequency", "time_domain_broadband", "eigenmode"),
    "geometry_kinds": _ALL_GEOMETRY_KINDS,
    "primitive_types": _ALL_PRIMITIVE_TYPES,
    "material_kinds": ("pec", "pmc", "isotropic", "sheet_impedance"),
    "port_kinds": ("waveport", "lumped_port", "plane_wave"),
}

# Master plan section 4.1 "Normative Solver Capability Matrix", written with the
# contract's own literals (CD-053). ``project/validate`` enforces it; a
# combination outside it is ``UNSUPPORTED_FEATURE``. Two cells of the plan have
# no literal and are not represented: "dispersive via frequency table" (emerge)
# and "finite-conductivity wires" (nec2c); see CD-051 and CD-053.
CAPABILITY_MATRIX: Final[dict[str, dict[str, tuple[str, ...]]]] = {
    "emerge": {
        "analysis_types": ("driven_frequency", "eigenmode"),
        "geometry_kinds": _ALL_GEOMETRY_KINDS,
        "primitive_types": _ALL_PRIMITIVE_TYPES,
        "material_kinds": ("pec", "pmc", "isotropic", "sheet_impedance"),
        "port_kinds": ("waveport", "lumped_port", "plane_wave"),
    },
    "openems": {
        "analysis_types": ("time_domain_broadband",),
        "geometry_kinds": _ALL_GEOMETRY_KINDS + ("voxel_phantom",),
        "primitive_types": _ALL_PRIMITIVE_TYPES,
        "material_kinds": (
            "pec", "pmc", "isotropic", "dispersive_debye", "dispersive_cole_cole",
        ),
        "port_kinds": ("lumped_port", "waveport", "plane_wave"),
    },
    "nec2c": {
        "analysis_types": ("driven_frequency",),
        "geometry_kinds": ("primitive",),
        "primitive_types": ("wire_segment",),
        "material_kinds": ("pec",),
        "port_kinds": ("voltage_gap_wire", "plane_wave"),
    },
    "palace_local": dict(_PALACE_CAPABILITY),
    "palace_ssh": dict(_PALACE_CAPABILITY),
}


class UnitsDisplayConfig(EMEngineModel):
    """Display unit preferences for UI presentation only."""

    length: Literal["m", "cm", "mm", "um", "mil", "in"] = "mm"
    frequency: Literal["Hz", "kHz", "MHz", "GHz"] = "GHz"
    angle: Literal["rad", "deg"] = "deg"


class ProjectManifest(EMEngineModel):
    """Root manifest stored in ``<project_name>.emengine``."""

    schema_version: SchemaVersion = SCHEMA_VERSION
    project_id: UuidV7
    name: ProjectName
    domain_profile: Literal["rf_3d", "pcb_rfic", "bio_sar", "emc_emi"]
    active_solver: Literal["emerge", "openems", "nec2c", "palace_local", "palace_ssh"]
    units_display: UnitsDisplayConfig = Field(default_factory=UnitsDisplayConfig)
    created_at: Timestamp


class ParameterEntry(EMEngineModel):
    """Single parametric variable definition and its evaluated SI value.

    ``name`` and ``expression`` are free strings in the schema on purpose: the
    CD-026 name and length rules are checked by the expression evaluator and
    reported as ``PARAM_SYNTAX`` diagnostics, not as ``SCHEMA_INVALID`` (CD-057).
    ``evaluated_si`` is the value of ``expression`` rounded to 12 decimals
    (CD-059). ``display_unit`` is a display label; ``""`` means dimensionless.
    """

    id: UuidV7
    name: str
    expression: str
    evaluated_si: float
    display_unit: str
    description: str = ""


class ParameterTable(EMEngineModel):
    """Root container for ``01_Geometry/parameters.json``."""

    schema_version: SchemaVersion = SCHEMA_VERSION
    parameters: list[ParameterEntry] = Field(default_factory=list)


class BoundingBoxSI(EMEngineModel):
    """Axis-aligned 3D bounding box in SI metres (``min_m <= max_m`` on every axis)."""

    min_m: tuple[float, float, float]
    max_m: tuple[float, float, float]

    @model_validator(mode="after")
    def _validate_ordering(self) -> BoundingBoxSI:
        for axis, (low, high) in zip("xyz", zip(self.min_m, self.max_m)):
            if low > high:
                raise ValueError(
                    f"min_m must not exceed max_m on the {axis} axis ({low} > {high})"
                )
        return self


def _add_semantic_tag_rule_to_json_schema(schema: dict[str, Any]) -> None:
    """Mirror the CD-008 rule: ``selector_kind='semantic_tag'`` needs a non-empty tag."""
    _append_all_of(
        schema,
        {
            "if": {
                "properties": {"selector_kind": {"const": "semantic_tag"}},
                "required": ["selector_kind"],
            },
            "then": {
                "properties": {"semantic_tag": {"type": "string", "minLength": 1}},
                "required": ["semantic_tag"],
            },
        },
    )


class TopologicalRef(EMEngineModel):
    """Persistent reference to a topological entity on a geometry node."""

    node_id: UuidV7
    selector_kind: Literal["semantic_tag", "geometric_signature"]
    semantic_tag: Optional[str] = None
    centroid_si: tuple[float, float, float]
    normal_si: tuple[float, float, float]
    area_si: float

    model_config = ConfigDict(json_schema_extra=_add_semantic_tag_rule_to_json_schema)

    @model_validator(mode="after")
    def _validate_semantic_tag(self) -> TopologicalRef:
        if self.selector_kind == "semantic_tag":
            if not isinstance(self.semantic_tag, str) or self.semantic_tag.strip() == "":
                raise ValueError(
                    "semantic_tag must be a non-empty string when selector_kind is 'semantic_tag'"
                )
        return self


FaceMap = Annotated[
    dict[int, TopologicalRef],
    BeforeValidator(normalize_face_id_keys),
    WrapSerializer(
        lambda value, handler: {str(key): item for key, item in handler(value).items()},
        when_used="json",
    ),
    _IntKeyMapSchema(FACE_ID_JSON_PATTERN),
]


class GeometryNodeBase(EMEngineModel):
    """Common attributes shared by all geometry DAG nodes.

    ``kind`` is the union discriminator: every concrete node type requires it
    in the generated JSON Schema and TypeScript (CD-043), as Pydantic does.
    """

    model_config = ConfigDict(json_schema_extra=_require_kind_in_json_schema)

    id: UuidV7
    name: str
    material_id: Optional[UuidV7] = None
    visible: bool = True
    priority: int = 0


class PrimitiveNode(GeometryNodeBase):
    """Parametric 3D geometry primitive in SI metres.

    Coordinate conventions:
    - ``box`` is centred on ``center_*`` (omitted ``center_*`` means ``0.0``).
    - ``cylinder`` and ``cone`` have their axis along ``+Z`` with ``center_*``
      at the centre of the base face (omitted ``center_*`` means ``0.0``).
    - ``sphere`` is centred on ``center_*`` (omitted ``center_*`` means ``0.0``).
    - ``polygon_extrude`` defines vertices ``x<i>_m``, ``y<i>_m`` in the XY
      plane at ``z_base_m`` (default ``0.0``), extruded along ``+Z`` by ``height_m``.
    """

    kind: Literal["primitive"] = "primitive"
    primitive_type: Literal[
        "box", "cylinder", "cone", "sphere", "wire_segment", "polygon_extrude"
    ]
    params: dict[str, Union[float, str]]

    @field_validator("params", mode="before")
    @classmethod
    def _reject_bool_and_empty_str_params(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        for key, raw_val in value.items():
            if isinstance(raw_val, bool):
                raise ValueError(f"Parameter {key!r} must not be a boolean")
            if isinstance(raw_val, str) and raw_val.strip() == "":
                raise ValueError(
                    f"Parameter {key!r} expression string must be non-empty"
                )
        return value

    @model_validator(mode="after")
    def _validate_primitive_params(self) -> PrimitiveNode:
        rule = PRIMITIVE_PARAM_TABLE[self.primitive_type]
        allowed_static = rule.required | rule.optional

        for req_key in sorted(rule.required):
            if req_key not in self.params:
                raise ValueError(
                    f"Missing required parameter {req_key!r} for primitive_type {self.primitive_type!r}"
                )

        x_indices: set[int] = set()
        y_indices: set[int] = set()
        is_polygon = self.primitive_type == "polygon_extrude"

        for key in self.params:
            if key in allowed_static:
                continue
            if is_polygon:
                match = _POLYGON_VERTEX_PATTERN.fullmatch(key)
                if match is not None:
                    axis, idx_str = match.group(1), match.group(2)
                    idx = int(idx_str)
                    if axis == "x":
                        x_indices.add(idx)
                    else:
                        y_indices.add(idx)
                    continue
            raise ValueError(
                f"Unknown parameter {key!r} for primitive_type {self.primitive_type!r}"
            )

        if is_polygon:
            if x_indices != y_indices:
                lone_x = sorted(x_indices - y_indices)
                lone_y = sorted(y_indices - x_indices)
                if lone_x:
                    raise ValueError(
                        f"polygon_extrude parameter 'x{lone_x[0]}_m' is missing matching 'y{lone_x[0]}_m'"
                    )
                raise ValueError(
                    f"polygon_extrude parameter 'y{lone_y[0]}_m' is missing matching 'x{lone_y[0]}_m'"
                )
            vertex_count = len(x_indices)
            if vertex_count < 3:
                raise ValueError(
                    f"polygon_extrude requires at least 3 vertices, got {vertex_count}"
                )
            if x_indices != set(range(vertex_count)):
                raise ValueError(
                    "polygon_extrude vertex indices must be contiguous from 0 to N-1"
                )

        return self


class BooleanNode(GeometryNodeBase):
    """Boolean CSG operation combining target and tool geometry nodes."""

    kind: Literal["boolean"] = "boolean"
    operation: Literal["union", "cut", "intersect"]
    target_id: UuidV7
    tool_ids: list[UuidV7]


# Fields each ``transform_type`` needs (CD-049). ``mirror`` has no defined
# data in 1.0.1 (deferred), so it requires nothing here.
TRANSFORM_REQUIRED_FIELDS: Final[dict[str, tuple[str, ...]]] = {
    "translate": ("translation_m",),
    "rotate": ("rotation_axis", "rotation_angle_deg"),
    "mirror": (),
    "linear_array": ("array_count", "array_spacing_m"),
}
_TRANSFORM_FIELD_JSON_TYPES: Final[dict[str, Any]] = {
    "translation_m": "array",
    "rotation_axis": "array",
    "rotation_angle_deg": ["number", "string"],
    "array_count": "integer",
    "array_spacing_m": "array",
}


def _add_transform_rules_to_json_schema(schema: dict[str, Any]) -> None:
    """Require ``kind`` and mirror the CD-049 per-``transform_type`` field rule."""
    _require_kind_in_json_schema(schema)
    for transform_type, fields in TRANSFORM_REQUIRED_FIELDS.items():
        if not fields:
            continue
        _append_all_of(
            schema,
            {
                "if": {
                    "properties": {"transform_type": {"const": transform_type}},
                    "required": ["transform_type"],
                },
                "then": {
                    "properties": {
                        name: {"type": _TRANSFORM_FIELD_JSON_TYPES[name]} for name in fields
                    },
                    "required": list(fields),
                },
            },
        )


class TransformNode(GeometryNodeBase):
    """Geometric transformation or linear array applied to a target node.

    Conventions (CD-048, CD-049):
    - ``translate`` moves the target by ``translation_m``.
    - ``rotate`` turns the target about the line through the world origin
      ``(0, 0, 0)`` along ``rotation_axis`` (any non-zero length), by the
      right-hand rule. ``rotation_angle_deg`` is in degrees whether it is a
      number or an expression: the number an expression evaluates to is taken
      as degrees with no conversion, so a unit suffix is rejected in it (the
      language turns ``90deg`` into radians) and a referenced parameter that
      holds radians must be written ``theta*180/pi``.
    - ``linear_array`` is the union of ``array_count`` instances; instance
      ``k`` (``0 .. array_count-1``) is the target moved by ``k * array_spacing_m``.
    - ``mirror`` has no plane data in 1.0.1; ``project/validate`` answers
      ``UNSUPPORTED_FEATURE`` for it until the plane is defined.
    """

    model_config = ConfigDict(json_schema_extra=_add_transform_rules_to_json_schema)

    kind: Literal["transform"] = "transform"
    target_id: UuidV7
    transform_type: Literal["translate", "rotate", "mirror", "linear_array"]
    translation_m: Optional[
        tuple[NumberOrExpression, NumberOrExpression, NumberOrExpression]
    ] = None
    rotation_axis: Optional[tuple[float, float, float]] = None
    rotation_angle_deg: Optional[NumberOrExpression] = None
    array_count: Optional[int] = Field(default=None, ge=1)
    array_spacing_m: Optional[
        tuple[NumberOrExpression, NumberOrExpression, NumberOrExpression]
    ] = None

    @field_validator("rotation_angle_deg")
    @classmethod
    def _reject_unit_suffix_in_degrees(cls, value: object) -> object:
        if isinstance(value, str) and _UNIT_SUFFIXED_LITERAL_PATTERN.search(value):
            raise ValueError(
                "rotation_angle_deg is in degrees: its expression must not use a unit "
                "suffix (write 90, not 90deg)"
            )
        return value

    @model_validator(mode="after")
    def _validate_transform_fields(self) -> TransformNode:
        missing = [
            name
            for name in TRANSFORM_REQUIRED_FIELDS[self.transform_type]
            if getattr(self, name) is None
        ]
        if missing:
            raise ValueError(
                f"transform_type {self.transform_type!r} requires {', '.join(missing)}"
            )
        # Judged on the value the file holds (CD-009 rounding), so an axis such
        # as (1e-13, 0, 0) that is written as (0, 0, 0) is refused here too.
        if self.transform_type == "rotate" and self.rotation_axis is not None and all(
            round(component, FLOAT_DECIMALS) == 0.0 for component in self.rotation_axis
        ):
            raise ValueError(
                "rotation_axis must not be the zero vector (every component rounds "
                "to 0 at 12 decimal places)"
            )
        return self


class ImportCadNode(GeometryNodeBase):
    """External 3D CAD file import node (STEP, IGES, STL)."""

    kind: Literal["import_cad"] = "import_cad"
    format: Literal["step", "iges", "stl"]
    file_rel_path: ProjectRelPath
    scale_to_m: float = 1.0


class ImportEdaNode(GeometryNodeBase):
    """2.5D layered EDA board or layout import node (KiCad, GDSII)."""

    kind: Literal["import_eda"] = "import_eda"
    format: Literal["kicad_pcb", "gdsii"]
    file_rel_path: ProjectRelPath
    # Project-relative path of the stackup file this import uses (CD-047).
    stackup_ref: Optional[ProjectRelPath] = None
    conductors_as_sheets: bool = True
    sheet_thickness_override_m: Optional[float] = None


class VoxelPhantomNode(GeometryNodeBase):
    """3D voxelized bio-electromagnetic phantom import node."""

    kind: Literal["voxel_phantom"] = "voxel_phantom"
    format: Literal["nifti", "hdf5", "raw"]
    file_rel_path: ProjectRelPath
    voxel_pitch_m: tuple[float, float, float]
    tissue_material_map: IntKeyMap[UuidV7]


GeometryNode = Annotated[
    Union[
        PrimitiveNode,
        BooleanNode,
        TransformNode,
        ImportCadNode,
        ImportEdaNode,
        VoxelPhantomNode,
    ],
    Field(discriminator="kind"),
]


class GeometryDAG(EMEngineModel):
    """Root container for ``01_Geometry/geometry.json``."""

    schema_version: SchemaVersion = SCHEMA_VERSION
    nodes: list[GeometryNode] = Field(default_factory=list)


class PoleSpec(EMEngineModel):
    """Single Debye or Cole-Cole dispersive relaxation pole."""

    delta_eps: float
    tau_s: float
    alpha: float = 0.0


class MaterialSpec(EMEngineModel):
    """Electromagnetic and thermal material definition in SI units.

    Meaning of the shared fields per ``kind`` (CD-031, CD-051):
    - ``dispersive_debye`` / ``dispersive_cole_cole``: ``eps_r`` is the
      high-frequency limit (eps_infinity) and ``sigma_s_m`` the static ionic
      conductivity; ``eps(w) = eps_r + sum(delta_eps / (1 + (j w tau_s)^(1 - alpha)))
      - j sigma_s_m / (w eps0)``.
    - ``sheet_impedance``: ``sigma_s_m`` is the bulk conductivity of the sheet
      metal; the sheet resistance is ``1 / (sigma_s_m * t)`` with the thickness
      ``t`` taken from ``ImportEdaNode.sheet_thickness_override_m`` or, when
      that is null, from the stackup conductor layer the sheet belongs to; a
      sheet with no thickness from either source is ``UNSUPPORTED_FEATURE``
      in ``project/validate``.
    - A frequency table for dispersion (master plan 4.1, emerge) has no field
      in 1.0.1; it is deferred (CD-051).
    """

    id: UuidV7
    name: str
    kind: Literal[
        "pec",
        "pmc",
        "isotropic",
        "dispersive_debye",
        "dispersive_cole_cole",
        "sheet_impedance",
    ]
    eps_r: float = 1.0
    mu_r: float = 1.0
    sigma_s_m: float = 0.0
    tan_d: float = 0.0
    density_kg_m3: Optional[float] = None
    dispersive_poles: list[PoleSpec] = Field(default_factory=list)


class MaterialLibrary(EMEngineModel):
    """Root container for ``02_Materials/materials.json``."""

    schema_version: SchemaVersion = SCHEMA_VERSION
    materials: list[MaterialSpec] = Field(default_factory=list)


class StackupLayer(EMEngineModel):
    """Single physical layer in a multilayer PCB/RFIC stackup."""

    id: UuidV7
    name: str
    kind: Literal["conductor", "dielectric", "via_drill"]
    thickness_m: float
    z_bottom_m: float
    material_id: UuidV7
    source_layer_name: Optional[str] = None


class StackupSpec(EMEngineModel):
    """Root container for ``01_Geometry/stackup.json``."""

    schema_version: SchemaVersion = SCHEMA_VERSION
    layers: list[StackupLayer]


def _add_plane_wave_rule_to_json_schema(schema: dict[str, Any]) -> None:
    """Mirror the CD-006 rule: a ``plane_wave`` port needs both vectors."""
    _append_all_of(
        schema,
        {
            "if": {
                "properties": {"kind": {"const": "plane_wave"}},
                "required": ["kind"],
            },
            "then": {
                "properties": {
                    "incidence_direction_si": {"type": "array"},
                    "polarization_si": {"type": "array"},
                },
                "required": ["incidence_direction_si", "polarization_si"],
            },
        },
    )


class PortSpec(EMEngineModel):
    """Electromagnetic excitation port or plane-wave source.

    A ``plane_wave`` is described by ``incidence_direction_si`` (direction of
    travel) and ``polarization_si`` (direction of the electric field), both
    required for that kind (CD-006). Its ``target`` is still required by the
    frozen model and names a face of the outer domain node (the air box); no
    other data is taken from it, and ``z0_target_ohm`` and ``mode_count`` are
    not used (CD-052).
    """

    model_config = ConfigDict(json_schema_extra=_add_plane_wave_rule_to_json_schema)

    id: UuidV7
    name: str
    kind: Literal["waveport", "lumped_port", "voltage_gap_wire", "plane_wave"]
    target: TopologicalRef
    z0_target_ohm: float = 50.0
    mode_count: int = 1
    voltage_v: float = 1.0
    phase_deg: float = 0.0
    incidence_direction_si: Optional[tuple[float, float, float]] = None
    polarization_si: Optional[tuple[float, float, float]] = None

    @model_validator(mode="after")
    def _validate_plane_wave_vectors(self) -> PortSpec:
        if self.kind == "plane_wave":
            missing: list[str] = []
            if self.incidence_direction_si is None:
                missing.append("incidence_direction_si")
            if self.polarization_si is None:
                missing.append("polarization_si")
            if missing:
                missing_str = ", ".join(missing)
                raise ValueError(
                    f"plane_wave port requires {missing_str}"
                )
        return self


class BoundarySpec(EMEngineModel):
    """Boundary condition specification assigned to topological faces.

    ``impedance`` and ``periodic`` carry no data in 1.0.1 (no surface impedance,
    no paired faces or phase shift). They are deferred (CD-050): a boundary of
    either kind with at least one assigned face is ``UNSUPPORTED_FEATURE`` in
    ``project/validate``; one with no assigned face has no effect.
    """

    id: UuidV7
    name: str
    kind: Literal["pml", "mur_abc", "pec", "pmc", "impedance", "periodic"]
    assigned_faces: list[TopologicalRef] = Field(default_factory=list)
    pml_layers: int = 8


PROBE_POINT_KINDS: Final[tuple[str, ...]] = ("e_field_point", "h_field_point")
PROBE_BOX_KINDS: Final[tuple[str, ...]] = ("field_box_3d", "nf2ff_box", "sar_box")


def _add_probe_rules_to_json_schema(schema: dict[str, Any]) -> None:
    """Mirror the CD-052 rule: point kinds need a position, box kinds need a box."""
    for kinds, field, json_type in (
        (PROBE_POINT_KINDS, "position_si", "array"),
        (PROBE_BOX_KINDS, "bbox_si", "object"),
    ):
        _append_all_of(
            schema,
            {
                "if": {
                    "properties": {"kind": {"enum": list(kinds)}},
                    "required": ["kind"],
                },
                "then": {
                    "properties": {field: {"type": json_type}},
                    "required": [field],
                },
            },
        )


class ProbeSpec(EMEngineModel):
    """Field, radiation, or SAR probe specification.

    A point kind (``e_field_point``, ``h_field_point``) needs ``position_si``;
    a box kind (``field_box_3d``, ``nf2ff_box``, ``sar_box``) needs ``bbox_si``
    (CD-052). ``sar_mass_g`` null on a ``sar_box`` means the averaging mass of
    ``post.sar_averaging`` applies.
    """

    model_config = ConfigDict(json_schema_extra=_add_probe_rules_to_json_schema)

    id: UuidV7
    name: str
    kind: Literal["e_field_point", "h_field_point", "field_box_3d", "nf2ff_box", "sar_box"]
    position_si: Optional[tuple[float, float, float]] = None
    bbox_si: Optional[BoundingBoxSI] = None
    sar_mass_g: Optional[Literal[1, 10]] = None

    @field_validator("sar_mass_g", mode="before")
    @classmethod
    def _validate_sar_mass_g(cls, value: object) -> object:
        """Accept only ``None`` or an exact integer, as ``SarPayload.mass_g`` does (CD-044)."""
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(
                f"sar_mass_g must be an exact integer (1 or 10), got {type(value).__name__}"
            )
        return value

    @model_validator(mode="after")
    def _validate_kind_fields(self) -> ProbeSpec:
        if self.kind in PROBE_POINT_KINDS and self.position_si is None:
            raise ValueError(f"probe kind {self.kind!r} requires position_si")
        if self.kind in PROBE_BOX_KINDS and self.bbox_si is None:
            raise ValueError(f"probe kind {self.kind!r} requires bbox_si")
        return self


class ExcitationBoundarySetup(EMEngineModel):
    """Root container for ``03_Boundaries_Ports/setup.json``."""

    schema_version: SchemaVersion = SCHEMA_VERSION
    ports: list[PortSpec] = Field(default_factory=list)
    boundaries: list[BoundarySpec] = Field(default_factory=list)
    probes: list[ProbeSpec] = Field(default_factory=list)


def _validate_mesh_settings_mapping(
    engine: str, mesh_settings: Mapping[Any, Any]
) -> dict[str, Union[float, int, str, bool]]:
    """Validate and normalize raw ``mesh_settings`` against ``MESH_SETTINGS_TABLE``."""
    allowed = MESH_SETTINGS_TABLE[engine]
    normalized: dict[str, Union[float, int, str, bool]] = {}
    for key, raw_val in mesh_settings.items():
        if not isinstance(key, str):
            raise ValueError(
                f"Mesh setting key {key!r} for engine {engine!r} must be a string"
            )
        if key not in allowed:
            raise ValueError(
                f"Unknown mesh setting {key!r} for engine {engine!r}"
            )
        expected_type = allowed[key]
        if expected_type is bool:
            if not isinstance(raw_val, bool):
                raise ValueError(
                    f"Mesh setting {key!r} for engine {engine!r} must be bool, got {type(raw_val).__name__}"
                )
            normalized[key] = raw_val
        elif expected_type is int:
            if isinstance(raw_val, bool) or not isinstance(raw_val, int):
                raise ValueError(
                    f"Mesh setting {key!r} for engine {engine!r} must be int, got {type(raw_val).__name__}"
                )
            normalized[key] = raw_val
        elif expected_type is float:
            if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)):
                raise ValueError(
                    f"Mesh setting {key!r} for engine {engine!r} must be float or int, got {type(raw_val).__name__}"
                )
            normalized[key] = float(raw_val)
        elif expected_type is str:
            if not isinstance(raw_val, str):
                raise ValueError(
                    f"Mesh setting {key!r} for engine {engine!r} must be str, got {type(raw_val).__name__}"
                )
            allowed_values = MESH_SETTING_STRING_VALUES.get(key)
            if allowed_values is not None and raw_val not in allowed_values:
                raise ValueError(
                    f"Mesh setting {key!r} for engine {engine!r} must be one of "
                    f"{list(allowed_values)!r}, got {raw_val!r}"
                )
            normalized[key] = raw_val
    return normalized


class SolverConfig(EMEngineModel):
    """Root container for ``04_Mesh_Solver/solver.json``.

    Which ``analysis_type`` an ``engine`` supports is ``CAPABILITY_MATRIX``
    (CD-053). ``eigenmode`` has no mode-count setting and no ``results/load``
    payload in 1.0.1; both are deferred (CD-053).
    """

    schema_version: SchemaVersion = SCHEMA_VERSION
    engine: Literal["emerge", "openems", "nec2c", "palace_local", "palace_ssh"]
    analysis_type: Literal["driven_frequency", "eigenmode", "time_domain_broadband"]
    f_start_hz: float
    f_stop_hz: float
    f_points: int
    adaptive_sweep: bool = True
    mesh_settings: dict[str, Union[float, int, str, bool]] = Field(default_factory=dict)
    hardware: dict[str, Union[int, str, None]] = Field(
        default_factory=lambda: {
            "threads": 0,
            "gpu_backend": "auto",
            "ssh_profile_id": None,
        }
    )

    @field_validator("hardware", mode="before")
    @classmethod
    def _reject_bool_hardware_values(cls, value: object) -> object:
        """Reject ``bool`` hardware values: lax validation would store ``True`` as ``1`` (CD-044)."""
        if isinstance(value, Mapping):
            for key, raw_val in value.items():
                if isinstance(raw_val, bool):
                    raise ValueError(
                        f"hardware[{key!r}] must be an integer, a string or null, not a boolean"
                    )
        return value

    @model_validator(mode="before")
    @classmethod
    def _validate_raw_mesh_settings(cls, data: object) -> object:
        if not isinstance(data, Mapping):
            return data
        engine = data.get("engine")
        mesh_settings = data.get("mesh_settings")
        if (
            isinstance(engine, str)
            and engine in MESH_SETTINGS_TABLE
            and isinstance(mesh_settings, Mapping)
        ):
            normalized = _validate_mesh_settings_mapping(engine, mesh_settings)
            return {**data, "mesh_settings": normalized}
        return data

    @model_validator(mode="after")
    def _validate_mesh_settings_after(self) -> SolverConfig:
        # Validation only: the "before" hook already normalized the values, and
        # assigning here would add mesh_settings to model_fields_set.
        _validate_mesh_settings_mapping(self.engine, self.mesh_settings)
        return self


class PostProcessConfig(EMEngineModel):
    """Root container for ``05_PostProcessing/post.json``."""

    schema_version: SchemaVersion = SCHEMA_VERSION
    touchstone_export: bool = True
    smith_chart: bool = True
    nf2ff_3d_pattern: bool = False
    sar_averaging: Optional[Literal["ieee_1528_1g", "ieee_1528_10g"]] = None
    emc_limit_mask: Optional[
        Literal["cispr32_class_a", "cispr32_class_b", "fcc_part15_class_b"]
    ] = None
    measurement_distance_m: float = 3.0


class RunMetadata(EMEngineModel):
    """Provenance and execution summary stored in ``runs/<run_id>/metadata.json``.

    Written once, when the run ends, so only finished runs have one (CD-061).
    ``solver_engine`` is the resolved engine of the run, the same value as
    ``RunSpec.engine``. ``wall_time_s`` and ``peak_rss_mb`` have the bounds of
    the terminal ``complete`` event; ``peak_rss_mb`` is required and is ``null``
    when the kernel could not measure it (CD-057). The file carries no error
    code: the code of a failed run is the code of its last fatal ``error``
    event in ``progress.jsonl`` (CD-061).
    """

    schema_version: SchemaVersion = SCHEMA_VERSION
    run_id: RunId
    timestamp: Timestamp
    solver_engine: Literal["emerge", "openems", "nec2c", "palace_local", "palace_ssh"]
    solver_version: str
    platform: str
    mesh_settings_hash: Optional[str] = None
    status: Literal["completed", "failed", "cancelled", "oom_killed"]
    wall_time_s: float = Field(ge=0.0)
    peak_rss_mb: Optional[float] = Field(ge=0.0)
    exit_code: int


class PackageManifest(EMEngineModel):
    """Signed package metadata for the EMEngine package index."""

    package_id: str
    version: str
    name: str
    kind: Literal[
        "parametric_model", "material_library", "pdk_stackup", "benchmark_case"
    ]
    author: str
    sha256: str
    ed25519_sig: str
    description: str


__all__ = [
    "SCHEMA_VERSION",
    "SchemaVersion",
    "UuidV7",
    "UUID7_JSON_PATTERN",
    "MAX_SAFE_INTEGER",
    "ProjectRelPath",
    "PROJECT_REL_PATH_JSON_PATTERN",
    "RunId",
    "RUN_ID_JSON_PATTERN",
    "Sha256Hex",
    "SHA256_HEX_JSON_PATTERN",
    "Timestamp",
    "RFC3339_JSON_PATTERN",
    "ProjectName",
    "PROJECT_NAME_JSON_PATTERN",
    "UNIT_SUFFIXES",
    "ExpressionText",
    "NumberOrExpression",
    "MESH_SETTING_STRING_VALUES",
    "CAPABILITY_MATRIX",
    "TRANSFORM_REQUIRED_FIELDS",
    "PROBE_POINT_KINDS",
    "PROBE_BOX_KINDS",
    "EMEngineModel",
    "normalize_int_keys",
    "INT_KEY_JSON_PATTERN",
    "FACE_ID_JSON_PATTERN",
    "IntKeyMap",
    "FaceMap",
    "PrimitiveParamRule",
    "PRIMITIVE_PARAM_TABLE",
    "MESH_SETTINGS_TABLE",
    "UnitsDisplayConfig",
    "ProjectManifest",
    "ParameterEntry",
    "ParameterTable",
    "BoundingBoxSI",
    "TopologicalRef",
    "GeometryNodeBase",
    "PrimitiveNode",
    "BooleanNode",
    "TransformNode",
    "ImportCadNode",
    "ImportEdaNode",
    "VoxelPhantomNode",
    "GeometryNode",
    "GeometryDAG",
    "PoleSpec",
    "MaterialSpec",
    "MaterialLibrary",
    "StackupLayer",
    "StackupSpec",
    "PortSpec",
    "BoundarySpec",
    "ProbeSpec",
    "ExcitationBoundarySetup",
    "SolverConfig",
    "PostProcessConfig",
    "RunMetadata",
    "PackageManifest",
]
