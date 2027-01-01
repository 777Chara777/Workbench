"""Recipes as Minecraft 1.21 writes them, seen in a NeoForge modpack."""

import json
import zipfile
from typing import Any

from rserver.integrations.check import check_recipe
from rserver.integrations.loader import load_builtins
from rserver.recipes.datapack_state import is_disabled
from rserver.workspace.effective import result_item
from rserver.workspace.export import disable_style_for, disabled_recipe_json
from rserver.workspace.project import Project
from rserver.workspace.queries import check_project


def _issues(version: str, recipe: dict[str, Any]) -> list[tuple[str, str]]:
    registry = load_builtins(version)
    spec = registry.spec_for(recipe["type"])
    assert spec is not None
    return [(i.kind, i.path) for i in check_recipe(spec, recipe, registry)]


MILK = '{"values": ["a:milk"]}'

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
    assert load_builtins("1.21.1").spec_for("createbigcannons:melting") is None
    assert load_builtins(None).spec_for("createbigcannons:melting") is not None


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


def test_farmers_delight_of_1_21() -> None:
    cooking = {
        "type": "farmersdelight:cooking",
        "container": {"count": 1, "id": "minecraft:bowl"},
        "ingredients": [{"tag": "c:eggs"}],
        "recipe_book_tab": "meals",
        "result": {"count": 1, "id": "farmersdelight:stew"},
    }
    cutting = {
        "type": "farmersdelight:cutting",
        "ingredients": [{"item": "minecraft:acacia_log"}],
        "result": [{"item": {"count": 1, "id": "farmersdelight:tree_bark"}, "chance": 0.5}],
        "sound": {"sound_id": "minecraft:item.axe.strip"},
        "tool": [
            {"type": "farmersdelight:item_ability", "action": "axe_strip"},
            {"tag": "minecraft:axes"},
        ],
    }

    assert _issues("1.21.1", cooking) == []
    assert _issues("1.21.1", cutting) == []
    broken = {**cutting, "result": [{"item": {"count": 0, "id": "a:b"}}]}
    assert _issues("1.21.1", broken) == [("invalid", "result.0.item.count")]
    assert result_item(cutting) == "farmersdelight:tree_bark"


def test_a_tag_with_an_amount_is_a_fluid_tag(modpack) -> None:
    recipe = {
        "type": "create:mixing",
        "ingredients": [{"type": "neoforge:tag", "amount": 250, "tag": "c:milk"}],
        "results": [{"id": "a:b"}],
    }
    modpack.add_mod("create", {"create:r": recipe}, files={"data/c/tags/fluid/milk.json": MILK})

    report = check_project(Project.open(modpack.root, mc_version="1.21.1"), use_assets=False).report

    assert report.bad_tags == {}


def test_the_loader_jar_brings_its_tags(modpack) -> None:
    recipe = {
        "type": "create:pressing",
        "ingredients": [{"tag": "c:slimeballs"}],
        "results": [{"id": "a:b"}],
    }
    modpack.add_mod("create", {"create:r": recipe})
    folder = modpack.root / "libraries/net/neoforged/neoforge/21.1.265"
    folder.mkdir(parents=True)
    with zipfile.ZipFile(folder / "neoforge-21.1.265-universal.jar", "w") as jar:
        jar.writestr("data/c/tags/item/slimeballs.json", '{"values": ["a:slime"]}')

    project = Project.open(modpack.root, mc_version="1.21.1")

    assert check_project(project, use_assets=False).report.bad_tags == {}
    assert [m.mod_id for m in project.scan.mods] == ["neoforge", "create"]


def test_forge_names_the_game_jar_bundled_and_replaces_some_recipes(modpack) -> None:
    def shaped(item: str) -> dict[str, Any]:
        return {
            "type": "minecraft:crafting_shaped",
            "key": {"#": {"item": item}},
            "pattern": ["#"],
            "result": {"id": "minecraft:lever"},
        }

    modpack.add_mod("a", {})
    name = "libraries/net/minecraft/server/1.21.1/server-1.21.1-bundled.jar"
    modpack.add_vanilla(name=name, recipes={"minecraft:lever": shaped("minecraft:stick")})
    folder = modpack.root / "libraries/net/minecraftforge/forge/1.21.1-52.1.24"
    folder.mkdir(parents=True)
    with zipfile.ZipFile(folder / "forge-1.21.1-52.1.24-universal.jar", "w") as jar:
        jar.writestr("data/minecraft/recipe/lever.json", json.dumps(shaped("minecraft:bone")))

    project = Project.open(modpack.root, mc_version="1.21.1")
    found = project.read_recipe("minecraft:lever")

    assert project.vanilla is not None
    assert [source.data["key"]["#"]["item"] for source in found] == ["minecraft:bone"]
