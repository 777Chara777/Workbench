"""Hints while an ID is typed."""

import json

from rclient.launch import in_process
from rclient.session import Session
from rclient.suggest import advise


def _opened(modpack) -> Session:
    lang = {"item.create.iron_sheet": "Iron Sheet", "item.create.brass_sheet": "Brass Sheet"}
    modpack.add_mod(
        "create",
        {},
        files={
            "assets/create/lang/en_us.json": json.dumps(lang),
            modpack.tag_path("c:plates"): json.dumps({"values": ["create:iron_sheet"]}),
        },
    )
    session = Session(in_process())
    session.open(str(modpack.root))
    return session


def test_a_part_of_an_id_or_name_suggests_items(modpack) -> None:
    session = _opened(modpack)

    by_name = advise(session, "item", "iron sh")
    wrong = advise(session, "item", "create:sheet")

    assert [m.value for m in by_name.matches] == ["create:iron_sheet"]
    assert wrong.found is False and wrong.note == "No such item"


def test_an_existing_item_is_confirmed(modpack) -> None:
    advice = advise(_opened(modpack), "item", "create:iron_sheet")

    assert advice.found is True and advice.note == "Found: Iron Sheet" and advice.matches == ()


def test_what_cannot_be_judged_is_not_called_missing(modpack) -> None:
    session = _opened(modpack)

    assert advise(session, "item", "minecraft:stick").found is None
    assert advise(session, "fluid", "create:honey").found is None
    assert advise(session, "item", "c").note == ""


def test_tags_are_suggested_for_tag_fields_and_hashes(modpack) -> None:
    session = _opened(modpack)

    assert [m.value for m in advise(session, "tag", "plat").matches] == ["c:plates"]
    assert [m.value for m in advise(session, "item", "#plat").matches] == ["#c:plates"]
    assert advise(session, "tag", "c:plates").found is True
