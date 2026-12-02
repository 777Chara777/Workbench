from rserver.sources.modpack import scan_modpack


def test_scanner_finds_recipes_in_each_version_layout(modpack) -> None:
    modpack.add_mod("example", {"example:slab": {"type": "minecraft:crafting_shaped"}})
    assert scan_modpack(modpack.root).recipe_count == 1
