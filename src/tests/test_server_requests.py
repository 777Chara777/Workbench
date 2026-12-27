"""Requests about the server directory, datapacks and descriptions."""

from typing import Any

from protocol.envelope import Request, Response
from protocol.modpack import MODPACK_SCAN
from protocol.server_info import (
    DATAPACKS_LIST,
    INFO_GET,
    INTEGRATIONS_LIST,
    INTEGRATIONS_VALIDATE,
    PACK_LIST,
    DatapacksData,
    InfoData,
    IntegrationsData,
    PackListData,
    ValidateData,
)
from rserver.api.handler import ServerState, handle_request

RECIPE = {"type": "create:pressing", "ingredients": [{"item": "a:b"}], "results": [{"item": "a:c"}]}


def _ask(state: ServerState, kind: str, **params: Any) -> Response:
    return handle_request(Request(type=kind, payload=params), state)


def _scanned(modpack, **params: Any) -> ServerState:
    modpack.add_mod("create", {"create:r": RECIPE})
    modpack.add_datapack("mine", {"create:r": {}, "create:new": RECIPE})
    state = ServerState()
    response = _ask(state, MODPACK_SCAN, modpack_path=str(modpack.root), **params)
    assert response.success, response.error
    return state


def test_info_uses_the_options_of_the_scan(modpack) -> None:
    state = _scanned(modpack, mc_version="1.20.1", world="world")

    brief = InfoData.model_validate(_ask(state, INFO_GET).payload)
    full = InfoData.model_validate(_ask(state, INFO_GET, full=True).payload)

    assert (brief.minecraft_version, brief.world, brief.mod_count) == ("1.20.1", "world", 1)
    assert brief.items is None and full.items is not None


def test_datapacks_and_one_pack_are_listed(modpack) -> None:
    state = _scanned(modpack)

    packs = DatapacksData.model_validate(_ask(state, DATAPACKS_LIST, classify=True).payload)
    pack = PackListData.model_validate(_ask(state, PACK_LIST, pack="mine").payload)

    assert [p.name for p in packs.datapacks] == ["mine"]
    assert all(r.kind for r in packs.datapacks[0].recipes)
    assert [(r.label, r.id) for r in pack.rows] == [
        ("custom", "create:new"),
        ("disabled", "create:r"),
    ]


def test_a_pack_that_does_not_exist_is_an_error(modpack) -> None:
    response = _ask(_scanned(modpack), PACK_LIST, pack="nope")

    assert response.error is not None and response.error.code == "failed"


def test_integrations_are_listed_and_files_validated(modpack, tmp_path) -> None:
    state = _scanned(modpack)
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")

    listed = IntegrationsData.model_validate(_ask(state, INTEGRATIONS_LIST).payload)
    checked = ValidateData.model_validate(
        _ask(state, INTEGRATIONS_VALIDATE, files=[str(broken), str(tmp_path / "no.json")]).payload
    )

    assert "create" in {i.id for i in listed.integrations}
    assert [(f.ok, bool(f.problems)) for f in checked.files] == [(False, True), (False, True)]
