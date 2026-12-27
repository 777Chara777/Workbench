"""The check request of the protocol."""

import json
from typing import Any

from protocol.check import CHECK_RUN, CheckData
from protocol.envelope import Request, Response
from protocol.modpack import MODPACK_SCAN
from rserver.api.handler import ServerState, handle_request


def _ask(state: ServerState, kind: str, **params: Any) -> Response:
    return handle_request(Request(type=kind, payload=params), state)


def _pressing(ingredient: dict[str, str]) -> dict[str, Any]:
    return {
        "type": "create:pressing",
        "ingredients": [ingredient],
        "results": [{"item": "create:iron_sheet"}],
    }


def _scanned(modpack) -> ServerState:
    lang = {"item.create.iron_sheet": "Iron Sheet", "item.create.zinc_ingot": "Zinc Ingot"}
    modpack.add_mod(
        "create",
        {
            "create:typo": _pressing({"item": "create:zinc_ingto"}),
            "create:tag": _pressing({"tag": "c:gone"}),
            "other:machine": {"type": "other:machine"},
        },
        files={"assets/create/lang/en_us.json": json.dumps(lang)},
    )
    state = ServerState()
    assert _ask(state, MODPACK_SCAN, modpack_path=str(modpack.root)).success
    return state


def _check(state: ServerState, **params: Any) -> CheckData:
    response = _ask(state, CHECK_RUN, **params)
    assert response.success, response.error
    return CheckData.model_validate(response.payload)


def test_the_report_names_problems_hints_and_undescribed_types(modpack) -> None:
    report = _check(_scanned(modpack))

    assert [(t.recipe_type, t.total, t.clean) for t in report.types] == [("create:pressing", 2, 0)]
    assert {p.kind for p in report.types[0].problems} == {"unknown_id", "bad_tag"}
    assert report.unknown_items[0].hints[0] == "create:zinc_ingot"
    assert [(t.tag_id, t.recipes) for t in report.unusable_tags] == [("c:gone", ["create:tag"])]
    assert report.undescribed == {"other:machine": 1}
    assert report.fix_preview is None


def test_a_fix_preview_shows_the_change_and_writes_nothing(modpack) -> None:
    state = _scanned(modpack)

    preview = _check(state, fix_preview=True, unsafe_fixes=True).fix_preview

    assert preview is not None
    assert [(f.item_id, f.replacement) for f in preview.fixes] == [
        ("create:zinc_ingto", "create:zinc_ingot")
    ]
    assert preview.recipes[0].target == "workbench" and preview.recipes[0].diff
    assert not list(modpack.root.glob("world/datapacks/workbench"))


def test_without_assets_item_ids_are_not_checked(modpack) -> None:
    report = _check(_scanned(modpack), use_assets=False)

    assert report.known_items is None and report.unknown_items == []


def test_a_fix_preview_without_assets_is_refused(modpack) -> None:
    response = _ask(_scanned(modpack), CHECK_RUN, use_assets=False, fix_preview=True)

    assert response.error is not None and response.error.code == "invalid_payload"
