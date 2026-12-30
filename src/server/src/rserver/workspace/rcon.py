"""A small RCON client: the remote console protocol that Minecraft servers speak."""

from __future__ import annotations

import os
import socket
import struct
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType

from rserver.workspace.detect import read_properties

DEFAULT_RCON_PORT = 25575
PASSWORD_ENV = "WORKBENCH_RCON_PASSWORD"

_AUTH = 3
_COMMAND = 2  # also the type of the server's answer to an auth packet
_MAX_PACKET = 1 << 16
# A large modpack answers only when its main thread is free, which a reload can delay for long.
REPLY_TIMEOUT = 120.0


class RconError(Exception):
    """RCON is not set up, cannot be reached, or the password was refused."""


@dataclass(frozen=True, slots=True)
class RconSettings:
    host: str
    port: int
    password: str


def resolve_rcon(
    root: Path,
    host: str | None = None,
    port: int | None = None,
    password: str | None = None,
) -> RconSettings:
    """Combine command-line values, the environment and ``server.properties``."""
    properties = read_properties(root)
    explicit = port is not None or password is not None
    if not explicit and properties.get("enable-rcon", "false").lower() != "true":
        raise RconError(
            "RCON is off. In server.properties set enable-rcon=true and "
            "rcon.password=<password>, then restart the server once."
        )
    chosen_port = port if port is not None else _parse_port(properties.get("rcon.port"))
    chosen_password = password or os.environ.get(PASSWORD_ENV) or properties.get("rcon.password")
    if not chosen_password:
        raise RconError(
            f"No RCON password. Set rcon.password in server.properties, "
            f"pass --rcon-password, or set {PASSWORD_ENV}."
        )
    return RconSettings(host or "127.0.0.1", chosen_port, chosen_password)


def _parse_port(text: str | None) -> int:
    if not text:
        return DEFAULT_RCON_PORT
    try:
        return int(text)
    except ValueError:
        raise RconError(f"rcon.port is not a number: {text!r}") from None


class RconClient:
    def __init__(
        self,
        host: str,
        port: int,
        password: str,
        timeout: float = 5.0,  # to connect
        reply_timeout: float = REPLY_TIMEOUT,
    ) -> None:
        self._host = host
        self._port = port
        self._password = password
        self._timeout = timeout
        self._reply_timeout = reply_timeout
        self._socket: socket.socket | None = None
        self._next_id = 1

    def __enter__(self) -> RconClient:
        self.connect()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def connect(self) -> None:
        try:
            self._socket = socket.create_connection((self._host, self._port), self._timeout)
        except OSError as exc:
            raise RconError(
                f"Cannot connect to {self._host}:{self._port} ({exc}). "
                "Is the server running with RCON enabled?"
            ) from exc
        self._socket.settimeout(self._reply_timeout)
        request_id = self._send(_AUTH, self._password)
        while True:
            reply_id, kind, _ = self._receive()
            if kind == _COMMAND:  # skip anything else until the answer to our auth packet
                break
        if reply_id == -1 or reply_id != request_id:
            self.close()
            raise RconError("The server rejected the RCON password")

    def command(self, text: str) -> str:
        request_id = self._send(_COMMAND, text)
        while True:
            reply_id, _, body = self._receive()
            if reply_id == request_id:
                return body

    def close(self) -> None:
        if self._socket is not None:
            self._socket.close()
            self._socket = None

    def _send(self, kind: int, body: str) -> int:
        request_id = self._next_id
        self._next_id += 1
        payload = struct.pack("<ii", request_id, kind) + body.encode("utf-8") + b"\x00\x00"
        try:
            self._connected().sendall(struct.pack("<i", len(payload)) + payload)
        except OSError as exc:
            raise RconError(f"Could not send to the server: {exc}") from exc
        return request_id

    def _receive(self) -> tuple[int, int, str]:
        (length,) = struct.unpack("<i", self._read_exactly(4))
        if length < 10 or length > _MAX_PACKET:
            raise RconError("The server sent a malformed RCON packet")
        data = self._read_exactly(length)
        request_id, kind = struct.unpack("<ii", data[:8])
        return request_id, kind, data[8:-2].decode("utf-8", errors="replace")

    def _read_exactly(self, count: int) -> bytes:
        connection = self._connected()
        chunks: list[bytes] = []
        remaining = count
        while remaining:
            try:
                chunk = connection.recv(remaining)
            except TimeoutError as exc:
                raise RconError(
                    f"No answer within {self._reply_timeout:g} s. A command already sent "
                    "may still be carried out."
                ) from exc
            except OSError as exc:
                raise RconError(f"No answer from the server: {exc}") from exc
            if not chunk:
                raise RconError("The server closed the connection")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _connected(self) -> socket.socket:
        if self._socket is None:
            raise RconError("Not connected")
        return self._socket


def reload_datapacks(
    root: Path,
    host: str | None = None,
    port: int | None = None,
    password: str | None = None,
) -> tuple[RconSettings, str]:
    """Send ``reload`` to the running server. Raises RconError when that is not possible."""
    settings = resolve_rcon(root, host, port, password)
    with RconClient(settings.host, settings.port, settings.password) as rcon:
        return settings, rcon.command("reload")
