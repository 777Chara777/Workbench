import pytest

from rserver.domain.ingredient import Ingredient
from rserver.domain.recipe import ItemStack, ShapedRecipe, ShapelessRecipe
from rserver.infrastructure.recipe_json import (
    RecipeFormatError,
    parse_recipe,
    serialize_recipe,
)


def test_parse_and_serialize_shaped_recipe() -> None:
    source = {
        "type": "minecraft:crafting_shaped",
        "pattern": ["III", "III", "III"],
        "key": {"I": {"tag": "minecraft:iron_ingots"}},
        "result": {"item": "minecraft:iron_block"},
    }
    recipe = parse_recipe(source, "test:iron_block")
    assert isinstance(recipe, ShapedRecipe)
    assert recipe.key["I"] == Ingredient(tag="minecraft:iron_ingots")
    assert serialize_recipe(recipe) == source


def test_parse_and_serialize_shapeless_with_alternatives() -> None:
    source = {
        "type": "minecraft:crafting_shapeless",
        "ingredients": [[{"item": "minecraft:coal"}, {"item": "minecraft:charcoal"}]],
        "result": {"item": "minecraft:torch", "count": 4},
    }
    recipe = parse_recipe(source, "test:torch")
    assert isinstance(recipe, ShapelessRecipe)
    assert recipe.ingredients[0].alternatives == ("minecraft:coal", "minecraft:charcoal")
    assert serialize_recipe(recipe) == source


def test_reject_unsupported_recipe_type() -> None:
    with pytest.raises(RecipeFormatError, match="Unsupported recipe type"):
        parse_recipe({"type": "create:crushing"}, "test:unknown")


def test_item_stack_rejects_invalid_count() -> None:
    with pytest.raises(ValueError, match="positive"):
        ItemStack("minecraft:iron_ingot", 0)


def test_shaped_recipe_rejects_missing_key_symbol() -> None:
    with pytest.raises(ValueError, match="missing from key"):
        ShapedRecipe("test:bad", ("XX",), {}, ItemStack("minecraft:stone"))


def test_save_and_load_recipe_file(tmp_path) -> None:
    from rserver.infrastructure.recipe_json import load_recipe, save_recipe

    recipe = ShapelessRecipe(
        recipe_id="test:iron_nugget",
        ingredients=(Ingredient(item="minecraft:iron_ingot"),),
        result=ItemStack("minecraft:iron_nugget", 9),
    )
    path = tmp_path / "data" / "test" / "recipes" / "iron_nugget.json"
    save_recipe(str(path), recipe)
    loaded = load_recipe(str(path), "test:iron_nugget")
    assert loaded == recipe
