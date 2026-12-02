"""Build an overlay from the recipe files that already exist in a datapack."""

from __future__ import annotations

import zipfile
from pathlib import Path

from rserver.recipes.datapack_state import is_disabled, read_pack_json
from rserver.sources.datapack import DatapackInfo
from rserver.workspace.overlay import Disabled, Overlay, OverlayEntry, Override, ResourceKey


def load_overlay(server_root: Path, pack: DatapackInfo) -> tuple[Overlay, list[str]]:
    """Return the overlay for ``pack`` and a list of files that could not be read."""
    entries: dict[ResourceKey, OverlayEntry] = {}
    problems: list[str] = []
    for recipe in pack.recipes:
        try:
            data = read_pack_json(server_root, pack, recipe.archive_path)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            problems.append(f"{recipe.recipe_id}: {exc}")
            continue
        if not isinstance(data, dict):
            problems.append(f"{recipe.recipe_id}: recipe JSON must be an object")
            continue
        key = ResourceKey("recipe", recipe.recipe_id)
        entries[key] = Disabled() if is_disabled(data) else Override(data)
    return Overlay(entries=entries), problems
