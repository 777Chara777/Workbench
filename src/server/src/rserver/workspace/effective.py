"""One record per recipe ID: the file the game is expected to use, and what it covers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from rserver.recipes.datapack_state import is_disabled
from rserver.workspace.project import Project, RecipeFileData

# none: as the mod has it; added: only datapacks define it;
# replaced: a datapack covers the mod's recipe; disabled: a datapack switches it off.
Change = Literal["none", "added", "replaced", "disabled"]


@dataclass(frozen=True, slots=True)
class EffectiveRecipe:
    recipe_id: str
    source: str  # where the file in effect comes from
    data: Any
    change: Change
    mod_source: str | None  # the JAR that has the recipe, covered or not
    mod_data: Any  # what that JAR says, None without a mod
    packs: tuple[str, ...]  # datapacks that define the ID, in load order


def effective_recipes(project: Project) -> list[EffectiveRecipe]:
    """Every recipe ID once, sorted. The last datapack wins, else the first mod."""
    mods: dict[str, RecipeFileData] = {}
    packs: dict[str, list[RecipeFileData]] = {}
    for item in project.iter_recipes():
        if item.source.startswith("pack "):
            packs.setdefault(item.recipe_id, []).append(item)
        else:
            mods.setdefault(item.recipe_id, item)

    found: list[EffectiveRecipe] = []
    for recipe_id in sorted(mods.keys() | packs.keys()):
        mod = mods.get(recipe_id)
        over = packs.get(recipe_id, [])
        winner = over[-1] if over else mods[recipe_id]
        change: Change = "none"
        if over:
            if isinstance(winner.data, dict) and is_disabled(winner.data):
                change = "disabled"
            else:
                change = "added" if mod is None else "replaced"
        found.append(
            EffectiveRecipe(
                recipe_id,
                winner.source,
                winner.data,
                change,
                mod.source if mod else None,
                mod.data if mod else None,
                tuple(item.source.removeprefix("pack ") for item in over),
            )
        )
    return found
