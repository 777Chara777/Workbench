from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class VersionProfile:
    name: str
    pack_format: int
    recipe_dir: str
    result_key: str


PROFILES = {
    "1.20.1": VersionProfile("1.20.1", pack_format=15, recipe_dir="recipes", result_key="item"),
    "1.21.1": VersionProfile("1.21.1", pack_format=48, recipe_dir="recipe", result_key="id"),
}
