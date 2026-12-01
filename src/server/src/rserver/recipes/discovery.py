"""Read recipe JSON from mod JARs and classify it for the editor."""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from rserver.infrastructure.recipe_json import (
    RecipeFormatError,
    UnsupportedRecipeType,
    parse_recipe,
)
from rserver.sources.modpack import ModInfo, ModpackScanResult, RecipeFile

RecipeStatus = Literal["parsed", "unsupported", "invalid"]


@dataclass(frozen=True, slots=True)
class DiscoveredRecipe:
    recipe_id: str
    mod_id: str | None
    jar_path: str
    archive_path: str
    recipe_type: str | None
    status: RecipeStatus
    error: str | None = None


def discover_recipes(scan: ModpackScanResult) -> list[DiscoveredRecipe]:
    """Read every recipe file found by the scanner and classify it."""
    root = Path(scan.modpack_path)
    found: list[DiscoveredRecipe] = []
    for mod in scan.mods:
        if not mod.recipes:
            continue
        try:
            with zipfile.ZipFile(root / mod.jar_path) as archive:
                found.extend(_classify(archive, mod, recipe_file) for recipe_file in mod.recipes)
        except (OSError, zipfile.BadZipFile) as exc:
            found.extend(_entry(mod, rf, None, "invalid", str(exc)) for rf in mod.recipes)
    return found


def _classify(archive: zipfile.ZipFile, mod: ModInfo, recipe_file: RecipeFile) -> DiscoveredRecipe:
    try:
        data = json.loads(archive.read(recipe_file.archive_path).decode("utf-8-sig"))
    except (KeyError, OSError, ValueError, RuntimeError) as exc:
        return _entry(mod, recipe_file, None, "invalid", f"Cannot read JSON: {exc}")
    if not isinstance(data, dict):
        return _entry(mod, recipe_file, None, "invalid", "Recipe JSON must be an object")

    raw_type = data.get("type")
    recipe_type = raw_type if isinstance(raw_type, str) else None
    try:
        parse_recipe(data, recipe_file.recipe_id)
    except UnsupportedRecipeType:
        return _entry(mod, recipe_file, recipe_type, "unsupported")
    except RecipeFormatError as exc:
        return _entry(mod, recipe_file, recipe_type, "invalid", str(exc))
    return _entry(mod, recipe_file, recipe_type, "parsed")


def read_recipe_json(modpack_path: str | Path, recipe: DiscoveredRecipe) -> Any:
    """Read the raw JSON of one discovered recipe straight from ist JAR."""
    with zipfile.ZipFile(Path(modpack_path) / recipe.jar_path) as archive:
        return json.loads(archive.read(recipe.archive_path).decode("utf-8-sig"))


def _entry(
    mod: ModInfo,
    recipe_file: RecipeFile,
    recipe_type: str | None,
    status: RecipeStatus,
    error: str | None = None,
) -> DiscoveredRecipe:
    return DiscoveredRecipe(
        recipe_id=recipe_file.recipe_id,
        mod_id=mod.mod_id,
        jar_path=mod.jar_path,
        archive_path=recipe_file.archive_path,
        recipe_type=recipe_type,
        status=status,
        error=error,
    )
