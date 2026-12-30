"""A busy server answers late."""

import socket
import struct
import threading
import time

import pytest

from rserver.workspace.rcon import RconClient, RconError


def _server(delay: float) -> int:
    listener = socket.create_server(("127.0.0.1", 0))

    def packet(request_id: int, kind: int, body: str) -> bytes:
        payload = struct.pack("<ii", request_id, kind) + body.encode() + b"\x00\x00"
        return struct.pack("<i", len(payload)) + payload

    def serve() -> None:
        with listener, listener.accept()[0] as connection:
            connection.recv(4096)
            connection.sendall(packet(1, 2, ""))
            connection.recv(4096)
            time.sleep(delay)
            try:
                connection.sendall(packet(2, 0, "Reloading!"))
            except OSError:
                return

    threading.Thread(target=serve, daemon=True).start()
    return listener.getsockname()[1]


def test_a_reply_may_take_longer_than_connecting() -> None:
    with RconClient("127.0.0.1", _server(0.4), "p", timeout=0.1, reply_timeout=5) as rcon:
        assert rcon.command("reload") == "Reloading!"


def test_giving_up_says_the_command_may_still_run() -> None:
    with (
        RconClient("127.0.0.1", _server(0.5), "p", reply_timeout=0.1) as rcon,
        pytest.raises(RconError, match="may still be carried out"),
    ):
        rcon.command("reload")
