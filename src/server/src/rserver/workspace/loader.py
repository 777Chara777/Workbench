"""Build an overlay from the recipe files that already exist in a datapack."""

from __future__ import annotations

import zipfile
from pathlib import Path

from rserver.recipes.datapack_state import is_disabled, read_pack_json
from rserver.sources.datapack import DatapackInfo
from rserver.sources.tags import pack_tag_files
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
    try:
        tag_files = pack_tag_files(server_root, pack)
    except (OSError, zipfile.BadZipFile) as exc:
        problems.append(f"tags of {pack.name}: {exc}")
        tag_files = []
    for tag_file in tag_files:
        label = f"#{tag_file.tag_id} ({tag_file.folder})"
        try:
            data = read_pack_json(server_root, pack, tag_file.archive_path)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            problems.append(f"{label}: {exc}")
            continue
        if not isinstance(data, dict):
            problems.append(f"{label}: a tag file must be an object")
            continue
        entries[ResourceKey("tag", tag_file.tag_id, tag_file.folder)] = Override(data)
    return Overlay(entries=entries), problems
