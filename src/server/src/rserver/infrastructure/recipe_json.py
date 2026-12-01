"""Read and write vanilla Minecraft crafting recipe JSON files."""

from __future__ import annotations

from typing import Any

from rserver.domain.ingredient import Ingredient
from rserver.domain.recipe import ItemStack, ShapedRecipe, ShapelessRecipe

Recipe = ShapedRecipe | ShapelessRecipe


class RecipeFormatError(ValueError):
    """Raised when JSON does not describe a supported crafting recipe."""


class UnsupportedRecipeType(RecipeFormatError):
    """Raised when the recipe type is valid JSON but not supported yet."""


def parse_recipe(data: dict[str, Any], recipe_id: str) -> Recipe:
    """Parse a vanilla crafting_shaped or crafting_shapeless recipe."""
    recipe_type = data.get("type")
    if recipe_type not in {"minecraft:crafting_shaped", "minecraft:crafting_shapeless"}:
        raise UnsupportedRecipeType(f"Unsupported recipe type: {recipe_type!r}")
    try:
        result = _parse_item_stack(data["result"])
        if recipe_type == "minecraft:crafting_shaped":
            pattern = tuple(data["pattern"])
            key = {symbol: _parse_ingredient(value) for symbol, value in data["key"].items()}
            return ShapedRecipe(recipe_id=recipe_id, pattern=pattern, key=key, result=result)
        if recipe_type == "minecraft:crafting_shapeless":
            ingredients = tuple(_parse_ingredient(value) for value in data["ingredients"])
            return ShapelessRecipe(recipe_id=recipe_id, ingredients=ingredients, result=result)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise RecipeFormatError(f"Invalid {recipe_type!r} recipe {recipe_id!r}: {exc}") from exc

    raise UnsupportedRecipeType(f"Unsupported recipe type: {recipe_type!r}")


def serialize_recipe(recipe: Recipe) -> dict[str, Any]:
    """Serialize a supported recipe into vanilla Minecraft JSON structure."""
    if isinstance(recipe, ShapedRecipe):
        return {
            "type": "minecraft:crafting_shaped",
            "pattern": list(recipe.pattern),
            "key": {symbol: _serialize_ingredient(value) for symbol, value in recipe.key.items()},
            "result": _serialize_item_stack(recipe.result),
        }
    return {
        "type": "minecraft:crafting_shapeless",
        "ingredients": [_serialize_ingredient(value) for value in recipe.ingredients],
        "result": _serialize_item_stack(recipe.result),
    }


def _parse_ingredient(value: Any) -> Ingredient:
    if isinstance(value, list):
        alternatives: list[str] = []
        for option in value:
            if not isinstance(option, dict) or "item" not in option:
                raise ValueError("Ingredient alternatives must be item objects")
            alternatives.append(_namespaced(option["item"]))
        return Ingredient(alternatives=tuple(alternatives))
    if not isinstance(value, dict):
        raise TypeError("Ingredient must be an object or an array of objects")
    if "item" in value:
        return Ingredient(item=_namespaced(value["item"]))
    if "tag" in value:
        return Ingredient(tag=_namespaced(value["tag"]))
    raise ValueError("Ingredient object must contain 'item' or 'tag'")


def _parse_item_stack(value: Any) -> ItemStack:
    if not isinstance(value, dict):
        raise TypeError("Recipe result must be an object")
    return ItemStack(item=_namespaced(value["item"]), count=value.get("count", 1))


def _serialize_ingredient(ingredient: Ingredient) -> dict[str, str] | list[dict[str, str]]:
    if ingredient.item is not None:
        return {"item": ingredient.item}
    if ingredient.tag is not None:
        return {"tag": ingredient.tag}
    return [{"item": item} for item in ingredient.alternatives]


def _serialize_item_stack(stack: ItemStack) -> dict[str, Any]:
    result: dict[str, Any] = {"item": stack.item}
    if stack.count != 1:
        result["count"] = stack.count
    return result


def _namespaced(value: Any) -> Any:
    """Minecraft treats IDs without namespace as minecraft:<id>."""
    if isinstance(value, str) and value and ":" not in value:
        return f"minecraft:{value}"
    return value


def load_recipe(path: str, recipe_id: str) -> Recipe:
    """Load one recipe from a JSON file."""
    import json
    from pathlib import Path

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RecipeFormatError(f"Could not read recipe file {path!r}: {exc}") from exc
    if not isinstance(data, dict):
        raise RecipeFormatError(f"Recipe file {path!r} must contain a JSON object")
    return parse_recipe(data, recipe_id)


def save_recipe(path: str, recipe: Recipe) -> None:
    """Write a recipe as formatted UTF-8 JSON."""
    import json
    from pathlib import Path

    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(serialize_recipe(recipe), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
