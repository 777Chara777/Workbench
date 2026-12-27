"""The items and tags requests of the protocol."""

import json
from typing import Any

from protocol.envelope import Request, Response
from protocol.items import ITEMS_SEARCH, ItemSearchData
from protocol.modpack import MODPACK_SCAN
from protocol.tags import TAGS_LIST, TAGS_SHOW, TagListData, TagShowData
from rserver.api.handler import ServerState, handle_request


def _ask(state: ServerState, kind: str, **params: Any) -> Response:
    return handle_request(Request(type=kind, payload=params), state)


def _scanned(modpack) -> ServerState:
    lang = {"item.create.iron_sheet": "Iron Sheet", "item.create.wrench": "Wrench"}
    modpack.add_mod(
        "create",
        {},
        files={
            "assets/create/lang/en_us.json": json.dumps(lang),
            modpack.tag_path("c:plates"): json.dumps({"values": ["create:iron_sheet"]}),
            modpack.tag_path("c:broken"): json.dumps({"values": ["#c:nowhere"]}),
        },
    )
    state = ServerState()
    assert _ask(state, MODPACK_SCAN, modpack_path=str(modpack.root)).success
    return state


def test_items_are_searched_by_name_and_paged(modpack) -> None:
    state = _scanned(modpack)

    found = ItemSearchData.model_validate(_ask(state, ITEMS_SEARCH, query="iron sh").payload)
    page = ItemSearchData.model_validate(_ask(state, ITEMS_SEARCH, offset=1, limit=1).payload)

    assert [(i.item_id, i.name) for i in found.items] == [("create:iron_sheet", "Iron Sheet")]
    assert page.total == 2 and len(page.items) == 1
    assert page.namespaces == {"create": 2}


def test_tags_are_listed_and_shown(modpack) -> None:
    state = _scanned(modpack)

    listing = TagListData.model_validate(_ask(state, TAGS_LIST, only_problems=True).payload)
    shown = TagShowData.model_validate(_ask(state, TAGS_SHOW, tag_id="#c:plates").payload)

    assert [(t.tag_id, t.problems) for t in listing.tags] == [("c:broken", 1)]
    assert "items" in listing.kinds
    assert [v.value for v in shown.values] == ["create:iron_sheet"]
    assert shown.files[0].entries[0].required is True


def test_a_missing_tag_gets_a_hint(modpack) -> None:
    response = _ask(_scanned(modpack), TAGS_SHOW, tag_id="c:plate")

    assert response.error is not None and response.error.code == "not_found"
    assert "Did you mean c:plates" in response.error.message


def test_read_requests_check_their_state_and_parameters(modpack) -> None:
    early = _ask(ServerState(), ITEMS_SEARCH)
    bad = _ask(_scanned(modpack), ITEMS_SEARCH, limit=0)

    assert early.error is not None and early.error.code == "no_modpack"
    assert bad.error is not None and bad.error.code == "invalid_payload"
