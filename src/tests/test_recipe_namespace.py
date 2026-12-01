from rserver.domain.recipe import ShapelessRecipe
from rserver.infrastructure.recipe_json import parse_recipe


def test_ids_without_namespace_default_to_minecraft() -> None:
    recipe = parse_recipe(
        {
            "type": "minecraft:crafting_shapeless",
            "ingredients": [{"item": "redstone"}],
            "result": {"item": "minecraft:redstone_torch"},
        },
        "example:torch",
    )
    assert isinstance(recipe, ShapelessRecipe)
    assert recipe.ingredients[0].item == "minecraft:redstone"
