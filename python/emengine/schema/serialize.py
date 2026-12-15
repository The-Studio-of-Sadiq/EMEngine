"""Deterministic canonical JSON serialization for EMEngine project files.

Rules enforced by this module:
- Constants: ``FLOAT_DECIMALS = 12``, ``INDENT = 2``, ``ENCODING = "utf-8"``.
- ``to_canonical_data(value)`` returns a new plain-JSON structure
  (``dict``, ``list``, ``str``, ``int``, ``float``, ``bool``, ``None``) without
  mutating the input:
  - Pydantic ``BaseModel`` instances (top-level or nested) are dumped via
    ``model_dump(mode="json")`` and normalized recursively under the same rules.
  - ``bool`` is preserved (checked before ``int``); ``None`` and ``str`` become
    plain ``None`` / ``str``.
  - ``int`` stays an integer and is never coerced to ``float``. An integer
    outside ``-MAX_SAFE_INTEGER .. MAX_SAFE_INTEGER`` (2**53 - 1) raises
    ``SerializationError``: a JavaScript reader would silently read a different
    number (CD-058).
  - ``str`` holding an unpaired surrogate (a value or a mapping key) raises
    ``SerializationError`` naming the path: it cannot be written as UTF-8.
  - ``float`` rejects ``NaN``, ``+inf``, and ``-inf`` with
    ``SerializationError``. Finite floats are rounded to 12 decimal places
    (``round(x, 12)``, not significant figures, per CD-009). Values equal to
    ``0.0`` (including ``-0.0`` and values like ``-1e-13`` that round to
    ``-0.0``) normalize to positive ``0.0``. Floats remain floats (``5.0``
    serializes as ``5.0``, never ``5``).
  - ``dict`` / ``collections.abc.Mapping`` becomes a new ``dict``; every key
    must be a ``str``. Integer keys are NOT silently coerced: callers must
    use ``model_dump(mode="json")`` (e.g. via ``IntKeyMap`` / ``FaceMap``) or
    stringify keys beforehand. A ``str`` subclass key (for example a
    ``(str, Enum)`` member) is written under its underlying text, exactly as a
    string value is; two keys with the same underlying text raise
    ``SerializationError`` instead of silently dropping one entry.
  - ``list`` and ``tuple`` normalize to ``list`` recursively.
  - Any other type (``set``, ``bytes``, ``datetime``, ``UUID``, ``Decimal``,
    ``Path``, arbitrary objects) raises ``SerializationError`` naming the type
    and JSON-pointer-like path (e.g. ``$.a[2].b``).
  - Reference cycles along the active container path raise
    ``SerializationError`` instead of ``RecursionError``.
  - An ``int`` too large for the interpreter to print (more than
    ``sys.get_int_max_str_digits()`` digits) raises ``SerializationError``,
    like every other value that cannot be written.
- ``dumps(value)`` formats with ``sort_keys=True``, ``indent=2``,
  ``ensure_ascii=False`` (literal UTF-8 characters, no ``\\u`` escapes for
  printable non-ASCII), ``allow_nan=False``, and ``separators=(",", ": ")``.
  Line endings are always LF (``\\n``), never CRLF, and the document always
  ends with exactly one trailing ``\\n`` (POSIX text file policy for clean
  diffs).
- ``canonical_bytes(value)`` encodes ``dumps(value)`` as strict UTF-8 without a
  BOM. Unpaired surrogates that cannot be encoded as UTF-8 raise
  ``SerializationError`` (not ``UnicodeEncodeError``). These canonical bytes are
  the byte representation hashed for etags and checksums.
- ``loads(data)`` accepts ``str``, ``bytes``, or ``bytearray``. Byte inputs are
  decoded as strict UTF-8 and reject a UTF-8 BOM or invalid UTF-8 with
  ``SerializationError``. JSON parsing rejects ``NaN``, ``Infinity``,
  ``-Infinity``, overflowing float literals (e.g. ``1e999``), duplicate object
  keys, and malformed JSON with ``SerializationError``. Parsed plain data is
  returned as-is without rounding; a trailing newline on input is optional.
  ``loads`` also rejects what ``canonical_bytes`` cannot write back: a string
  with an unpaired surrogate (for example the escape ``"\\ud800"``) and an
  integer outside the safe range (CD-058).
- ``dumps_line(value)`` is the one-line form used for JSON-lines files
  (``progress.jsonl``, RPC transcripts): the same canonical data, sorted keys,
  separators ``,`` and ``:``, no trailing newline, and U+0085, U+2028 and
  U+2029 written as ``\\uXXXX`` escapes so that a record is one line for every
  line splitter (``str.splitlines``, Node ``readline``). A record ends at LF.
- Idempotence invariant: ``dumps(loads(dumps(x))) == dumps(x)``.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any, Final, NoReturn

from pydantic import BaseModel

FLOAT_DECIMALS: Final[int] = 12
INDENT: Final[int] = 2
ENCODING: Final[str] = "utf-8"
MAX_SAFE_INTEGER: Final[int] = 2**53 - 1

# Characters other than LF/CR that common line splitters treat as a line end
# and that JSON allows unescaped inside a string (CD-058).
_LINE_SEPARATOR_ESCAPES: Final[dict[str, str]] = {
    "\u0085": "\\u0085",
    "\u2028": "\\u2028",
    "\u2029": "\\u2029",
}

_UTF8_BOM_BYTES: Final[bytes] = b"\xef\xbb\xbf"
_UTF8_BOM_STR: Final[str] = "\ufeff"


class SerializationError(ValueError):
    """Raised when an input or JSON payload violates canonical serialization rules."""


def _child_key_path(path: str, key: object) -> str:
    if (
        isinstance(key, str)
        and key != ""
        and all(ch.isalnum() or ch in ("_", "-") for ch in key)
    ):
        return f"{path}.{key}"
    return f"{path}[{key!r}]"


def _check_safe_integer(value: int, path: str) -> None:
    if not -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER:
        raise SerializationError(
            f"Integer of {value.bit_length()} bits is outside the safe range "
            f"+/-{MAX_SAFE_INTEGER} at {path}"
        )


def _check_encodable(text: str, path: str) -> None:
    try:
        text.encode(ENCODING)
    except UnicodeEncodeError as exc:
        raise SerializationError(
            f"String with an unpaired surrogate is not encodable as {ENCODING} at {path}"
        ) from exc


def _normalize(value: object, path: str, active_ids: set[int]) -> object:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        plain = int(value)
        _check_safe_integer(plain, path)
        return plain
    if isinstance(value, str):
        # str.__str__ yields the underlying text even for (str, Enum) mixins,
        # whose own __str__ would return the member name instead.
        text = str.__str__(value)
        _check_encodable(text, path)
        return text
    if isinstance(value, float):
        if not math.isfinite(value):
            raise SerializationError(f"Non-finite float {value!r} at {path}")
        rounded = round(value, FLOAT_DECIMALS)
        if rounded == 0.0:
            return 0.0
        return float(rounded)

    if isinstance(value, BaseModel):
        obj_id = id(value)
        if obj_id in active_ids:
            raise SerializationError(f"Reference cycle detected at {path}")
        active_ids.add(obj_id)
        try:
            try:
                dumped = value.model_dump(mode="json")
            except (ValueError, TypeError, RecursionError) as exc:
                raise SerializationError(
                    f"Failed to dump {type(value).__name__} at {path}: {exc}"
                ) from exc
            return _normalize(dumped, path, active_ids)
        finally:
            active_ids.remove(obj_id)

    if isinstance(value, Mapping):
        obj_id = id(value)
        if obj_id in active_ids:
            raise SerializationError(f"Reference cycle detected at {path}")
        active_ids.add(obj_id)
        try:
            out: dict[str, object] = {}
            for key, item in value.items():
                child_path = _child_key_path(path, key)
                if not isinstance(key, str):
                    raise SerializationError(
                        f"Mapping key must be str, got {type(key).__name__} at {child_path}"
                    )
                # str.__str__, not str(): a (str, Enum) or str-subclass key must be
                # written under the same text as its value form.
                text_key = str.__str__(key)
                _check_encodable(text_key, child_path)
                if text_key in out:
                    raise SerializationError(
                        f"Duplicate mapping key {text_key!r} after normalization at {child_path}"
                    )
                out[text_key] = _normalize(item, child_path, active_ids)
            return out
        finally:
            active_ids.remove(obj_id)

    if isinstance(value, (list, tuple)):
        obj_id = id(value)
        if obj_id in active_ids:
            raise SerializationError(f"Reference cycle detected at {path}")
        active_ids.add(obj_id)
        try:
            return [
                _normalize(item, f"{path}[{idx}]", active_ids)
                for idx, item in enumerate(value)
            ]
        finally:
            active_ids.remove(obj_id)

    raise SerializationError(
        f"Unsupported type {type(value).__name__} at {path}"
    )


def to_canonical_data(value: object) -> object:
    """Return a new plain-JSON structure normalized to canonical EMEngine rules."""
    try:
        return _normalize(value, "$", set())
    except RecursionError as exc:
        raise SerializationError("Structure is nested too deeply at $") from exc


def dumps(value: object) -> str:
    """Serialize ``value`` to deterministic, LF-terminated canonical JSON text."""
    canonical = to_canonical_data(value)
    try:
        text = json.dumps(
            canonical,
            sort_keys=True,
            indent=INDENT,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ": "),
        )
    except (ValueError, RecursionError) as exc:
        # For example an integer above the interpreter's int-to-str digit limit.
        raise SerializationError(f"Value cannot be written as JSON at $: {exc}") from exc
    return text + "\n"


def dumps_line(value: object) -> str:
    """Serialize ``value`` to one line of compact canonical JSON (no trailing newline)."""
    canonical = to_canonical_data(value)
    try:
        text = json.dumps(
            canonical,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (ValueError, RecursionError) as exc:
        raise SerializationError(f"Value cannot be written as JSON at $: {exc}") from exc
    for char, escape in _LINE_SEPARATOR_ESCAPES.items():
        if char in text:
            text = text.replace(char, escape)
    return text


def canonical_bytes(value: object) -> bytes:
    """Serialize ``value`` to deterministic UTF-8 JSON bytes without a BOM."""
    text = dumps(value)
    try:
        return text.encode(ENCODING)
    except UnicodeEncodeError as exc:
        raise SerializationError(
            f"String is not encodable as {ENCODING} at $: {exc}"
        ) from exc


def _reject_constant(token: str) -> NoReturn:
    raise SerializationError(
        f"Non-finite JSON constant {token!r} is not allowed at $"
    )


def _parse_finite_float(token: str) -> float:
    val = float(token)
    if not math.isfinite(val):
        raise SerializationError(
            f"Float literal {token!r} overflows to non-finite value at $"
        )
    return val


def _unique_object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, val in pairs:
        if key in obj:
            raise SerializationError(
                f"Duplicate JSON object key {key!r} at $"
            )
        obj[key] = val
    return obj


def loads(data: str | bytes | bytearray) -> Any:
    """Parse canonical or standard UTF-8 JSON text/bytes, rejecting non-finite numbers and duplicate keys."""
    if isinstance(data, (bytes, bytearray)):
        raw = bytes(data)
        if raw.startswith(_UTF8_BOM_BYTES):
            raise SerializationError("UTF-8 BOM is not allowed at $")
        try:
            text = raw.decode(ENCODING, errors="strict")
        except UnicodeDecodeError as exc:
            raise SerializationError(f"Invalid {ENCODING} bytes at $: {exc}") from exc
    elif isinstance(data, str):
        if data.startswith(_UTF8_BOM_STR):
            raise SerializationError("UTF-8 BOM is not allowed at $")
        text = data
    else:
        raise SerializationError(
            f"Expected str, bytes, or bytearray, got {type(data).__name__} at $"
        )

    try:
        parsed = json.loads(
            text,
            parse_constant=_reject_constant,
            parse_float=_parse_finite_float,
            object_pairs_hook=_unique_object_pairs,
        )
    except SerializationError:
        raise
    except (ValueError, RecursionError) as exc:
        # JSONDecodeError, oversized integer literals, and excessive nesting.
        raise SerializationError(f"Invalid JSON at $: {exc}") from exc
    _check_writable(parsed)
    return parsed


def _check_writable(parsed: object) -> None:
    """Reject parsed values that ``canonical_bytes`` could not write back.

    Iterative on purpose: the document may be nested as deeply as the JSON
    parser allows.
    """
    pending: list[tuple[object, str]] = [(parsed, "$")]
    while pending:
        item, path = pending.pop()
        if isinstance(item, str):
            _check_encodable(item, path)
        elif isinstance(item, bool):
            continue
        elif isinstance(item, int):
            _check_safe_integer(item, path)
        elif isinstance(item, dict):
            for key, child in item.items():
                child_path = _child_key_path(path, key)
                _check_encodable(key, child_path)
                pending.append((child, child_path))
        elif isinstance(item, list):
            pending.extend((child, f"{path}[{idx}]") for idx, child in enumerate(item))


__all__ = [
    "FLOAT_DECIMALS",
    "INDENT",
    "ENCODING",
    "SerializationError",
    "MAX_SAFE_INTEGER",
    "to_canonical_data",
    "dumps",
    "dumps_line",
    "canonical_bytes",
    "loads",
]
