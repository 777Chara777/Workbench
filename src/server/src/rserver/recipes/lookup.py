"""Find a recipe in mod JARs and read its raw JSON."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

from rserver.sources.modpack import ModInfo, ModpackScanResult, RecipeFile


def find_jar_recipes(scan: ModpackScanResult, recipe_id: str) -> list[tuple[ModInfo, RecipeFile]]:
    """Every mod JAR that contains a recipe file with this ID (normally exactly one)."""
    return [
        (mod, recipe)
        for mod in scan.mods
        for recipe in mod.recipes
        if recipe.recipe_id == recipe_id
    ]


def read_jar_recipe(modpack_path: str | Path, mod: ModInfo, recipe: RecipeFile) -> Any:
    with zipfile.ZipFile(Path(modpack_path) / mod.jar_path) as archive:
        return json.loads(archive.read(recipe.archive_path).decode("utf-8-sig"))
