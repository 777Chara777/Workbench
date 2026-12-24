"""Check: tags that recipes need."""

import json
from typing import Any

from rserver.cli import main
from rserver.workspace.project import Project
from rserver.workspace.queries import check_project


def _recipe(*ingredients: Any, **extra: Any) -> dict[str, Any]:
    return {
        "type": "create:mixing",
        "ingredients": list(ingredients),
        "results": [{"item": "a:out"}],
        **extra,
    }


def _build(modpack, recipes: dict[str, Any], tags: dict[str, list[str]] | None = None):
    files: dict[str, str | bytes] = {
        modpack.tag_path(tag_id): json.dumps({"values": values})
        for tag_id, values in (tags or {}).items()
    }
    modpack.add_mod("a", recipes, files=files)
    return check_project(Project.open(modpack.root), use_assets=False).report


def _bad(report) -> dict[str, str]:
    return {tag.tag_id: tag.reason for tag in report.bad_tags}


def test_missing_empty_and_unloadable_tags_are_reported(modpack) -> None:
    report = _build(
        modpack,
        {
            "a:r": _recipe(
                {"tag": "c:gone"}, {"tag": "c:void"}, {"tag": "c:broken"}, {"tag": "c:ok"}
            )
        },
        {"c:void": [], "c:broken": ["a:x", "#c:nowhere"], "c:ok": ["a:x"]},
    )

    assert _bad(report) == {
        "c:gone": "no mod or datapack defines this tag",
        "c:void": "this tag is empty",
        "c:broken": "this tag cannot load",
    }
    assert report.described["create:mixing"].clean == 0


def test_fluid_tags_are_looked_up_among_fluids(modpack) -> None:
    report = _build(
        modpack, {"a:r": _recipe({"fluidTag": "c:ok", "amount": 100})}, {"c:ok": ["a:x"]}
    )

    assert [(tag.folder, tag.tag_id) for tag in report.bad_tags] == [("fluids", "c:ok")]


def test_one_usable_alternative_is_enough(modpack) -> None:
    report = _build(
        modpack,
        {
            "a:fine": _recipe([{"tag": "c:gone"}, {"item": "a:x"}]),
            "a:bad": _recipe([{"tag": "c:gone"}, {"tag": "c:also_gone"}]),
        },
    )

    assert sorted(_bad(report)) == ["c:also_gone", "c:gone"]
    assert all(recipes == ["a:bad"] for recipes in report.bad_tags.values())


def test_recipes_with_load_conditions_are_counted_not_reported(modpack) -> None:
    conditions = [{"condition": "fabric:item_tags_populated", "values": ["c:gone"]}]
    guarded = _recipe({"tag": "c:gone"}, **{"fabric:load_conditions": conditions})

    report = _build(modpack, {"a:r": guarded})

    assert report.bad_tags == {} and report.guarded == 1
    assert report.described["create:mixing"].clean == 1


def test_game_tags_are_assumed_when_the_game_was_not_read(modpack) -> None:
    report = _build(
        modpack,
        {"a:r": _recipe({"tag": "minecraft:planks"}, {"tag": "c:wood"})},
        {"c:wood": ["#minecraft:planks"]},
    )

    assert report.bad_tags == {}


def test_check_prints_bad_tags_with_a_hint(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod(
        "a",
        {"a:r": _recipe({"tag": "c:ingot"})},
        files={modpack.tag_path("c:ingots"): json.dumps({"values": ["a:x"]})},
    )

    monkeypatch.setattr("sys.argv", ["server", "check", str(modpack.root), "--no-assets"])

    assert main() == 0

    out = capsys.readouterr().out
    assert "#c:ingot: no mod or datapack defines this tag  (1 recipe: a:r)" in out
    assert "did you mean c:ingots?" in out


def _shaped(result: str, **extra: Any) -> dict[str, Any]:
    return {
        "type": "minecraft:crafting_shaped",
        "key": {"#": {"tag": "gone:plates"}},
        "pattern": ["#"],
        "result": {"item": result},
        **extra,
    }


def test_recipes_for_a_missing_mod_are_listed_instead_of_their_tags(
    modpack, monkeypatch, capsys
) -> None:
    modpack.add_mod("a", {})
    modpack.add_datapack("old", {"gone:boots": _shaped("gone:boots")})
    project = Project.open(modpack.root)

    report = check_project(project).report

    assert report.absent == {"gone": [("gone:boots", "pack old")]}
    assert report.bad_tags == {}
    monkeypatch.setattr("sys.argv", ["server", "check", str(modpack.root)])
    assert main() == 0
    assert "gone: 1 recipe from pack old" in capsys.readouterr().out


def test_conditional_and_listed_namespaces_are_not_called_missing(modpack) -> None:
    condition = {"condition": "fabric:all_mods_loaded", "values": ["gone"]}
    modpack.add_mod(
        "a",
        {
            "a:compat": _shaped("gone:x", **{"fabric:load_conditions": [condition]}),
            "a:script": _shaped("script:x"),
        },
    )
    known = modpack.root / "workbench" / "known_items.txt"
    known.parent.mkdir()
    known.write_text("script:*\n", encoding="utf-8")

    report = check_project(Project.open(modpack.root)).report

    assert report.absent == {}
