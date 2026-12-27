"""Changing requests of the protocol."""

import json
from typing import Any

import pytest

from protocol.changes import (
    CHECK_FIX,
    RECIPES_DISABLE,
    RECIPES_EDIT,
    RECIPES_RESTORE,
    SERVER_RELOAD,
    TAGS_ADD,
    TAGS_REMOVE,
)
from protocol.envelope import Request, Response
from protocol.modpack import MODPACK_SCAN
from protocol.recipes import RECIPE_LIST
from rserver.api.handler import ServerState, handle_request

RECIPE = {
    "type": "create:pressing",
    "ingredients": [{"item": "create:zinc_ingto"}],
    "results": [{"item": "create:iron_sheet"}],
}


def _ask(state: ServerState, kind: str, **params: Any) -> Response:
    return handle_request(Request(type=kind, payload=params), state)


def _ok(state: ServerState, kind: str, **params: Any) -> dict[str, Any]:
    response = _ask(state, kind, **params)
    assert response.success, response.error
    return response.payload


def _scanned(modpack) -> ServerState:
    lang = {"item.create.iron_sheet": "Iron Sheet", "item.create.zinc_ingot": "Zinc Ingot"}
    modpack.add_mod(
        "create",
        {"create:r": RECIPE},
        files={
            "assets/create/lang/en_us.json": json.dumps(lang),
            modpack.tag_path("c:plates"): json.dumps({"values": ["create:iron_sheet"]}),
        },
    )
    state = ServerState()
    _ok(state, MODPACK_SCAN, modpack_path=str(modpack.root), mc_version=modpack.profile.name)
    return state


def _changes(state: ServerState) -> list[str]:
    return [r["change"] for r in _ok(state, RECIPE_LIST)["recipes"]]


def _files(modpack) -> list[str]:
    return [p.name for p in (modpack.root / "world").rglob("*.json")]


def test_disable_and_restore_show_up_in_the_list(modpack) -> None:
    state = _scanned(modpack)

    preview = _ok(state, RECIPES_DISABLE, recipe_ids=["create:r"], dry_run=True)
    assert preview["changed"] == ["create:r"] and preview["written"] == []
    assert _files(modpack) == [] and _changes(state) == ["none"]

    assert _ok(state, RECIPES_DISABLE, recipe_ids=["create:r"])["written"]
    assert _changes(state) == ["disabled"]

    assert _ok(state, RECIPES_RESTORE, recipe_ids=["create:r"], dry_run=True)["deleted"] == []
    assert _changes(state) == ["disabled"]
    assert _ok(state, RECIPES_RESTORE, recipe_ids=["create:r"])["deleted"]
    assert _changes(state) == ["none"]


def test_edit_takes_typed_values(modpack) -> None:
    state = _scanned(modpack)
    edits = [{"path": "results.0.count", "value": 3}]

    preview = _ok(state, RECIPES_EDIT, recipe_id="create:r", edits=edits, dry_run=True)
    assert preview["patched"]["results"][0]["count"] == 3 and preview["diff"]
    assert _files(modpack) == []

    _ok(state, RECIPES_EDIT, recipe_id="create:r", edits=edits)
    assert _changes(state) == ["replaced"]


def test_tags_are_changed(modpack) -> None:
    state = _scanned(modpack)
    params = {"tag_id": "c:plates", "members": ["create:zinc_ingot"]}

    assert _ok(state, TAGS_ADD, **params)["added"] == ["create:zinc_ingot"]
    assert _ok(state, TAGS_REMOVE, **params)["removed"] == ["create:zinc_ingot"]


def test_check_fix_writes_only_without_dry_run(modpack) -> None:
    state = _scanned(modpack)

    preview = _ok(state, CHECK_FIX, unsafe_fixes=True, dry_run=True)
    assert preview["fixes"]["recipes"][0]["diff"] and _files(modpack) == []

    assert _ok(state, CHECK_FIX, unsafe_fixes=True)["written"]
    assert _changes(state) == ["replaced"]


def test_reload_problems_are_reported_not_raised(modpack) -> None:
    state = _scanned(modpack)

    written = _ok(state, RECIPES_DISABLE, recipe_ids=["create:r"], reload=True)
    alone = _ok(state, SERVER_RELOAD)

    assert written["written"] and written["reload"]["sent"] is False
    assert "RCON" in alone["error"]


@pytest.mark.parametrize(
    ("kind", "params"),
    [
        (RECIPES_DISABLE, {"recipe_ids": ["a:b"], "pack": "../../outside"}),
        (RECIPES_DISABLE, {"recipe_ids": ["a:../../../outside"]}),
        (RECIPES_RESTORE, {"recipe_ids": ["a:b"], "pack": ".."}),
        (RECIPES_EDIT, {"recipe_id": "../x:y", "edits": [{"path": "a", "value": 1}]}),
        (TAGS_ADD, {"tag_id": "c:..\\..\\outside", "members": ["a:b"]}),
    ],
)
def test_names_cannot_leave_the_datapack(modpack, kind: str, params: dict[str, Any]) -> None:
    state = _scanned(modpack)

    response = _ask(state, kind, **params)

    assert response.error is not None and response.error.code == "failed"
    assert not list(modpack.root.parent.rglob("outside*"))
