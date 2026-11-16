import pytest

from rserver.domain.ingredient import Ingredient
from rserver.domain.recipe import ItemStack, ShapedRecipe


def test_ingredient_creation_with_item():
    ing = Ingredient(item="minecraft:iron_ingot")
    assert ing.item == "minecraft:iron_ingot"
    assert ing.tag is None


def test_ingredient_creation_with_tag():
    ing = Ingredient(tag="minecraft:planks")
    assert ing.tag == "minecraft:planks"
    assert ing.item is None


def test_ingredient_invalid_both_none():
    with pytest.raises(ValueError, match="Ingredient must contain exactly one"):
        Ingredient()


def test_ingredient_invalid_both_set():
    with pytest.raises(ValueError, match="Ingredient must contain exactly one"):
        Ingredient(item="minecraft:iron_ingot", tag="minecraft:planks")


def test_shaped_recipe_creation():
    result = ItemStack(item="minecraft:iron_block", count=1)
    ingredient = Ingredient(item="minecraft:iron_ingot")

    recipe = ShapedRecipe(
        recipe_id="test:iron_block_craft",
        pattern=("III", "III", "III"),
        key={"I": ingredient},
        result=result,
    )

    assert recipe.recipe_id == "test:iron_block_craft"
    assert len(recipe.pattern) == 3

    assert recipe.result.count == 1
