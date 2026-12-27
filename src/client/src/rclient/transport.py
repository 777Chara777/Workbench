"""The two ways to reach the server: a function call, or a network connection."""

from __future__ import annotations

import socket
from collections.abc import Callable
from typing import Protocol

from pydantic import ValidationError

from protocol.envelope import Request, Response
from protocol.wire import Hello, HelloReply, Progress, ServerMessage

OnProgress = Callable[[Progress], None]
Handler = Callable[[Request, "Callable[[str, int, int | None], None] | None"], Response]


class TransportError(Exception):
    """The server cannot be reached or refused the connection."""


class Transport(Protocol):
    def send(self, request: Request, on_progress: OnProgress | None = None) -> Response: ...


class InProcessTransport:
    """``handler`` is the server's ``handle_request`` bound to its state."""

    def __init__(self, handler: Handler) -> None:
        self._handler = handler

    def send(self, request: Request, on_progress: OnProgress | None = None) -> Response:
        if on_progress is None:
            return self._handler(request, None)

        def report(message: str, current: int, total: int | None) -> None:
            on_progress(Progress(message=message, current=current, total=total))

        return self._handler(request, report)


class NetworkTransport:
    def __init__(self, host: str, port: int, token: str | None = None) -> None:
        try:
            self._socket = socket.create_connection((host, port), timeout=10)
            self._socket.settimeout(None)
            self._file = self._socket.makefile("rwb")
            self._write(Hello(token=token))
            reply = HelloReply.model_validate_json(self._file.readline())
        except (OSError, ValidationError) as exc:
            raise TransportError(f"Cannot connect to {host}:{port}: {exc}") from exc
        if not reply.ok:
            self.close()
            raise TransportError(reply.error or "The server refused the connection")

    def _write(self, message: Hello | Request) -> None:
        self._file.write(message.model_dump_json().encode("utf-8") + b"\n")
        self._file.flush()

    def send(self, request: Request, on_progress: OnProgress | None = None) -> Response:
        try:
            self._write(request)
            while True:
                message = ServerMessage.model_validate_json(self._file.readline())
                if message.response is not None:
                    return message.response
                if message.progress is not None and on_progress is not None:
                    on_progress(message.progress)
        except (OSError, ValidationError) as exc:
            raise TransportError(f"The connection was lost: {exc}") from exc

    def close(self) -> None:
        self._file.close()
        self._socket.close()

    def __enter__(self) -> NetworkTransport:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
