from protocol.envelope import ProtocolError, Request, Response
from protocol.version import PROTOCOL_VERSION


def _error(request: Request, code: str, message: str) -> Response:
    return Response(
        request_id=request.request_id,
        type=request.type,
        success=False,
        error=ProtocolError(code=code, message=message),
    )


def handle_request(request: Request) -> Response:
    if request.protocol_version != PROTOCOL_VERSION:
        return _error(request, "version_mismatch", f"Server supports protocol {PROTOCOL_VERSION}")
    if request.type == "ping":
        return Response(
            request_id=request.request_id,
            type="ping",
            success=True,
            payload={"server_protocol_version": PROTOCOL_VERSION},
        )
    return _error(request, "unknown_request", f"Unknown request type: {request.type}")
