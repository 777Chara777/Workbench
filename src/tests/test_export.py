import json

from rserver.workspace.detect import detect_minecraft_version, find_world_name
from rserver.workspace.export import export_overlay
from rserver.workspace.overlay import Disabled, Overlay, ResourceKey


def test_disabled_recipe_is_written_in_profile_folder(modpack) -> None:
    overlay = Overlay()
    overlay.set(ResourceKey("recipe", "create:crushing/amethyst_block"), Disabled())
    pack = modpack.root / "pack"

    export_overlay(overlay, pack, modpack.profile, "fabric_false")

    folder = pack / "data" / "create" / modpack.profile.recipe_dir
    data = json.loads((folder / "crushing" / "amethyst_block.json").read_text(encoding="utf-8"))
    assert data == {"fabric:load_conditions": [{"condition": "fabric:false"}]}
    meta = json.loads((pack / "pack.mcmeta").read_text(encoding="utf-8"))
    assert meta["pack"]["pack_format"] == modpack.profile.pack_format


def test_empty_object_style(modpack) -> None:
    overlay = Overlay()
    overlay.set(ResourceKey("recipe", "create:x"), Disabled())
    pack = modpack.root / "pack"

    export_overlay(overlay, pack, modpack.profile, "empty_object")

    written = pack / "data" / "create" / modpack.profile.recipe_dir / "x.json"
    assert json.loads(written.read_text(encoding="utf-8")) == {}


def test_find_world_name_reads_server_properties(tmp_path) -> None:
    assert find_world_name(tmp_path) == "world"
    (tmp_path / "server.properties").write_text("level-name=survival\n", encoding="utf-8")
    assert find_world_name(tmp_path) == "survival"


def test_detect_minecraft_version_from_log(tmp_path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    line = "[12:00:00] [main/INFO]: Starting minecraft server version 1.20.1\n"
    (logs / "latest.log").write_text(line, encoding="utf-8")
    assert detect_minecraft_version(tmp_path) == "1.20.1"
