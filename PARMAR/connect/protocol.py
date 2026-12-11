"""Strict, provider-independent message contracts for PARMAR CONNECT.

The validators in this module validate data shape and size only. They are not
an authentication or authorization boundary and must not be used to authorize
provider calls, expose memory, or execute tools.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from datetime import datetime

PROTOCOL_VERSION = "1"
MAX_ENVELOPE_BYTES = 65_536
MAX_NESTING_DEPTH = 8
MAX_JSON_NODES = 2_048
MAX_STRING_LENGTH = 8_192
MAX_SCOPE_COUNT = 32

_REQUEST_REQUIRED = {
    "protocol_version", "request_id", "client_id", "task_type", "payload",
    "context_scopes", "permission_scopes", "deadline",
}
_REQUEST_OPTIONAL = {"correlation_id", "idempotency_key"}
_RESPONSE_REQUIRED = {
    "protocol_version", "request_id", "status", "result", "provenance",
    "usage", "requires_human_approval",
}
_RESPONSE_OPTIONAL = {"error"}
_RESPONSE_STATUSES = {"accepted", "completed", "failed", "cancelled", "blocked"}
_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}\\Z")
_SCOPE_PATTERN = re.compile(r"[a-z][a-z0-9._:-]{0,63}\\Z")
_SECRET_FIELD_PATTERN = re.compile(
    r"(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|"
    r"password|authorization|cookie|private[_-]?key)",
    re.IGNORECASE,
)


class ProtocolValidationError(ValueError):
    """Raised when a CONNECT message violates the canonical data contract."""


def _require_mapping(value: object, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ProtocolValidationError(f"{label} must be an object.")
    if any(not isinstance(key, str) for key in value):
        raise ProtocolValidationError(f"{label} keys must be strings.")
    return value


def _require_keys(
    value: Mapping[str, object],
    required: set[str],
    optional: set[str],
    label: str,
) -> None:
    if required - set(value):
        raise ProtocolValidationError(f"{label} is missing required fields.")
    if set(value) - required - optional:
        raise ProtocolValidationError(f"{label} contains unsupported fields.")


def _require_string(value: object, label: str, *, pattern: re.Pattern[str] | None = None) -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_STRING_LENGTH:
        raise ProtocolValidationError(f"{label} must be a non-empty bounded string.")
    if value.strip() != value or any(ord(char) < 32 for char in value):
        raise ProtocolValidationError(f"{label} contains invalid whitespace or control characters.")
    if pattern is not None and pattern.fullmatch(value) is None:
        raise ProtocolValidationError(f"{label} has an invalid format.")
    return value


def _validate_json_value(value: object, *, label: str) -> object:
    node_count = 0

    def visit(item: object, depth: int) -> object:
        nonlocal node_count
        node_count += 1
        if node_count > MAX_JSON_NODES:
            raise ProtocolValidationError(f"{label} contains too many values.")
        if depth > MAX_NESTING_DEPTH:
            raise ProtocolValidationError(f"{label} is nested too deeply.")
        if item is None or isinstance(item, (bool, int)):
            return item
        if isinstance(item, float):
            if not math.isfinite(item):
                raise ProtocolValidationError(f"{label} contains a non-finite number.")
            return item
        if isinstance(item, str):
            if len(item) > MAX_STRING_LENGTH:
                raise ProtocolValidationError(f"{label} contains an oversized string.")
            return item
        if isinstance(item, Mapping):
            normalized: dict[str, object] = {}
            for key, child in item.items():
                if not isinstance(key, str) or not key or len(key) > 128:
                    raise ProtocolValidationError(f"{label} contains an invalid object key.")
                if _SECRET_FIELD_PATTERN.search(key):
                    raise ProtocolValidationError(f"{label} must not contain credential fields.")
                normalized[key] = visit(child, depth + 1)
            return normalized
        if isinstance(item, (list, tuple)):
            return [visit(child, depth + 1) for child in item]
        raise ProtocolValidationError(f"{label} contains a non-JSON value.")

    return visit(value, 0)


def _validate_envelope_size(value: Mapping[str, object], label: str) -> None:
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        raise ProtocolValidationError(f"{label} is not valid JSON data.") from None
    if len(encoded) > MAX_ENVELOPE_BYTES:
        raise ProtocolValidationError(f"{label} exceeds the maximum envelope size.")


def _validate_scopes(value: object, label: str) -> list[str]:
    if not isinstance(value, (list, tuple)) or len(value) > MAX_SCOPE_COUNT:
        raise ProtocolValidationError(f"{label} must be a bounded list.")
    scopes: list[str] = []
    for item in value:
        scope = _require_string(item, label, pattern=_SCOPE_PATTERN)
        if scope in scopes:
            raise ProtocolValidationError(f"{label} must not contain duplicates.")
        scopes.append(scope)
    return sorted(scopes)


def _validate_deadline(value: object) -> str:
    deadline = _require_string(value, "deadline")
    try:
        parsed = datetime.fromisoformat(deadline.replace("Z", "+00:00"))
    except ValueError:
        raise ProtocolValidationError("deadline must be an ISO-8601 timestamp.") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ProtocolValidationError("deadline must include a timezone.")
    return deadline


def validate_request(value: object) -> dict[str, object]:
    """Validate and normalize a request; does not authenticate or authorize it."""
    request = _require_mapping(value, "request")
    _require_keys(request, _REQUEST_REQUIRED, _REQUEST_OPTIONAL, "request")
    if request["protocol_version"] != PROTOCOL_VERSION:
        raise ProtocolValidationError("Unsupported protocol_version.")

    normalized: dict[str, object] = {
        "protocol_version": PROTOCOL_VERSION,
        "request_id": _require_string(request["request_id"], "request_id", pattern=_ID_PATTERN),
        "client_id": _require_string(request["client_id"], "client_id", pattern=_ID_PATTERN),
        "task_type": _require_string(request["task_type"], "task_type", pattern=_SCOPE_PATTERN),
        "payload": _validate_json_value(_require_mapping(request["payload"], "payload"), label="payload"),
        "context_scopes": _validate_scopes(request["context_scopes"], "context_scopes"),
        "permission_scopes": _validate_scopes(request["permission_scopes"], "permission_scopes"),
        "deadline": _validate_deadline(request["deadline"]),
    }
    for field in ("correlation_id", "idempotency_key"):
        if field in request:
            normalized[field] = _require_string(request[field], field, pattern=_ID_PATTERN)
    _validate_envelope_size(normalized, "request")
    return normalized


def validate_response(value: object) -> dict[str, object]:
    """Validate and normalize a response envelope."""
    response = _require_mapping(value, "response")
    _require_keys(response, _RESPONSE_REQUIRED, _RESPONSE_OPTIONAL, "response")
    if response["protocol_version"] != PROTOCOL_VERSION:
        raise ProtocolValidationError("Unsupported protocol_version.")

    status = _require_string(response["status"], "status")
    if status not in _RESPONSE_STATUSES:
        raise ProtocolValidationError("status is not supported.")
    if not isinstance(response["requires_human_approval"], bool):
        raise ProtocolValidationError("requires_human_approval must be a boolean.")

    normalized: dict[str, object] = {
        "protocol_version": PROTOCOL_VERSION,
        "request_id": _require_string(response["request_id"], "request_id", pattern=_ID_PATTERN),
        "status": status,
        "result": _validate_json_value(_require_mapping(response["result"], "result"), label="result"),
        "provenance": _validate_json_value(_require_mapping(response["provenance"], "provenance"), label="provenance"),
        "usage": _validate_json_value(_require_mapping(response["usage"], "usage"), label="usage"),
        "requires_human_approval": response["requires_human_approval"],
    }
    if "error" in response:
        error = _require_mapping(response["error"], "error")
        _require_keys(error, {"code", "message", "retryable"}, set(), "error")
        if not isinstance(error["retryable"], bool):
            raise ProtocolValidationError("error.retryable must be a boolean.")
        normalized["error"] = {
            "code": _require_string(error["code"], "error.code", pattern=_SCOPE_PATTERN),
            "message": _require_string(error["message"], "error.message"),
            "retryable": error["retryable"],
        }
    if status == "failed" and "error" not in normalized:
        raise ProtocolValidationError("failed responses must include an error.")
    _validate_envelope_size(normalized, "response")
    return normalized


def canonical_json(value: object) -> str:
    """Serialize JSON-compatible data deterministically; this is not a signature."""
    normalized = _validate_json_value(value, label="message")
    try:
        encoded = json.dumps(
            normalized, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
        )
    except (TypeError, ValueError, UnicodeError):
        raise ProtocolValidationError("message is not valid JSON data.") from None
    if len(encoded.encode("utf-8")) > MAX_ENVELOPE_BYTES:
        raise ProtocolValidationError("message exceeds the maximum envelope size.")
    return encoded
