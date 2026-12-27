"""The network and in-process transports, progress, and what a served folder allows."""

import threading
from collections.abc import Iterator
from typing import Any

import pytest

from protocol.envelope import Request
from protocol.wire import Progress
from rclient.transport import InProcessTransport, NetworkTransport, TransportError
from rserver.api.handler import ServedFolder, ServerState, handle_request
from rserver.api.network import WorkbenchServer

RECIPE = {"type": "create:pressing", "ingredients": [{"item": "a:b"}], "results": [{"item": "a:c"}]}


@pytest.fixture
def server(modpack) -> Iterator[WorkbenchServer]:
    modpack.add_mod("create", {"create:r": RECIPE})
    served = ServedFolder(str(modpack.root))
    with WorkbenchServer(served, "127.0.0.1", 0, "secret") as running:
        thread = threading.Thread(target=running.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        yield running
        running.shutdown()
        thread.join()


def _connect(server: WorkbenchServer, token: str | None = "secret") -> NetworkTransport:
    return NetworkTransport("127.0.0.1", server.server_address[1], token)


def _request(request_type: str, /, **payload: Any) -> Request:
    return Request(type=request_type, payload=payload)


def test_requests_and_progress_travel_over_the_network(server) -> None:
    seen: list[Progress] = []

    with _connect(server) as client:
        scan = client.send(_request("modpack.scan", modpack_path=""), seen.append)
        listing = client.send(_request("recipe.list"))

    assert scan.success and scan.payload["mod_count"] == 1
    assert listing.payload["total"] == 1
    assert ("Scanning mods", 1, 1) in [(p.message, p.current, p.total) for p in seen]


def test_a_wrong_token_is_refused(server) -> None:
    with pytest.raises(TransportError, match="token"):
        _connect(server, "guess")


def test_clients_cannot_choose_other_folders_or_files(server, tmp_path) -> None:
    with _connect(server) as client:
        other = client.send(_request("modpack.scan", modpack_path=str(tmp_path / "elsewhere")))
        jar = client.send(_request("modpack.scan", modpack_path="", vanilla_jar="x.jar"))
        client.send(_request("modpack.scan", modpack_path=""))
        files = client.send(_request("integrations.validate", files=["secrets.json"]))

    assert [r.error.code for r in (other, jar, files) if r.error] == ["forbidden"] * 3


def test_listening_beyond_localhost_needs_a_token(modpack) -> None:
    with pytest.raises(ValueError, match="token"):
        WorkbenchServer(ServedFolder(str(modpack.root)), "0.0.0.0", 0)


def test_the_in_process_transport_behaves_the_same(modpack) -> None:
    modpack.add_mod("create", {"create:r": RECIPE})
    state = ServerState()
    client = InProcessTransport(lambda request, report: handle_request(request, state, report))
    seen: list[Progress] = []

    response = client.send(_request("modpack.scan", modpack_path=str(modpack.root)), seen.append)

    assert response.success and seen


def test_a_tag_kind_cannot_leave_the_datapack(modpack) -> None:
    modpack.add_mod("create", {"create:r": RECIPE})
    state = ServerState()
    handle_request(_request("modpack.scan", modpack_path=str(modpack.root)), state)

    response = handle_request(
        _request("tags.add", tag_id="c:x", members=["a:b"], kind="../../../outside"), state
    )

    assert response.error is not None and response.error.code == "failed"
    assert not list(modpack.root.parent.rglob("outside*"))
