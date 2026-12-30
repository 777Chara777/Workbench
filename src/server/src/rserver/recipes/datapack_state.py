"""Classify recipe files found in datapacks: what each file does to the recipes below it."""

from __future__ import annotations

import json
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from rserver.sources.datapack import DatapackInfo, DatapackScanResult

PackRecipeKind = Literal["disabled", "override", "added", "stale", "unknown_mod", "invalid"]


@dataclass(frozen=True, slots=True)
class PackRecipe:
    recipe_id: str
    pack: str
    archive_path: str
    kind: PackRecipeKind
    recipe_type: str | None = None
    error: str | None = None


def is_disabled(data: Any) -> bool:
    """True for the shapes we know: an empty object, or a loader's "never" condition."""
    if not isinstance(data, dict):
        return False
    if not data:
        return True
    neoforge = data.get("neoforge:conditions")
    if isinstance(neoforge, list) and {"type": "neoforge:false"} in neoforge:
        return True  # all conditions must hold, so one "never" is enough
    return data.get("fabric:load_conditions") == [{"condition": "fabric:false"}]


def read_pack_json(server_root: Path, pack: DatapackInfo, inner_path: str) -> Any:
    location = server_root / pack.path
    if pack.kind == "directory":
        text = (location / inner_path).read_text(encoding="utf-8-sig")
    else:
        with zipfile.ZipFile(location) as archive:
            text = archive.read(inner_path).decode("utf-8-sig")
    return json.loads(text)


def classify_pack_recipes(
    server_root: str | Path,
    packs: DatapackScanResult,
    base_ids: set[str],
    vanilla_known: bool = False,
) -> list[PackRecipe]:
    """Classify every recipe file. ``base_ids`` are the recipe IDs found in mod JARs."""
    root = Path(server_root)
    namespaces = {recipe_id.partition(":")[0] for recipe_id in base_ids}
    if not vanilla_known:
        namespaces.add("minecraft")
    return [
        _classify_one(
            root, pack, recipe.recipe_id, recipe.archive_path, base_ids, namespaces, vanilla_known
        )
        for pack in packs.datapacks
        for recipe in pack.recipes
    ]


def find_conflicts(items: list[PackRecipe]) -> dict[str, list[str]]:
    """Recipe IDs touched by more than one pack. The winner depends on the pack order."""
    names_by_id: dict[str, set[str]] = defaultdict(set)
    for item in items:
        names_by_id[item.recipe_id].add(item.pack)
    return {
        recipe_id: sorted(names)
        for recipe_id, names in sorted(names_by_id.items())
        if len(names) > 1
    }


def _classify_one(
    root: Path,
    pack: DatapackInfo,
    recipe_id: str,
    inner_path: str,
    base_ids: set[str],
    namespaces: set[str],
    vanilla_known: bool,
) -> PackRecipe:
    try:
        data = read_pack_json(root, pack, inner_path)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return PackRecipe(recipe_id, pack.name, inner_path, "invalid", error=str(exc))
    if not isinstance(data, dict):
        error = "Recipe JSON must be an object"
        return PackRecipe(recipe_id, pack.name, inner_path, "invalid", error=error)

    namespace = recipe_id.partition(":")[0]
    disabled = is_disabled(data)
    kind: PackRecipeKind
    if recipe_id in base_ids or (namespace == "minecraft" and not vanilla_known):
        kind = "disabled" if disabled else "override"
    elif namespace in namespaces:
        kind = "stale" if disabled else "added"
    else:
        kind = "unknown_mod"
    raw_type = data.get("type")
    recipe_type = raw_type if isinstance(raw_type, str) else None
    return PackRecipe(recipe_id, pack.name, inner_path, kind, recipe_type)
