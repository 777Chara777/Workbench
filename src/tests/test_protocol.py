from protocol.envelope import Request, Response

from rserver.api.handler import handle_request


def _roundtrip(request: Request) -> Response:
    # Имитируем передачу по сети: в JSON и обратно.
    received = Request.model_validate_json(request.model_dump_json())
    return Response.model_validate_json(handle_request(received).model_dump_json())


def test_ping_returns_same_request_id() -> None:
    request = Request(type="ping")
    response = _roundtrip(request)
    assert response.success
    assert response.request_id == request.request_id


def test_unknown_type_returns_error() -> None:
    response = _roundtrip(Request(type="nope"))
    assert not response.success
    assert response.error is not None
    assert response.error.code == "unknown_request"


def test_version_mismatch_returns_error() -> None:
    response = _roundtrip(Request(type="ping", protocol_version=999))
    assert response.error is not None
    assert response.error.code == "version_mismatch"
