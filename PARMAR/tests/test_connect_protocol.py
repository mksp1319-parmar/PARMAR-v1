import pytest

from PARMAR.connect.protocol import (
    PROTOCOL_VERSION,
    ProtocolValidationError,
    canonical_json,
    validate_request,
    validate_response,
)


def valid_request(**overrides):
    value = {
        "protocol_version": PROTOCOL_VERSION,
        "request_id": "req-123",
        "client_id": "client-abc",
        "task_type": "research.summarize",
        "payload": {"question": "Summarize this public report", "options": {"depth": 2}},
        "context_scopes": ["project.read"],
        "permission_scopes": ["analysis.request"],
        "deadline": "2026-12-12T12:00:00+05:30",
        "correlation_id": "workflow-1",
        "idempotency_key": "idem-1",
    }
    value.update(overrides)
    return value


def valid_response(**overrides):
    value = {
        "protocol_version": PROTOCOL_VERSION,
        "request_id": "req-123",
        "status": "completed",
        "result": {"summary": "Example result"},
        "provenance": {"provider": "test-fixture", "source_count": 1},
        "usage": {"input_units": 10, "output_units": 20},
        "requires_human_approval": False,
    }
    value.update(overrides)
    return value


def test_request_is_normalized_without_claiming_authorization():
    normalized = validate_request(valid_request(context_scopes=["z.read", "a.read"]))
    assert normalized["context_scopes"] == ["a.read", "z.read"]
    assert normalized["permission_scopes"] == ["analysis.request"]
    assert normalized["client_id"] == "client-abc"


@pytest.mark.parametrize(
    "changes",
    [
        {"protocol_version": "2"},
        {"extra": "not allowed"},
        {"client_id": ""},
        {"request_id": "bad id"},
        {"task_type": "Research"},
        {"context_scopes": ["project.read", "project.read"]},
        {"permission_scopes": ["*"]},
        {"deadline": "2026-12-12T12:00:00"},
        {"payload": []},
    ],
)
def test_request_rejects_invalid_contract_fields(changes):
    with pytest.raises(ProtocolValidationError):
        validate_request(valid_request(**changes))


def test_request_rejects_credential_fields_even_when_nested():
    with pytest.raises(ProtocolValidationError, match="credential"):
        validate_request(valid_request(payload={"nested": {"api_key": "secret"}}))


def test_request_rejects_non_finite_numbers_and_non_json_objects():
    with pytest.raises(ProtocolValidationError):
        validate_request(valid_request(payload={"value": float("nan")}))
    with pytest.raises(ProtocolValidationError):
        validate_request(valid_request(payload={"value": object()}))


def test_request_rejects_excessive_depth_and_size():
    nested = {"value": "x"}
    for _ in range(10):
        nested = {"value": nested}
    with pytest.raises(ProtocolValidationError, match="nested"):
        validate_request(valid_request(payload=nested))
    with pytest.raises(ProtocolValidationError, match="oversized string"):
        validate_request(valid_request(payload={"text": "x" * 70_000}))


def test_response_accepts_completed_result_and_preserves_provenance():
    normalized = validate_response(valid_response())
    assert normalized["status"] == "completed"
    assert normalized["provenance"]["provider"] == "test-fixture"


def test_failed_response_requires_structured_error():
    with pytest.raises(ProtocolValidationError, match="include an error"):
        validate_response(valid_response(status="failed"))
    normalized = validate_response(valid_response(
        status="failed",
        error={"code": "provider.unavailable", "message": "Provider unavailable", "retryable": True},
    ))
    assert normalized["error"]["retryable"] is True


def test_response_rejects_unknown_status_and_non_boolean_approval_flag():
    with pytest.raises(ProtocolValidationError):
        validate_response(valid_response(status="success"))
    with pytest.raises(ProtocolValidationError):
        validate_response(valid_response(requires_human_approval="false"))


def test_response_rejects_credential_fields_and_unknown_error_fields():
    with pytest.raises(ProtocolValidationError, match="credential"):
        validate_response(valid_response(usage={"access_token": "secret"}))
    with pytest.raises(ProtocolValidationError):
        validate_response(valid_response(
            status="failed",
            error={"code": "provider.failed", "message": "failed", "retryable": False, "debug": "secret"},
        ))


def test_canonical_json_is_deterministic_and_bounded():
    left = canonical_json({"b": 2, "a": {"z": 1}})
    right = canonical_json({"a": {"z": 1}, "b": 2})
    assert left == right
    with pytest.raises(ProtocolValidationError):
        canonical_json({"secret_token": "not allowed"})


def test_validation_does_not_mutate_caller_payload():
    original = valid_request(context_scopes=["z.read", "a.read"])
    original_payload = dict(original["payload"])
    normalized = validate_request(original)
    assert original["context_scopes"] == ["z.read", "a.read"]
    assert normalized["context_scopes"] == ["a.read", "z.read"]
    assert original["payload"] == original_payload
