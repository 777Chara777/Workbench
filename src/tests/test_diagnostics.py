"""The check page: summary, fixes and reload."""

import json
from typing import Any

from rclient.diagnostics import about_fix, summary
from rclient.launch import in_process
from rclient.session import Session


def _pressing(item: str) -> dict[str, Any]:
    return {
        "type": "create:pressing",
        "ingredients": [{"item": item}],
        "results": [{"item": "create:iron_sheet"}],
    }


def _opened(modpack, ingredient: str) -> Session:
    lang = {"item.create.iron_sheet": "Iron Sheet", "item.create.zinc_ingot": "Zinc Ingot"}
    modpack.add_mod(
        "create",
        {"create:r": _pressing(ingredient)},
        files={"assets/create/lang/en_us.json": json.dumps(lang)},
    )
    log = modpack.root / "logs" / "latest.log"
    log.parent.mkdir(exist_ok=True)
    log.write_text(f"Starting minecraft server version {modpack.profile.name}\n", encoding="utf-8")
    session = Session(in_process())
    session.open(str(modpack.root))
    return session


def test_a_fix_is_previewed_then_written(modpack) -> None:
    session = _opened(modpack, "create:zinc_ingto")
    assert summary(session.check())[0] == "Described recipes: 1, without problems: 0"

    lines, diff, anything = about_fix(session.fix("workbench", unsafe=True, dry_run=True))
    assert anything and diff and "create:zinc_ingto -> create:zinc_ingot" in lines[1]

    session.fix("workbench", unsafe=True)
    assert session.check().unknown_items == []


def test_nothing_to_fix_cannot_be_confirmed(modpack) -> None:
    session = _opened(modpack, "create:zinc_ingot")

    lines, diff, anything = about_fix(session.fix("workbench", dry_run=True))

    assert lines == ["Nothing to fix."] and diff == [] and not anything


def test_reload_without_rcon_says_why(modpack) -> None:
    result = _opened(modpack, "create:zinc_ingot").reload_game()

    assert not result.sent and result.error and "RCON" in result.error
