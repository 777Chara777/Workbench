"""Write an overlay to a datapack folder."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from rserver.versions import VersionProfile
from rserver.workspace.overlay import Overlay, Override

DisableStyle = Literal["fabric_false", "empty_object"]


def disable_style_for(loader: str) -> DisableStyle:
    """Pick how to hide a recipe. Only Fabric has a verified condition format so far."""
    return "fabric_false" if loader == "fabric" else "empty_object"


def disabled_recipe_json(style: DisableStyle) -> dict[str, Any]:
    if style == "fabric_false":
        return {"fabric:load_conditions": [{"condition": "fabric:false"}]}
    return {}


def export_overlay(
    overlay: Overlay, pack_dir: Path, profile: VersionProfile, style: DisableStyle
) -> list[Path]:
    """Write every overlay entry as a file. An existing pack.mcmeta is left untouched."""
    _ensure_pack_meta(pack_dir, profile)
    written: list[Path] = []
    for key, entry in overlay.entries.items():
        data = entry.data if isinstance(entry, Override) else disabled_recipe_json(style)
        namespace, _, path = key.id.partition(":")
        target = pack_dir / "data" / namespace / profile.recipe_dir / f"{path}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written.append(target)
    return written


def _ensure_pack_meta(pack_dir: Path, profile: VersionProfile) -> None:
    meta = pack_dir / "pack.mcmeta"
    if meta.exists():
        return
    pack_dir.mkdir(parents=True, exist_ok=True)
    content = {"pack": {"pack_format": profile.pack_format, "description": "Made with Workbench"}}
    meta.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
