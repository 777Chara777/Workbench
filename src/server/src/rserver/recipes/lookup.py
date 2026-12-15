"""Find a recipe in mod JARs and read its raw JSON."""

from __future__ import annotations

import json
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from rserver.sources.archives import open_jar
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
    with open_jar(Path(modpack_path), mod.jar_path) as archive:
        return json.loads(archive.read(recipe.archive_path).decode("utf-8-sig"))


def iter_jar_recipe_json(
    scan: ModpackScanResult, wanted: Callable[[str], bool] | None = None
) -> Iterator[tuple[ModInfo, RecipeFile, Any]]:
    """Read the recipe files of every JAR, opening each JAR once. Unreadable files are skipped.

    ``wanted`` decides by recipe ID whether a file is read at all.
    """
    root = Path(scan.modpack_path)
    for mod in scan.mods:
        if not mod.recipes:
            continue
        try:
            with open_jar(root, mod.jar_path) as archive:
                for recipe in mod.recipes:
                    if wanted is not None and not wanted(recipe.recipe_id):
                        continue
                    try:
                        data = json.loads(archive.read(recipe.archive_path).decode("utf-8-sig"))
                    except (KeyError, OSError, ValueError, RuntimeError):
                        continue
                    yield mod, recipe, data
        except (OSError, KeyError, zipfile.BadZipFile):
            continue
