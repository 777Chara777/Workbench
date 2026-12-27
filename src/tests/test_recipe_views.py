"""The recipe.find and recipe.show requests of the protocol."""

import json
from typing import Any

from protocol.envelope import Request, Response
from protocol.modpack import MODPACK_SCAN
from protocol.recipes import RECIPE_FIND, RECIPE_SHOW, RecipeFindData, RecipeShowData
from rserver.api.handler import ServerState, handle_request


def _pressing(ingredient: dict[str, str], result: str = "create:sheet") -> dict[str, Any]:
    return {
        "type": "create:pressing",
        "ingredients": [ingredient],
        "results": [{"item": result}],
    }


def _ask(state: ServerState, kind: str, **params: Any) -> Response:
    return handle_request(Request(type=kind, payload=params), state)


def _scanned(modpack) -> ServerState:
    state = ServerState()
    assert _ask(state, MODPACK_SCAN, modpack_path=str(modpack.root)).success
    return state


def _world(modpack) -> ServerState:
    modpack.add_mod(
        "create",
        {
            "create:direct": _pressing({"item": "create:ingot"}),
            "create:by_tag": _pressing({"tag": "c:ingots"}),
            "create:makes": _pressing({"item": "minecraft:stone"}, "create:ingot"),
        },
        files={modpack.tag_path("c:ingots"): json.dumps({"values": ["create:ingot"]})},
    )
    return _scanned(modpack)


def test_find_includes_recipes_that_use_the_item_through_a_tag(modpack) -> None:
    state = _world(modpack)

    response = _ask(state, RECIPE_FIND, item="create:ingot", role="input")

    data = RecipeFindData.model_validate(response.payload)
    assert data.tags == ["c:ingots"]
    assert {r.recipe_id: r.mentions[0].via_tag for r in data.recipes} == {
        "create:by_tag": True,
        "create:direct": False,
    }


def test_find_by_role_tag_and_page(modpack) -> None:
    state = _world(modpack)

    made = RecipeFindData.model_validate(
        _ask(state, RECIPE_FIND, item="create:ingot", role="output").payload
    )
    by_tag = RecipeFindData.model_validate(_ask(state, RECIPE_FIND, item="#c:ingots").payload)
    page = RecipeFindData.model_validate(
        _ask(state, RECIPE_FIND, item="create:ingot", offset=1, limit=1).payload
    )

    assert [r.recipe_id for r in made.recipes] == ["create:makes"]
    assert [r.recipe_id for r in by_tag.recipes] == ["create:by_tag"]
    assert page.total == 3 and [r.recipe_id for r in page.recipes] == ["create:direct"]


def test_show_gives_labelled_fields_issues_and_the_version_in_effect(modpack) -> None:
    modpack.add_mod("create", {"create:r": _pressing({"item": "create:ingot"})})
    changed = {**_pressing({"tag": "c:gone"}), "mystery": 1}
    modpack.add_datapack("mine", {"create:r": changed})
    state = _scanned(modpack)

    data = RecipeShowData.model_validate(_ask(state, RECIPE_SHOW, recipe_id="create:r").payload)

    assert [(v.source.endswith(".jar"), v.effective) for v in data.versions] == [
        (True, False),
        (False, True),
    ]
    part = data.versions[1].parts[0]
    assert [(f.path, f.role) for f in part.fields] == [
        ("ingredients", "input"),
        ("results", "output"),
    ]
    assert part.undescribed == {"mystery": 1}
    assert {i.kind for i in part.issues} == {"bad_tag", "undeclared"}


def test_show_handles_unknown_types_disabled_files_and_missing_recipes(modpack) -> None:
    modpack.add_mod("other", {"other:x": {"type": "other:machine", "speed": 2}})
    modpack.add_datapack("off", {"other:gone": {}})
    state = _scanned(modpack)

    unknown = RecipeShowData.model_validate(_ask(state, RECIPE_SHOW, recipe_id="other:x").payload)
    gone = RecipeShowData.model_validate(_ask(state, RECIPE_SHOW, recipe_id="other:gone").payload)
    missing = _ask(state, RECIPE_SHOW, recipe_id="other:nothing")

    assert unknown.versions[0].parts[0].integration is None
    assert unknown.versions[0].parts[0].undescribed == {"speed": 2}
    assert gone.versions[0].disabled and gone.versions[0].parts == []
    assert missing.error is not None and missing.error.code == "not_found"


def test_the_new_requests_need_a_scanned_server() -> None:
    for kind, params in ((RECIPE_FIND, {"item": "a:b"}), (RECIPE_SHOW, {"recipe_id": "a:b"})):
        response = _ask(ServerState(), kind, **params)

        assert response.error is not None and response.error.code == "no_modpack"
