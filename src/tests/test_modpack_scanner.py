from __future__ import annotations

import json
import zipfile

import pytest

from rserver.sources.modpack import ModpackScanError, scan_modpack


def _write_jar(path, files: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)


def test_scan_fabric_mod_and_find_recipe_files(tmp_path) -> None:
    mods = tmp_path / "mods"
    mods.mkdir()
    _write_jar(
        mods / "example.jar",
        {
            "fabric.mod.json": json.dumps(
                {"schemaVersion": 1, "id": "example", "name": "Example Mod", "version": "1.2.3"}
            ),
            "data/example/recipe/iron.json": '{"type":"minecraft:crafting_shaped"}',
            "data/other/recipe/nested/gear.json": "{}",
            "assets/example/textures/item/gear.png": "not really a png",
        },
    )

    result = scan_modpack(tmp_path)

    assert len(result.mods) == 1
    mod = result.mods[0]
    assert (mod.mod_id, mod.name, mod.version, mod.loader) == (
        "example",
        "Example Mod",
        "1.2.3",
        "fabric",
    )
    assert [recipe.recipe_id for recipe in mod.recipes] == [
        "example:iron",
        "other:nested/gear",
    ]
    assert result.recipe_count == 2
    assert mod.recipes[0].archive_path == "data/example/recipe/iron.json"


def test_scan_forge_mod_metadata(tmp_path) -> None:
    mods = tmp_path / "mods"
    mods.mkdir()
    _write_jar(
        mods / "forge-example.jar",
        {
            "META-INF/mods.toml": """
                modLoader="javafml"
                [[mods]]
                modId="forge_example"
                version="2.0.0"
                displayName="Forge Example"
            """,
            "data/forge_example/recipe/thing.json": "{}",
        },
    )

    mod = scan_modpack(tmp_path).mods[0]

    assert mod.mod_id == "forge_example"
    assert mod.name == "Forge Example"
    assert mod.version == "2.0.0"
    assert mod.loader == "forge"


def test_scan_unknown_jar_without_recipe_files(tmp_path) -> None:
    mods = tmp_path / "mods"
    mods.mkdir()
    _write_jar(mods / "library.jar", {"README.txt": "library"})

    result = scan_modpack(tmp_path)

    assert result.mods[0].mod_id is None
    assert result.mods[0].loader == "unknown"
    assert result.recipe_count == 0


def test_scan_reports_broken_jar_and_continues(tmp_path) -> None:
    mods = tmp_path / "mods"
    mods.mkdir()
    (mods / "broken.jar").write_text("not a zip", encoding="utf-8")
    _write_jar(mods / "valid.jar", {"fabric.mod.json": '{"id":"valid"}'})

    result = scan_modpack(tmp_path)

    assert len(result.mods) == 1
    assert result.mods[0].mod_id == "valid"
    assert len(result.warnings) == 1
    assert "broken.jar" in result.warnings[0].path


def test_scan_requires_mods_directory(tmp_path) -> None:
    with pytest.raises(ModpackScanError, match="No 'mods' directory"):
        scan_modpack(tmp_path)


def test_only_data_recipe_folders_are_recipes(tmp_path) -> None:
    mods = tmp_path / "mods"
    mods.mkdir()
    _write_jar(
        mods / "example.jar",
        {
            "fabric.mod.json": '{"id":"example"}',
            # Не рецепты:
            "assets/example/recipes/not_a_recipe.json": "{}",
            "assets/example/recipe/not_a_recipe.json": "{}",
            "data/example/loot_table/not_a_recipe.json": "{}",
            "data/example/recipes/not_json.txt": "",
            # Рецепты (до 1.21 и с 1.21):
            "data/example/recipes/old_style.json": "{}",
            "data/example/recipe/new_style.json": "{}",
        },
    )

    result = scan_modpack(tmp_path)

    recipe_ids = sorted(r.recipe_id for r in result.mods[0].recipes)

    assert recipe_ids == ["example:new_style", "example:old_style"]
