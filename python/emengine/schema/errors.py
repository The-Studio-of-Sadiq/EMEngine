"""Frozen error codes, RFC 6901 diagnostics, and typed exceptions for EMEngine."""

from __future__ import annotations

import enum
from collections.abc import Iterable, Mapping, Sequence
from typing import Annotated, Final, Literal, Optional

from pydantic import ValidationError, field_validator

from emengine.schema.models import EMEngineModel, ProjectRelPath, _JsonPattern

__all__ = [
    "ErrorCode",
    "QuickFix",
    "Diagnostic",
    "JSON_POINTER_JSON_PATTERN",
    "escape_json_pointer_token",
    "loc_to_json_pointer",
    "diagnostics_from_validation_error",
    "EMEngineError",
    "SchemaInvalidError",
]

_UNSET: Final[object] = object()

# RFC 6901 pointer syntax as a JSON Schema pattern (CD-056): empty, or one or
# more "/token" parts where "~" appears only as "~0" or "~1".
JSON_POINTER_JSON_PATTERN: Final[str] = r"^(?:/(?:[^~/]|~[01])*)*$(?!\n)"


class ErrorCode(enum.IntEnum):
    """Frozen JSON-RPC error codes (-32001..-32016) for EMEngine."""

    SCHEMA_INVALID = -32001
    PARAM_SYNTAX = -32002
    PARAM_CYCLE = -32003
    TOPO_REF_UNRESOLVED = -32004
    UNSUPPORTED_FEATURE = -32005
    CAD_BUILD_FAILED = -32006
    MESH_FAILED = -32007
    OOM_RISK = -32008
    PROCESS_KILLED_OOM = -32009
    PROCESS_CRASHED = -32010
    SOLVER_NOT_FOUND = -32011
    SOLVER_DIVERGED = -32012
    SOLVER_CANCELLED = -32013
    SSH_CONNECTION_FAILED = -32014
    PKG_SIGNATURE_INVALID = -32015
    WRITE_CONFLICT = -32016


class QuickFix(EMEngineModel):
    """Machine-identifiable quick-fix action attached to a diagnostic."""

    id: str
    title: str


class Diagnostic(EMEngineModel):
    """Frozen structured validation or runtime diagnostic payload.

    A diagnostic always names a file of the project the request addressed
    (CD-060). A failure that concerns no such file (a request without a
    project, a protocol error, a missing host tool, a package whose signature
    does not verify) is reported with an empty ``diagnostics`` list and the
    text in the error ``message``. A failure of a run as a whole names the
    module that configured it (``solver.json``) with pointer ``""``.
    """

    code: ErrorCode
    severity: Literal["error", "warning", "info"]
    file_rel_path: ProjectRelPath
    json_pointer: Annotated[str, _JsonPattern(JSON_POINTER_JSON_PATTERN)]
    node_id: Optional[str] = None
    message: str
    quick_fix: Optional[QuickFix] = None

    @field_validator("code", mode="before")
    @classmethod
    def _validate_code(cls, value: object) -> ErrorCode:
        """Accept only ``ErrorCode`` members or exact ``int`` codes (no bool/str)."""
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(
                f"ErrorCode must be an integer or ErrorCode member, got {type(value).__name__}"
            )
        return ErrorCode(value)

    @field_validator("json_pointer")
    @classmethod
    def _validate_json_pointer(cls, value: str) -> str:
        """Validate RFC 6901 JSON Pointer syntax."""
        if value != "" and not value.startswith("/"):
            raise ValueError(
                f"json_pointer must be '' or start with '/', got {value!r}"
            )
        idx = 0
        length = len(value)
        while True:
            tilde_pos = value.find("~", idx)
            if tilde_pos == -1:
                break
            if tilde_pos + 1 >= length or value[tilde_pos + 1] not in ("0", "1"):
                raise ValueError(
                    f"json_pointer contains invalid '~' escape in {value!r}"
                )
            idx = tilde_pos + 2
        return value


def escape_json_pointer_token(token: str) -> str:
    """Escape a single RFC 6901 JSON Pointer reference token."""
    return token.replace("~", "~0").replace("/", "~1")


def _descend_segment(cur: object, seg: int | str) -> tuple[str, object] | None:
    """Try descending one ``loc`` segment into ``cur``; return ``(token, next_cur)`` or ``None``."""
    if isinstance(cur, Mapping):
        if isinstance(seg, str):
            if seg in cur:
                return seg, cur[seg]
            return None
        if isinstance(seg, int) and not isinstance(seg, bool):
            if seg in cur:
                return str(seg), cur[seg]
            str_seg = str(seg)
            if str_seg in cur:
                return str_seg, cur[str_seg]
        return None
    if isinstance(cur, (list, tuple)):
        if isinstance(seg, int) and not isinstance(seg, bool) and 0 <= seg < len(cur):
            return str(seg), cur[seg]
        return None
    return None


