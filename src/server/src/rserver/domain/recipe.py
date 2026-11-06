from dataclasses import dataclass

from .ingredient import Ingredient, _is_resource_location


@dataclass(frozen=True, slots=True)
class ItemStack:
    item: str
    count: int = 1

    def __post_init__(self) -> None:
        if not _is_resource_location(self.item):
            raise ValueError(f"Invalid item ID: {self.item}")
        if self.count < 1:
            raise ValueError("Item count must be positive")


@dataclass(frozen=True, slots=True)
class ShapedRecipe:
    recipe_id: str
    pattern: tuple[str, ...]
    key: dict[str, Ingredient]
    result: ItemStack

    def __post_init__(self) -> None:
        if not _is_resource_location(self.recipe_id):
            raise ValueError(f"Invalid recipe ID: {self.recipe_id}")
        if not self.pattern or any(not row for row in self.pattern):
            raise ValueError("Shaped recipe pattern cannot be empty")
        if len({len(row) for row in self.pattern}) != 1:
            raise ValueError("All pattern rows must have the same width")
        used_symbols = set("".join(self.pattern)) - {" "}
        if not used_symbols.issubset(self.key):
            raise ValueError("Recipe pattern uses symbols missing from key")


@dataclass(frozen=True, slots=True)
class ShapelessRecipe:
    recipe_id: str
    ingredients: tuple[Ingredient, ...]
    result: ItemStack

    def __post_init__(self) -> None:
        if not _is_resource_location(self.recipe_id):
            raise ValueError(f"Invalid recipe ID: {self.recipe_id}")
        if not self.ingredients:
            raise ValueError("Shapeless recipe must have at least one ingredient")
        if len(self.ingredients) > 9:
            raise ValueError("Shapeless crafting recipes support at most 9 ingredients")
