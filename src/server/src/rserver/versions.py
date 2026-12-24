from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class VersionProfile:
    name: str
    pack_format: int
    recipe_dir: str
    result_key: str
    singular_folders: bool = False
    strict_tags: bool = False

    def tag_folder(self, kind: str) -> str:
        """The folder under ``tags/`` for a kind of tag, written the way this version does."""
        return _SINGULAR.get(kind, kind) if self.singular_folders else kind


_SINGULAR = {"items": "item", "blocks": "block", "fluids": "fluid", "entity_types": "entity_type"}


PROFILES = {
    "1.20.1": VersionProfile("1.20.1", pack_format=15, recipe_dir="recipes", result_key="item"),
    "1.21.1": VersionProfile(
        "1.21.1",
        pack_format=48,
        recipe_dir="recipe",
        result_key="id",
        singular_folders=True,
        strict_tags=True,
    ),
}
