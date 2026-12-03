from typing import Any

import pytest

from rserver.recipes.editing import EditError, apply_edits, json_diff, parse_value
from rserver.recipes.lookup import find_jar_recipes, read_jar_recipe
from rserver.sources.modpack import scan_modpack

RECIPE: dict[str, Any] = {
    "fabric:load_conditions": [{"condition": "fabric:tags_populated", "values": ["c:zinc_ores"]}],
    "type": "create:crushing",
    "ingredients": [{"tag": "c:zinc_ores"}],
    "processingTime": 400,
    "results": [{"item": "create:crushed_raw_zinc"}, {"chance": 0.75, "item": "create:nugget"}],
    "someFutureField": {"keep": "me"},
}


def test_only_the_named_field_changes() -> None:
    patched, created = apply_edits(RECIPE, [("processingTime", "200")])

    assert patched == {**RECIPE, "processingTime": 200}
    assert created == []


def test_original_is_not_modified() -> None:
    apply_edits(RECIPE, [("results.1.chance", "0.5"), ("someFutureField.keep", "you")])

    assert RECIPE["results"][1]["chance"] == 0.75
    assert RECIPE["someFutureField"] == {"keep": "me"}


def test_list_items_are_addressed_by_number() -> None:
    patched, _ = apply_edits(RECIPE, [("results.1.chance", "0.5")])

    assert patched["results"][1] == {"chance": 0.5, "item": "create:nugget"}
    assert patched["results"][0] == RECIPE["results"][0]


def test_new_field_is_reported() -> None:
    patched, created = apply_edits(RECIPE, [("heatRequirement", "heated")])

    assert patched["heatRequirement"] == "heated"
    assert created == ["heatRequirement"]


@pytest.mark.parametrize(
    "path",
    ["missing.field", "results.9.count", "results.first.count", "type.deeper"],
)
def test_bad_paths_raise(path: str) -> None:
    with pytest.raises(EditError):
        apply_edits(RECIPE, [(path, "1")])


def test_values_are_json_or_plain_text() -> None:
    assert parse_value("5") == 5
    assert parse_value("0.75") == 0.75
    assert parse_value("true") is True
    assert parse_value('["a"]') == ["a"]
    assert parse_value("minecraft:stone") == "minecraft:stone"
    assert parse_value('"5"') == "5"


def test_diff_shows_only_changed_lines() -> None:
    patched, _ = apply_edits(RECIPE, [("processingTime", "200")])

    diff = json_diff(RECIPE, patched, "before", "after")

    changed = [line for line in diff if line.startswith(("+ ", "- "))]
    assert changed == ['-  "processingTime": 400,', '+  "processingTime": 200,']


def test_jar_recipe_is_found_and_read(modpack) -> None:
    modpack.add_mod("create", {"create:crushing/zinc": RECIPE})
    modpack.add_mod("other", {"create:crushing/zinc": {"type": "x"}})
    scan = scan_modpack(modpack.root)

    matches = find_jar_recipes(scan, "create:crushing/zinc")

    assert len(matches) == 2
    mod, recipe_file = matches[0]
    assert read_jar_recipe(scan.modpack_path, mod, recipe_file) == RECIPE
    assert find_jar_recipes(scan, "create:nope") == []
