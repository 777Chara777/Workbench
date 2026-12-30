"""Recipes as Minecraft 1.21 writes them, seen in a NeoForge modpack."""

from typing import Any

from rserver.integrations.check import check_recipe
from rserver.integrations.loader import load_builtins
from rserver.recipes.datapack_state import is_disabled
from rserver.workspace.export import disable_style_for, disabled_recipe_json
from rserver.workspace.project import Project
from rserver.workspace.queries import check_project


def _issues(version: str, recipe: dict[str, Any]) -> list[tuple[str, str]]:
    registry = load_builtins(version)
    spec = registry.spec_for(recipe["type"])
    assert spec is not None
    return [(i.kind, i.path) for i in check_recipe(spec, recipe, registry)]


FILLING = {
    "type": "create:filling",
    "ingredients": [
        {"type": "neoforge:compound", "ingredients": [{"item": "a:b"}]},
        {"type": "neoforge:single", "amount": 250, "fluid": "create:tea"},
    ],
    "results": [{"id": "create:builders_tea"}],
}
CUTTING = {
    "type": "create:cutting",
    "ingredients": [{"tag": "c:logs"}],
    "processing_time": 50,
    "results": [{"id": "create:shaft", "count": 6}],
}


def test_1_21_recipes_are_read_by_their_own_descriptions() -> None:
    assert _issues("1.21.1", FILLING) == []
    assert _issues("1.21.1", CUTTING) == []


def test_each_version_refuses_the_other_spelling() -> None:
    assert _issues("1.20.1", CUTTING) != []
    old = {**CUTTING, "results": [{"item": "create:shaft"}]}
    assert ("invalid", "results.0") in _issues("1.21.1", old)


def test_descriptions_without_a_1_21_form_are_left_out() -> None:
    assert load_builtins("1.21.1").spec_for("farmersdelight:cooking") is None
    assert load_builtins(None).spec_for("farmersdelight:cooking") is not None


def test_the_game_jar_is_found_among_the_libraries(modpack) -> None:
    modpack.add_mod("a", {})
    name = "libraries/net/minecraft/server/1.21.1/server-1.21.1.jar"
    modpack.add_vanilla(name=name, recipes={})

    vanilla = Project.open(modpack.root).vanilla

    assert vanilla is not None and vanilla.mod.jar_path.replace("\\", "/").startswith(name)


def test_without_the_game_its_items_are_not_called_unknown(modpack) -> None:
    recipe = {
        "type": "create:pressing",
        "ingredients": [{"item": "minecraft:book"}],
        "results": [{"item": "minecraft:paper"}],
    }
    model = {"assets/minecraft/models/item/bow.json": "{}"}
    modpack.add_mod("create", {"create:r": recipe}, files=model)

    report = check_project(Project.open(modpack.root, mc_version="1.20.1")).report

    assert report.unknown_ids == {}


def test_a_result_may_carry_components() -> None:
    recipe = {**CUTTING, "results": [{"id": "create:shaft", "components": {"a:b": 1}}]}

    assert _issues("1.21.1", recipe) == []


def test_neoforge_disables_with_its_own_condition() -> None:
    written = disabled_recipe_json(disable_style_for("neoforge"))
    # The way a mod of a real NeoForge pack switches a recipe off: the rest may stay.
    in_a_mod = {
        "type": "create:mixing",
        "neoforge:conditions": [{"type": "neoforge:false"}],
        "ingredients": [],
        "results": [],
    }

    assert written == {"neoforge:conditions": [{"type": "neoforge:false"}]}
    assert is_disabled(written) and is_disabled(in_a_mod)
    assert not is_disabled({"neoforge:conditions": [{"type": "neoforge:mod_loaded"}]})
