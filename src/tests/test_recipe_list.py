"""The recipe.list request of the protocol."""

import json
from typing import Any

from protocol.envelope import Request
from protocol.modpack import MODPACK_SCAN
from protocol.recipes import RECIPE_FIND, RECIPE_LIST, RecipeListData
from rserver.api.handler import ServerState, handle_request

CLEAN: dict[str, Any] = {
    "type": "create:pressing",
    "ingredients": [{"item": "create:brass_ingot"}],
    "results": [{"item": "create:brass_sheet"}],
}
BROKEN = {**CLEAN, "results": [{"item": "create:brass_sheet", "chance": 5}]}


def _scanned(modpack) -> ServerState:
    modpack.add_mod(
        "create",
        {
            "create:pressing/clean": CLEAN,
            "create:pressing/broken": BROKEN,
            "other:machine/x": {"type": "other:machine"},
        },
    )
    modpack.add_datapack("removed", {"create:pressing/gone": {}})
    state = ServerState()
    request = Request(type=MODPACK_SCAN, payload={"modpack_path": str(modpack.root)})
    assert handle_request(request, state).success
    return state


def _list(state: ServerState, **params: Any) -> RecipeListData:
    response = handle_request(Request(type=RECIPE_LIST, payload=params), state)
    assert response.success, response.error
    return RecipeListData.model_validate(response.payload)


def test_recipes_are_listed_with_their_status(modpack) -> None:
    state = _scanned(modpack)

    listing = _list(state)

    assert {r.recipe_id: (r.status, r.issue_count) for r in listing.recipes} == {
        "create:pressing/clean": ("clean", 0),
        "create:pressing/broken": ("issues", 1),
        "other:machine/x": ("undescribed", 0),
        "create:pressing/gone": ("disabled", 0),
    }
    assert listing.total == 4


def test_the_filters_narrow_the_list(modpack) -> None:
    state = _scanned(modpack)

    assert [r.recipe_id for r in _list(state, status="issues").recipes] == [
        "create:pressing/broken"
    ]
    assert {r.recipe_id for r in _list(state, namespace="other").recipes} == {"other:machine/x"}
    assert _list(state, recipe_type="create:pressing").total == 2
    assert [r.recipe_id for r in _list(state, query="CLEAN").recipes] == ["create:pressing/clean"]


def test_the_list_is_paged(modpack) -> None:
    state = _scanned(modpack)

    first = _list(state, limit=3)
    rest = _list(state, limit=3, offset=3)

    assert (first.total, len(first.recipes), len(rest.recipes)) == (4, 3, 1)


def test_the_list_needs_a_scan_first() -> None:
    response = handle_request(Request(type=RECIPE_LIST), ServerState())

    assert response.error is not None and response.error.code == "no_modpack"


def test_a_bad_filter_is_reported() -> None:
    state = ServerState()
    response = handle_request(Request(type=RECIPE_LIST, payload={"status": "nonsense"}), state)

    assert response.error is not None
    assert response.error.code in {"invalid_payload", "no_modpack"}


def test_a_new_scan_rebuilds_the_list(modpack, tmp_path) -> None:
    state = _scanned(modpack)
    assert _list(state).total == 4

    other = tmp_path / "other_server"
    other.mkdir()
    (other / "mods").mkdir()
    with __import__("zipfile").ZipFile(other / "mods" / "x.jar", "w") as jar:
        jar.writestr("fabric.mod.json", json.dumps({"id": "x"}))
    request = Request(type=MODPACK_SCAN, payload={"modpack_path": str(other)})
    assert handle_request(request, state).success

    assert _list(state).total == 0


def test_a_mod_recipe_and_its_datapack_versions_are_one_entry(modpack) -> None:
    modpack.add_mod("create", {"create:kept": CLEAN, "create:new": CLEAN, "create:off": CLEAN})
    modpack.add_datapack("a_first", {"create:new": CLEAN, "create:extra": CLEAN})
    modpack.add_datapack("b_last", {"create:new": BROKEN, "create:off": {}})
    state = ServerState()
    request = Request(type=MODPACK_SCAN, payload={"modpack_path": str(modpack.root)})
    assert handle_request(request, state).success

    listing = _list(state)

    rows = {r.recipe_id: r for r in listing.recipes}
    assert listing.total == len(listing.recipes) == 4
    assert {key: row.change for key, row in rows.items()} == {
        "create:extra": "added",
        "create:kept": "none",
        "create:new": "replaced",
        "create:off": "disabled",
    }
    assert rows["create:new"].source == "pack b_last"
    assert rows["create:new"].packs == ["a_first", "b_last"]
    assert rows["create:new"].status == "issues"
    assert rows["create:new"].mod_source is not None
    assert rows["create:off"].recipe_type == "create:pressing"
    assert [r.recipe_id for r in _list(state, change="replaced").recipes] == ["create:new"]
    found = handle_request(Request(type=RECIPE_FIND, payload={"item": "create:brass_ingot"}), state)
    assert [(r["recipe_id"], r["change"]) for r in found.payload["recipes"]] == [
        ("create:extra", "added"),
        ("create:kept", "none"),
        ("create:new", "replaced"),
    ]
