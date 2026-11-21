import json
import zipfile
from pathlib import Path
from typing import Any

from protocol.envelope import Request
from protocol.modpack import MODPACK_SCAN
from protocol.recipes import RECIPE_LIST, RecipeListData

from rserver.api.handler import ServerState, handle_request

SHAPED = {
    "type": "minecraft:crafting_shaped",
    "pattern": ["##"],
    "key": {"#": {"item": "minecraft:stone"}},
    "result": {"item": "minecraft:stone_slab", "count": 2},
}


def _scanned_state(root: Path) -> ServerState:
    mods = root / "mods"
    mods.mkdir()
    with zipfile.ZipFile(mods / "example.jar", "w") as jar:
        jar.writestr("fabric.mod.json", json.dumps({"id": "example"}))
        jar.writestr("data/example/recipe/slab.json", json.dumps(SHAPED))
        jar.writestr("data/example/recipe/crush.json", json.dumps({"type": "create:crushing"}))
        jar.writestr("data/example/recipe/broken.json", "{not json")
    state = ServerState()
    request = Request(type=MODPACK_SCAN, payload={"modpack_path": str(root)})
    assert handle_request(request, state).success
    return state


def _list(state: ServerState, **params: Any) -> RecipeListData:
    response = handle_request(Request(type=RECIPE_LIST, payload=params), state)
    assert response.success
    return RecipeListData.model_validate(response.payload)


def test_recipes_are_classified(tmp_path: Path) -> None:
    state = _scanned_state(tmp_path)
    statuses = {r.recipe_id: r.status for r in _list(state).recipes}
    assert statuses == {
        "example:slab": "parsed",
        "example:crush": "unsupported",
        "example:broken": "invalid",
    }


def test_filter_by_type_and_query(tmp_path: Path) -> None:
    state = _scanned_state(tmp_path)
    by_type = _list(state, recipe_type="create:crushing")
    assert [r.recipe_id for r in by_type.recipes] == ["example:crush"]
    assert _list(state, query="SLAB").total == 1


def test_pagination(tmp_path: Path) -> None:
    state = _scanned_state(tmp_path)
    page = _list(state, limit=2, offset=0)
    assert page.total == 3
    assert len(page.recipes) == 2
    assert len(_list(state, limit=2, offset=2).recipes) == 1


def test_list_without_scan_returns_error() -> None:
    response = handle_request(Request(type=RECIPE_LIST), ServerState())
    assert response.error is not None
    assert response.error.code == "no_modpack"
