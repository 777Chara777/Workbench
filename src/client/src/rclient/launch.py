"""Build the transport the options ask for and start the window."""

from __future__ import annotations

import importlib

from protocol.wire import DEFAULT_PORT
from rclient.session import Session
from rclient.transport import InProcessTransport, NetworkTransport, Transport


def in_process() -> Transport:
    # Imported by name: the client package does not depend on the server package.
    handler = importlib.import_module("rserver.api.handler")
    state = handler.ServerState()
    return InProcessTransport(
        lambda request, report: handler.handle_request(request, state, report)
    )


def run_gui(folder: str | None, connect: str | None, token: str | None) -> None:
    from rclient.app import App

    if connect:
        host, _, port = connect.partition(":")
        transport: Transport = NetworkTransport(host, int(port or DEFAULT_PORT), token)
    else:
        transport = in_process()
    App(Session(transport), folder=folder, remote=connect).run()
