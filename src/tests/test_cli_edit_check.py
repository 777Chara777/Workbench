"""`edit` checks a change against the integration of the recipe type."""

import json
from typing import Any

from rserver.cli import main

RECIPE_ID = "create:crushing/amethyst"
CRUSHING: dict[str, Any] = {
    "type": "create:crushing",
    "ingredients": [{"item": "minecraft:amethyst_block"}],
    "results": [{"count": 3, "item": "minecraft:amethyst_shard"}, {"chance": 0.5, "item": "a:b"}],
}


def _crushing(modpack) -> dict[str, Any]:
    key = modpack.profile.result_key
    results = [{"count": 3, key: "minecraft:amethyst_shard"}, {"chance": 0.5, key: "a:b"}]
    return {**CRUSHING, "results": results}


def _time(modpack) -> str:
    return "processing_time" if modpack.profile.name.startswith("1.21") else "processingTime"


def _edit(monkeypatch, modpack, *extra: str, recipe_id: str = RECIPE_ID) -> int:
    argv = [
        "server",
        "edit",
        str(modpack.root),
        recipe_id,
        "--mc-version",
        modpack.profile.name,
        *extra,
    ]
    monkeypatch.setattr("sys.argv", argv)
    return main()


def _written(modpack, recipe_id: str = RECIPE_ID) -> dict[str, Any] | None:
    path = modpack.root / "world" / "datapacks" / "workbench" / modpack.recipe_path(recipe_id)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def test_a_value_outside_the_allowed_range_is_refused(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {RECIPE_ID: _crushing(modpack)})

    code = _edit(monkeypatch, modpack, "--set", "results.1.chance=5")

    assert code == 2
    err = capsys.readouterr().err
    assert "results.1.chance: a probability must be between 0 and 1 (5)" in err
    assert _written(modpack) is None


def test_a_value_of_the_wrong_type_is_refused(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {RECIPE_ID: _crushing(modpack)})

    code = _edit(monkeypatch, modpack, "--set", f"{_time(modpack)}=fast")

    assert code == 2
    assert f"{_time(modpack)}: must be a whole number" in capsys.readouterr().err


def test_no_check_writes_the_change_anyway(modpack, monkeypatch) -> None:
    modpack.add_mod("create", {RECIPE_ID: _crushing(modpack)})

    assert _edit(monkeypatch, modpack, "--set", "results.1.chance=5", "--no-check") == 0
    written = _written(modpack)
    assert written is not None and written["results"][1]["chance"] == 5


def test_a_described_field_can_be_added_without_the_add_flag(modpack, monkeypatch) -> None:
    modpack.add_mod("create", {RECIPE_ID: _crushing(modpack)})

    assert _edit(monkeypatch, modpack, "--set", f"{_time(modpack)}=200") == 0
    written = _written(modpack)
    assert written is not None and written[_time(modpack)] == 200


def test_a_typo_inside_a_stack_is_refused_unless_add_is_given(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {RECIPE_ID: _crushing(modpack)})

    assert _edit(monkeypatch, modpack, "--set", "results.0.chanse=0.5") == 2
    assert "--add" in capsys.readouterr().err
    assert _written(modpack) is None

    assert _edit(monkeypatch, modpack, "--set", "results.0.chanse=0.5", "--add") == 0


def test_problems_that_were_already_there_do_not_block_other_edits(modpack, monkeypatch) -> None:
    odd = {**CRUSHING, "results": [{modpack.profile.result_key: "a:b", "chance": 1.5}]}
    modpack.add_mod("create", {RECIPE_ID: odd})

    assert _edit(monkeypatch, modpack, "--set", f"{_time(modpack)}=100") == 0


def test_an_unknown_item_is_a_warning_and_the_edit_is_written(modpack, monkeypatch, capsys) -> None:
    lang = '{"item.create.known": "Known"}'
    modpack.add_mod("create", {RECIPE_ID: CRUSHING}, files={"assets/create/lang/en_us.json": lang})

    code = _edit(monkeypatch, modpack, "--set", "results.0.item=create:unknwon")

    assert code == 0
    assert "no mod assets define this item" in capsys.readouterr().err
    written = _written(modpack)
    assert written is not None and written["results"][0]["item"] == "create:unknwon"


def test_a_recipe_type_without_a_description_keeps_the_old_rules(
    modpack, monkeypatch, capsys
) -> None:
    modpack.add_mod("other", {"other:thing": {"type": "other:machine", "power": 5}})

    assert _edit(monkeypatch, modpack, "--set", "powr=6", recipe_id="other:thing") == 2
    assert "--add" in capsys.readouterr().err

    assert _edit(monkeypatch, modpack, "--set", "powr=6", "--add", recipe_id="other:thing") == 0
