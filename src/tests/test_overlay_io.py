from rserver.sources.datapack import scan_datapacks
from rserver.workspace.export import export_overlay
from rserver.workspace.loader import load_overlay
from rserver.workspace.overlay import Disabled, Override, ResourceKey

DISABLED = {"fabric:load_conditions": [{"condition": "fabric:false"}]}
MIXING = {"type": "create:mixing"}


def _load(modpack, name):
    packs = scan_datapacks(modpack.root, "world").datapacks
    pack = next(p for p in packs if p.name == name)
    return load_overlay(modpack.root, pack)


def test_existing_pack_becomes_overlay(modpack) -> None:
    modpack.add_datapack("p", {"create:a": {}, "create:b": DISABLED, "create:c": MIXING})

    overlay, problems = _load(modpack, "p")

    assert problems == []
    assert overlay.entries == {
        ResourceKey("recipe", "create:a"): Disabled(),
        ResourceKey("recipe", "create:b"): Disabled(),
        ResourceKey("recipe", "create:c"): Override(MIXING),
    }
    assert overlay.history == []


def test_broken_file_is_reported_not_loaded(modpack) -> None:
    pack = modpack.add_datapack("p", {"create:a": {}, "create:b": {}})
    (pack / modpack.recipe_path("create:b")).write_text("{oops", encoding="utf-8")

    overlay, problems = _load(modpack, "p")

    assert list(overlay.entries) == [ResourceKey("recipe", "create:a")]
    assert len(problems) == 1
    assert problems[0].startswith("create:b")


def test_untouched_overlay_exports_nothing(modpack) -> None:
    pack = modpack.add_datapack("p", {"create:a": {}})
    overlay, _ = _load(modpack, "p")

    result = export_overlay(overlay, pack, modpack.profile, "fabric_false")

    assert result.written == ()
    assert result.deleted == ()


def test_export_only_touches_changed_files(modpack) -> None:
    pack = modpack.add_datapack("p", {"create:a": {}})
    overlay, _ = _load(modpack, "p")
    overlay.set(ResourceKey("recipe", "create:new"), Disabled())

    result = export_overlay(overlay, pack, modpack.profile, "fabric_false")

    assert [path.name for path in result.written] == ["new.json"]
    untouched = pack / modpack.recipe_path("create:a")
    assert untouched.read_text(encoding="utf-8") == "{}"  # not rewritten in a new style


def test_restore_deletes_file_and_empty_folders(modpack) -> None:
    pack = modpack.add_datapack("p", {"create:crushing/x": {}})
    overlay, _ = _load(modpack, "p")
    overlay.set(ResourceKey("recipe", "create:crushing/x"), None)

    result = export_overlay(overlay, pack, modpack.profile, "fabric_false")

    assert not (pack / modpack.recipe_path("create:crushing/x")).exists()
    assert not (pack / "data").exists()
    assert (pack / "pack.mcmeta").exists()
    assert len(result.deleted) == 1
