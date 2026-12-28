"""The editor: the draft, what it sends and what is said before a change."""

import json
from typing import Any

import pytest

from rclient.editor import about_disable, about_restore, about_tag, default_pack, make_draft
from rclient.launch import in_process
from rclient.session import Session

SHAPED = {
    "type": "minecraft:crafting_shaped",
    "category": "misc",
    "key": {"#": {"item": "create:iron_sheet"}},
    "pattern": ["#"],
    "result": {"item": "create:chute", "count": 4},
}
MIXING = {
    "type": "create:mixing",
    "ingredients": [{"item": "a:b", "custom": 1}, [{"item": "a:c"}, {"tag": "c:d"}]],
    "results": [{"item": "a:e"}],
}


def _opened(modpack, recipes: dict[str, Any]) -> Session:
    lang = {f"item.create.{n}": n for n in ("iron_sheet", "chute", "brass_sheet")}
    modpack.add_mod("create", recipes, files={"assets/create/lang/en_us.json": json.dumps(lang)})
    log = modpack.root / "logs" / "latest.log"
    log.parent.mkdir(exist_ok=True)
    log.write_text(f"Starting minecraft server version {modpack.profile.name}\n", encoding="utf-8")
    session = Session(in_process())
    session.open(str(modpack.root))
    return session


def test_an_untouched_draft_changes_nothing(modpack) -> None:
    session = _opened(modpack, {"create:chute": SHAPED, "create:mix": MIXING})

    for recipe_id in ("create:chute", "create:mix"):
        assert make_draft(session.show(recipe_id), "workbench").edits() == []


def test_changed_rows_keep_what_they_do_not_show(modpack) -> None:
    session = _opened(modpack, {"create:chute": SHAPED})
    draft = make_draft(session.show("create:chute"), "workbench")
    fields = {f.path: f for f in draft.fields}

    fields["key"].rows[0].key = "tag"
    fields["key"].rows[0].ref = "c:plates"
    fields["result"].rows[0].amount = "8"

    edits = {e["path"]: json.loads(e["value"]) for e in draft.edits()}
    assert edits == {
        "key": {"#": {"tag": "c:plates"}},
        "result": {"item": "create:chute", "count": 8},
    }


def test_alternatives_are_edited_as_json(modpack) -> None:
    draft = make_draft(_opened(modpack, {"create:mix": MIXING}).show("create:mix"), "workbench")

    modes = {f.path: f.mode for f in draft.fields}

    assert modes == {"ingredients": "text", "results": "stacks"}


def test_a_wrong_number_or_json_is_named(modpack) -> None:
    session = _opened(modpack, {"create:chute": SHAPED})
    draft = make_draft(session.show("create:chute"), "workbench")
    result = next(f for f in draft.fields if f.path == "result")
    result.rows[0].amount = "many"

    with pytest.raises(ValueError, match=r"Result.*whole number"):
        draft.edits()


def test_a_preview_writes_nothing_and_apply_replaces_the_recipe(modpack) -> None:
    session = _opened(modpack, {"create:chute": SHAPED})
    draft = make_draft(session.show("create:chute"), "workbench")
    next(f for f in draft.fields if f.path == "category").text = "building"

    preview = session.edit("create:chute", draft.edits(), "workbench", dry_run=True)
    assert preview.diff and not preview.written
    session.edit("create:chute", draft.edits(), "workbench")

    data = session.show("create:chute")
    assert default_pack(data) == "workbench"
    assert make_draft(data, "workbench").source == "pack workbench"


def test_confirmations_warn_about_what_is_lost(modpack) -> None:
    modpack.add_datapack("mine", {"create:chute": SHAPED, "create:own": SHAPED})
    session = _opened(modpack, {"create:chute": SHAPED})
    data = session.show("create:chute")

    lines, force = about_disable(
        data, session.disable("create:chute", "mine", dry_run=True), "mine"
    )
    assert force and "lost" in lines[1]
    lines, force = about_disable(
        data, session.disable("create:chute", "workbench", dry_run=True), "workbench"
    )
    assert not force and "pack mine" in lines[-1]
    own = session.show("create:own")
    preview = session.restore("create:own", "mine", dry_run=True)
    assert "will be gone" in about_restore(own, preview, "mine")[-1]


def test_a_new_key_needs_a_letter_and_a_place_in_the_pattern(modpack) -> None:
    session = _opened(modpack, {"create:chute": SHAPED})
    draft = make_draft(session.show("create:chute"), "workbench")
    fields = {f.path: f for f in draft.fields}
    fields["key"].add_row()
    row = fields["key"].rows[-1]
    row.ref = "create:brass_sheet"

    with pytest.raises(ValueError, match="one character"):
        draft.edits()
    row.symbol = "B"
    with pytest.raises(ValueError, match="does not use the key B"):
        draft.edits()
    fields["pattern"].text = '["#B"]'

    assert [e["path"] for e in draft.edits()] == ["key", "pattern"]
    assert session.edit("create:chute", draft.edits(), "workbench", dry_run=True).diff


def test_a_tag_change_is_described_and_written(modpack) -> None:
    session = _opened(modpack, {"create:chute": SHAPED})

    def change(member: str, *, adding: bool, dry_run: bool):
        return session.change_tag(
            "c:plates", "items", member, "workbench", adding=adding, dry_run=dry_run
        )

    preview = change("create:iron_sheet", adding=True, dry_run=True)
    assert "Add create:iron_sheet" in about_tag(preview, "workbench") and preview.diff

    change("create:iron_sheet", adding=True, dry_run=False)
    assert [v.value for v in session.tag("c:plates", "items").values] == ["create:iron_sheet"]
    again = change("create:iron_sheet", adding=True, dry_run=True)
    assert about_tag(again, "workbench")[0] == "Nothing to change."