def _resolve_loc_tokens(
    loc: Sequence[int | str],
    idx: int,
    cur: object,
    final_is_key: bool,
) -> list[str] | None:
    """Backtracking resolver mapping a Pydantic ``loc`` tuple against ``root_input``."""
    if idx == len(loc):
        return []

    seg = loc[idx]

    # (a) Descend into the input structure when the segment addresses an existing entry.
    descended = _descend_segment(cur, seg)
    if descended is not None:
        token, next_cur = descended
        tail = _resolve_loc_tokens(loc, idx + 1, next_cur, final_is_key)
        if tail is not None:
            return [token, *tail]

    # (b) Keep the final segment for "missing" errors where the field/item is absent.
    if idx == len(loc) - 1 and final_is_key:
        if isinstance(cur, Mapping) and isinstance(seg, str):
            return [seg]
        if isinstance(cur, (list, tuple)) and isinstance(seg, int) and not isinstance(seg, bool):
            return [str(seg)]

    # (c) Skip synthetic Pydantic discriminator tags, union member labels, or '[key]'.
    if isinstance(seg, str):
        return _resolve_loc_tokens(loc, idx + 1, cur, final_is_key)

    # (d) Unresolvable segment.
    return None


def _format_pointer(tokens: Sequence[str]) -> str:
    """Format unescaped tokens as an RFC 6901 JSON Pointer."""
    return "".join(f"/{escape_json_pointer_token(token)}" for token in tokens)


def loc_to_json_pointer(
    loc: Sequence[int | str],
    root_input: object = _UNSET,
    *,
    final_is_key: bool = False,
) -> str:
    """Convert a Pydantic error ``loc`` sequence into an RFC 6901 JSON Pointer."""
    if root_input is not _UNSET:
        resolved = _resolve_loc_tokens(loc, 0, root_input, final_is_key)
        if resolved is not None:
            return _format_pointer(resolved)
    return _format_pointer([str(seg) for seg in loc])


def diagnostics_from_validation_error(
    exc: ValidationError,
    file_rel_path: str,
    root_input: object = _UNSET,
    *,
    node_id: str | None = None,
) -> list[Diagnostic]:
    """Build ``Diagnostic`` items from a Pydantic ``ValidationError``."""
    diagnostics: list[Diagnostic] = []
    for err in exc.errors(include_url=False):
        pointer = loc_to_json_pointer(
            err["loc"],
            root_input,
            final_is_key=(err["type"] == "missing"),
        )
        diagnostics.append(
            Diagnostic(
                code=ErrorCode.SCHEMA_INVALID,
                severity="error",
                file_rel_path=file_rel_path,
                json_pointer=pointer,
                node_id=node_id,
                message=err["msg"],
                quick_fix=None,
            )
        )
    return diagnostics


class EMEngineError(Exception):
    """Base typed exception carrying a frozen ``ErrorCode`` and diagnostics."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        diagnostics: Iterable[Diagnostic] = (),
    ) -> None:
        if isinstance(code, bool) or not isinstance(code, int):
            raise ValueError(
                f"ErrorCode must be an integer or ErrorCode member, got {type(code).__name__}"
            )
        coerced_code = ErrorCode(code)
        super().__init__(message)
        self.code: ErrorCode = coerced_code
        self.message: str = message
        self.diagnostics: tuple[Diagnostic, ...] = tuple(diagnostics)

    def __str__(self) -> str:
        return self.message


class SchemaInvalidError(EMEngineError):
    """Typed exception for ``ErrorCode.SCHEMA_INVALID`` validation failures."""

    def __init__(
        self,
        message: str,
        diagnostics: Iterable[Diagnostic] = (),
    ) -> None:
        super().__init__(ErrorCode.SCHEMA_INVALID, message, diagnostics)

    @classmethod
    def from_validation_error(
        cls,
        exc: ValidationError,
        file_rel_path: str,
        root_input: object = _UNSET,
        *,
        node_id: str | None = None,
    ) -> SchemaInvalidError:
        """Create a ``SchemaInvalidError`` from a Pydantic ``ValidationError``."""
        diagnostics = diagnostics_from_validation_error(
            exc,
            file_rel_path,
            root_input,
            node_id=node_id,
        )
        message = f"{len(diagnostics)} schema validation error(s) in {file_rel_path}"
        return cls(message, diagnostics)
