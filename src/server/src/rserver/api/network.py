"""Serve protocol requests over TCP."""

from __future__ import annotations

import hmac
import os
import socketserver
import threading

from pydantic import ValidationError

from protocol.envelope import ProtocolError, Request, Response
from protocol.wire import Hello, HelloReply, Progress, ServerMessage
from rserver.api.handler import ServedFolder, ServerState, handle_request

_HELLO_LIMIT = 4096
_REQUEST_LIMIT = 1 << 20
_HELLO_TIMEOUT = 10.0
_LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


class _Connection(socketserver.StreamRequestHandler):
    server: WorkbenchServer  # pyright: ignore[reportIncompatibleVariableOverride]

    def handle(self) -> None:
        try:
            if self._greet():
                self._serve()
        except (OSError, ValidationError):
            return  # the client went away or does not speak the protocol

    def _send(self, message: HelloReply | ServerMessage) -> None:
        self.wfile.write(message.model_dump_json().encode("utf-8") + b"\n")

    def _greet(self) -> bool:
        self.connection.settimeout(_HELLO_TIMEOUT)
        hello = Hello.model_validate_json(self.rfile.readline(_HELLO_LIMIT))
        token = self.server.token
        if token and not hmac.compare_digest(token.encode(), (hello.token or "").encode()):
            self._send(HelloReply(ok=False, error="Wrong or missing token"))
            return False
        self._send(HelloReply(ok=True))
        self.connection.settimeout(None)
        return True

    def _serve(self) -> None:
        while line := self.rfile.readline(_REQUEST_LIMIT):
            request = Request.model_validate_json(line)
            self._send(ServerMessage(response=self._answer(request)))

    def _answer(self, request: Request) -> Response:
        def progress(message: str, current: int, total: int | None) -> None:
            event = Progress(message=message, current=current, total=total)
            self._send(ServerMessage(progress=event))

        # One project is shared by all connections, so requests run one at a time.
        with self.server.lock:
            try:
                return handle_request(request, self.server.state, progress)
            except OSError:
                raise
            except Exception as exc:
                return Response(
                    request_id=request.request_id,
                    type=request.type,
                    success=False,
                    error=ProtocolError(code="internal", message=f"{type(exc).__name__}: {exc}"),
                )


class WorkbenchServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    # On Windows this option would let another process take the same port.
    allow_reuse_address = os.name != "nt"

    def __init__(
        self, served: ServedFolder, host: str, port: int, token: str | None = None
    ) -> None:
        if host not in _LOCAL_HOSTS and not token:
            raise ValueError("A token is required to listen on an address other than localhost")
        self.state = ServerState(served=served)
        self.token = token
        self.lock = threading.Lock()
        super().__init__((host, port), _Connection)
