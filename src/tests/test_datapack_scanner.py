import json
import zipfile

from rserver.sources.datapack import scan_datapacks


def test_directory_datapack_recipes_are_found(modpack) -> None:
    modpack.add_datapack(
        "remove_other_crafts",
        {
            "create:crushing/x": {},
            "createaddition:rolling/aluminium_rod": {"type": "createaddition:rolling"},
        },
    )

    (pack,) = scan_datapacks(modpack.root, "world").datapacks

    assert pack.name == "remove_other_crafts"
    assert pack.kind == "directory"
    assert pack.pack_format == modpack.profile.pack_format
    assert {r.recipe_id for r in pack.recipes} == {
        "create:crushing/x",
        "createaddition:rolling/aluminium_rod",
    }


def test_zip_datapack_is_scanned(modpack) -> None:
    datapacks = modpack.root / "world" / "datapacks"
    datapacks.mkdir(parents=True)
    with zipfile.ZipFile(datapacks / "packed.zip", "w") as archive:
        archive.writestr("pack.mcmeta", json.dumps({"pack": {"pack_format": 15}}))
        archive.writestr(modpack.recipe_path("create:x"), "{}")

    (pack,) = scan_datapacks(modpack.root, "world").datapacks

    assert pack.kind == "zip"
    assert pack.pack_format == 15
    assert [r.recipe_id for r in pack.recipes] == ["create:x"]


def test_non_recipe_files_are_ignored(modpack) -> None:
    pack_dir = modpack.add_datapack("mixed", {"create:x": {}})
    loot = pack_dir / "data" / "create" / "loot_tables" / "y.json"
    loot.parent.mkdir(parents=True)
    loot.write_text("{}", encoding="utf-8")

    (pack,) = scan_datapacks(modpack.root, "world").datapacks

    assert len(pack.recipes) == 1


def test_missing_datapacks_folder_is_not_an_error(tmp_path) -> None:
    result = scan_datapacks(tmp_path, "world")
    assert result.datapacks == ()
    assert result.warnings == ()
