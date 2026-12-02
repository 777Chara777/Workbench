"""Shared fixtures: fake modpacks built for each supported Minecraft version."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from rserver.versions import PROFILES, VersionProfile


class ModpackBuilder:
    def __init__(self, root: Path, profile: VersionProfile) -> None:
        self.root = root
        self.profile = profile

    def recipe_path(self, recipe_id: str) -> str:
        namespace, _, path = recipe_id.partition(":")
        return f"data/{namespace}/{self.profile.recipe_dir}/{path}.json"

    def add_mod(self, mod_id: str, recipes: dict[str, Any]) -> None:
        mods = self.root / "mods"
        mods.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(mods / f"{mod_id}.jar", "w") as jar:
            jar.writestr("fabric.mod.json", json.dumps({"id": mod_id}))
            for recipe_id, data in recipes.items():
                jar.writestr(self.recipe_path(recipe_id), json.dumps(data))

    def add_datapack(self, name: str, recipes: dict[str, Any]) -> Path:
        pack = self.root / "world" / "datapacks" / name
        pack.mkdir(parents=True, exist_ok=True)
        meta = {"pack": {"pack_format": self.profile.pack_format, "description": name}}
        (pack / "pack.mcmeta").write_text(json.dumps(meta), encoding="utf-8")
        for recipe_id, data in recipes.items():
            target = pack / self.recipe_path(recipe_id)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(data), encoding="utf-8")
        return pack


@pytest.fixture(params=list(PROFILES.values()), ids=lambda profile: profile.name)
def profile(request: pytest.FixtureRequest) -> VersionProfile:
    return request.param


@pytest.fixture
def modpack(tmp_path: Path, profile: VersionProfile) -> ModpackBuilder:
    return ModpackBuilder(tmp_path, profile)
