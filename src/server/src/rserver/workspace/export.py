"""Write an overlay to a datapack folder."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from rserver.versions import VersionProfile
from rserver.workspace.names import is_folder, is_resource_id
from rserver.workspace.overlay import Overlay, Override, ResourceKey

DisableStyle = Literal["fabric_false", "neoforge_false", "empty_object"]


@dataclass(frozen=True, slots=True)
class ExportResult:
    written: tuple[Path, ...]
    deleted: tuple[Path, ...]


def disable_style_for(loader: str) -> DisableStyle:
    """Pick how to hide a recipe: the loader's "never" condition where it is known."""
    if loader == "fabric":
        return "fabric_false"
    return "neoforge_false" if loader == "neoforge" else "empty_object"


def disabled_recipe_json(style: DisableStyle) -> dict[str, Any]:
    if style == "neoforge_false":
        return {"neoforge:conditions": [{"type": "neoforge:false"}]}
    if style == "fabric_false":
        return {"fabric:load_conditions": [{"condition": "fabric:false"}]}
    return {}


def resource_file(pack_dir: Path, profile: VersionProfile, key: ResourceKey) -> Path:
    """Where a recipe or a tag is stored in a datapack, written the way this version does it."""
    if key.kind == "tag" and not is_folder(key.folder):
        raise ValueError(f"{key.folder!r} is not a kind of tag")
    if not is_resource_id(key.id):
        raise ValueError(f"{key.id!r} is not a resource ID")
    namespace, _, path = key.id.partition(":")
    if key.kind == "tag":
        folder = profile.tag_folder(key.folder)
        return pack_dir / "data" / namespace / "tags" / folder / f"{path}.json"
    return pack_dir / "data" / namespace / profile.recipe_dir / f"{path}.json"


recipe_file = resource_file


def export_overlay(
    overlay: Overlay, pack_dir: Path, profile: VersionProfile, style: DisableStyle
) -> ExportResult:
    """Apply the changes made in this session. Files that were not touched stay as they are."""
    _ensure_pack_meta(pack_dir, profile)
    written: list[Path] = []
    deleted: list[Path] = []
    for key in dict.fromkeys(change.key for change in overlay.history):
        target = resource_file(pack_dir, profile, key)
        entry = overlay.entries.get(key)
        if entry is None:
            if target.is_file():
                target.unlink()
                _remove_empty_parents(target, pack_dir)
                deleted.append(target)
            continue
        data = entry.data if isinstance(entry, Override) else disabled_recipe_json(style)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written.append(target)
    return ExportResult(tuple(written), tuple(deleted))


def _ensure_pack_meta(pack_dir: Path, profile: VersionProfile) -> None:
    meta = pack_dir / "pack.mcmeta"
    if meta.exists():
        return
    pack_dir.mkdir(parents=True, exist_ok=True)
    content = {"pack": {"pack_format": profile.pack_format, "description": "Made with Workbench"}}
    meta.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")


def _remove_empty_parents(path: Path, stop: Path) -> None:
    for parent in path.parents:
        if parent == stop:
            break
        try:
            parent.rmdir()
        except OSError:
            break
