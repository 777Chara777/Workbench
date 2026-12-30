"""The game itself: recipes, tags and item names read from the Minecraft server jar."""

import io
import json
import zipfile
from typing import Any

import pytest

from rserver.cli import main
from rserver.sources.archives import open_jar
from rserver.sources.vanilla import find_vanilla
from rserver.workspace.changes import disable_recipes, edit_recipe
from rserver.workspace.project import Project
from rserver.workspace.queries import build_recipe_index, check_project, search_recipes

STICK: dict[str, Any] = {
    "type": "minecraft:crafting_shaped",
    "pattern": ["#", "#"],
    "key": {"#": {"item": "minecraft:bamboo"}},
    "result": {"item": "minecraft:stick", "count": 4},
}


def _stick(modpack) -> dict[str, Any]:
    """The same recipe, spelled the way the version spells a result."""
    return {**STICK, "result": {modpack.profile.result_key: "minecraft:stick", "count": 4}}


def _vanilla(modpack, **options: Any) -> Project:
    modpack.add_mod("create", {})
    modpack.add_vanilla(recipes={"minecraft:stick": _stick(modpack)}, **options)
    return Project.open(modpack.root, mc_version=modpack.profile.name)


# --- finding the jar ---


def test_a_bundled_server_jar_is_found_and_its_recipes_listed(modpack) -> None:
    modpack.add_vanilla(recipes={"minecraft:stick": STICK, "minecraft:chest": STICK})

    found = find_vanilla(modpack.root)

    assert found is not None
    assert found.version == "1.20.1"
    assert found.mod.mod_id == "minecraft" and found.mod.loader == "vanilla"
    assert found.mod.jar_path == "server.jar!minecraft-server"
    assert [r.recipe_id for r in found.mod.recipes] == ["minecraft:chest", "minecraft:stick"]


def test_a_plain_server_jar_works_too(modpack) -> None:
    modpack.add_vanilla(recipes={"minecraft:stick": STICK}, bundled=False)

    found = find_vanilla(modpack.root)

    assert found is not None and found.mod.jar_path == "server.jar"
    assert [r.recipe_id for r in found.mod.recipes] == ["minecraft:stick"]


def test_the_fabric_launcher_can_name_the_jar(modpack) -> None:
    modpack.add_vanilla(name="game/vanilla-1.20.1.jar", recipes={"minecraft:stick": STICK})
    (modpack.root / "fabric-server-launcher.properties").write_text(
        "serverJar=game/vanilla-1.20.1.jar\n", encoding="utf-8"
    )

    found = find_vanilla(modpack.root)

    assert found is not None and found.mod.jar_path.startswith("game")


def test_a_given_path_wins_and_other_jars_are_ignored(modpack, tmp_path_factory) -> None:
    with zipfile.ZipFile(modpack.root / "fabric-server-launch.jar", "w") as jar:
        jar.writestr("net/fabricmc/Main.class", b"")
    assert find_vanilla(modpack.root) is None

    modpack.add_vanilla(name="elsewhere/game.jar", recipes={"minecraft:stick": STICK})
    given = modpack.root / "elsewhere" / "game.jar"

    found = find_vanilla(modpack.root, given)

    assert found is not None and found.mod.jar_path.startswith("elsewhere")


def test_nothing_is_found_without_a_server_jar(tmp_path) -> None:
    assert find_vanilla(tmp_path) is None


def test_a_nested_jar_can_be_opened_by_path(modpack) -> None:
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("a.txt", "inner")
    with zipfile.ZipFile(modpack.root / "outer.jar", "w") as z:
        z.writestr("META-INF/jars/inner.jar", inner.getvalue())

    with open_jar(modpack.root, "outer.jar!META-INF/jars/inner.jar") as archive:
        assert archive.read("a.txt") == b"inner"
    with pytest.raises(KeyError), open_jar(modpack.root, "outer.jar!minecraft-server"):
        pass


# --- in a project ---


def test_the_game_comes_first_among_the_mods(modpack) -> None:
    project = _vanilla(modpack)

    mods = [m.mod_id for m in project.scan.mods]

    assert mods == ["minecraft", "create"]
    assert "minecraft:stick" in project.base_ids


def test_the_version_falls_back_to_the_server_jar(modpack) -> None:
    modpack.add_mod("create", {})
    modpack.add_vanilla(version="1.20.1")
    project = Project.open(modpack.root)

    assert project.minecraft_version == "1.20.1"
    assert project.version_source == "the server jar"

    (modpack.root / "logs").mkdir()
    (modpack.root / "logs" / "latest.log").write_text(
        "Starting minecraft server version 1.20.1\n", encoding="utf-8"
    )
    assert Project.open(modpack.root).version_source == "logs/latest.log"


def test_the_jar_can_be_named_by_an_environment_variable(modpack, monkeypatch) -> None:
    modpack.add_mod("create", {})
    modpack.add_vanilla(name="elsewhere/game.jar", recipes={"minecraft:stick": STICK})
    monkeypatch.setenv("WORKBENCH_VANILLA_JAR", str(modpack.root / "elsewhere" / "game.jar"))

    assert Project.open(modpack.root).vanilla is not None


def test_vanilla_recipes_can_be_found_listed_and_edited(modpack) -> None:
    project = _vanilla(modpack)

    assert [h.recipe_id for h in search_recipes(project, "stick")] == ["minecraft:stick"]
    entries = build_recipe_index(project)
    assert [(e.recipe_id, e.source) for e in entries] == [
        ("minecraft:stick", "server.jar!minecraft-server")
    ]
    assert entries[0].status == "clean"

    change = edit_recipe(project, "minecraft:stick", [("result.count", "8")], "workbench")

    written = (
        modpack.root / "world" / "datapacks" / "workbench" / modpack.recipe_path("minecraft:stick")
    )
    assert change.written == (written,)
    assert json.loads(written.read_text(encoding="utf-8"))["result"]["count"] == 8


def test_disabling_a_vanilla_recipe_checks_it_exists_only_when_the_jar_was_read(modpack) -> None:
    project = _vanilla(modpack)

    result = disable_recipes(project, "workbench", ["minecraft:stick", "minecraft:ghost"])

    assert result.not_found == ("minecraft:ghost",)


def test_without_the_jar_vanilla_recipes_are_simply_assumed(modpack) -> None:
    modpack.add_mod("create", {})
    project = Project.open(modpack.root, mc_version=modpack.profile.name)

    result = disable_recipes(project, "workbench", ["minecraft:stick"])

    assert result.not_found == ()


def test_a_missing_game_recipe_explains_why(modpack) -> None:
    modpack.add_mod("create", {})
    project = Project.open(modpack.root, mc_version=modpack.profile.name)

    with pytest.raises(Exception, match="server jar was not found"):
        edit_recipe(project, "minecraft:stick", [("result.count", "8")], "workbench")


# --- tags, items, packs ---


def test_tags_of_the_game_are_read_and_checked(modpack) -> None:
    modpack.add_mod(
        "create",
        {},
        files={
            modpack.tag_path("c:logs"): json.dumps(
                {"values": ["#minecraft:logs", "#minecraft:nope"]}
            )
        },
    )
    modpack.add_vanilla(
        tags={"minecraft:logs": {"values": ["minecraft:oak_log"]}},
    )
    index = Project.open(modpack.root).tag_index

    logs = index.resolve("items", "c:logs")

    assert logs is not None
    assert set(logs.values) == {"minecraft:oak_log"}
    assert logs.missing == ("minecraft:nope",)  # the game was read, so this one really is missing


def test_tags_of_the_game_are_assumed_when_the_jar_is_not_there(modpack) -> None:
    modpack.add_mod(
        "create",
        {},
        files={modpack.tag_path("c:logs"): json.dumps({"values": ["#minecraft:logs"]})},
    )

    logs = Project.open(modpack.root).tag_index.resolve("items", "c:logs")

    assert logs is not None and logs.missing == ()


def test_item_ids_of_the_game_are_checked_against_its_language_file(modpack) -> None:
    modpack.add_mod(
        "create",
        {
            "create:pressing/x": {
                "type": "create:pressing",
                "ingredients": [{"item": "minecraft:stik"}],
                "results": [{"item": "minecraft:stone"}],
            }
        },
    )
    modpack.add_vanilla()
    project = Project.open(modpack.root, mc_version=modpack.profile.name)

    report = check_project(project).report

    assert set(report.unknown_ids) == {"minecraft:stik"}


def test_a_pack_recipe_for_a_vanilla_recipe_that_does_not_exist_is_stale(modpack) -> None:
    modpack.add_mod("create", {})
    modpack.add_vanilla(recipes={"minecraft:stick": STICK})
    modpack.add_datapack("tweaks", {"minecraft:stick": {}, "minecraft:ghost": {}})
    project = Project.open(modpack.root)

    kinds = {i.recipe_id: i.kind for i in project.classify_datapacks()}

    assert kinds == {"minecraft:stick": "disabled", "minecraft:ghost": "stale"}


# --- the info command ---


def _info(monkeypatch, capsys, modpack, *argv: str) -> str:
    monkeypatch.setattr(
        "sys.argv",
        ["server", *argv[:1], "info", str(modpack.root), *argv[1:]]
        if argv[:1] == ("--vanilla-jar",)
        else ["server", "info", str(modpack.root), *argv],
    )
    assert main() == 0
    return capsys.readouterr().out


def test_info_says_what_was_found(modpack, monkeypatch, capsys) -> None:
    _vanilla(modpack)

    out = _info(monkeypatch, capsys, modpack)

    assert "Minecraft:    1.20.1 (from the server jar)" in out
    assert "Server jar:   server.jar!minecraft-server (1 recipe files)" in out
    assert "Mods:         1 JARs" in out
    assert "World:        world, 0 datapacks" in out
    assert "Descriptions:" in out


def test_info_explains_how_to_point_to_a_missing_jar(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {})

    out = _info(monkeypatch, capsys, modpack, "--mc-version", "1.20.1")

    assert "Server jar:   not found" in out and "WORKBENCH_VANILLA_JAR" in out


def test_info_can_count_tags_and_items(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {})
    modpack.add_vanilla(tags={"minecraft:logs": {"values": ["minecraft:oak_log"]}})

    out = _info(monkeypatch, capsys, modpack, "--full")

    assert "Tags:         1 item tags" in out
    assert "Items:        4 known" in out


def test_the_vanilla_jar_option_is_accepted_before_the_command(
    modpack, monkeypatch, capsys
) -> None:
    modpack.add_mod("create", {})
    modpack.add_vanilla(name="elsewhere/game.jar", recipes={"minecraft:stick": STICK})
    jar = str(modpack.root / "elsewhere" / "game.jar")
    monkeypatch.setattr("sys.argv", ["server", "--vanilla-jar", jar, "info", str(modpack.root)])

    assert main() == 0

    assert "elsewhere" in capsys.readouterr().out


def _pressing(item: str) -> dict[str, Any]:
    return {
        "type": "create:pressing",
        "ingredients": [{"item": item}],
        "results": [{"item": "minecraft:stone"}],
    }


def test_items_that_only_the_games_data_mentions_still_exist(modpack) -> None:
    template = "minecraft:coast_armor_trim_smithing_template"
    modpack.add_mod("create", {"create:pressing/a": _pressing(template)})
    modpack.add_vanilla(
        recipes={
            "minecraft:trim_template": {"result": {"item": template}},
            "minecraft:upgrade": {
                "type": "minecraft:smithing_transform",
                "template": {"item": "minecraft:netherite_upgrade_smithing_template"},
            },
            "minecraft:new_style": {"result": {"id": "minecraft:from_new_result"}},
        },
        tags={
            "minecraft:things": {
                "values": [
                    "minecraft:from_tag",
                    "#minecraft:other",
                    {"id": "minecraft:optional", "required": False},
                ]
            }
        },
    )
    project = Project.open(modpack.root, mc_version=modpack.profile.name)

    catalog = project.catalog()

    for item in (
        template,
        "minecraft:netherite_upgrade_smithing_template",
        "minecraft:from_new_result",
        "minecraft:from_tag",
        "minecraft:optional",
    ):
        assert not catalog.is_unknown(item), item
    assert catalog.is_unknown("minecraft:stik")
    assert check_project(project).report.unknown_ids == {}


def test_a_list_of_known_items_silences_custom_items(modpack) -> None:
    modpack.add_mod(
        "create",
        {
            "create:pressing/a": _pressing("funnymod:plastic"),
            "create:pressing/b": _pressing("other:thing"),
        },
        files={
            "assets/funnymod/lang/en_us.json": json.dumps({"item.funnymod.known": "Known"}),
            "assets/other/lang/en_us.json": json.dumps({"item.other.known": "Known"}),
        },
    )
    folder = modpack.root / "workbench"
    folder.mkdir()
    project = Project.open(modpack.root, mc_version=modpack.profile.name)
    assert set(check_project(project).report.unknown_ids) == {"funnymod:plastic", "other:thing"}

    (folder / "known_items.txt").write_text(
        "# items made by scripts\nfunnymod:plastic  # one item\n\nother:*\n", encoding="utf-8"
    )
    project = Project.open(modpack.root, mc_version=modpack.profile.name)

    assert check_project(project).report.unknown_ids == {}
    catalog = project.catalog()
    assert not catalog.is_unknown("funnymod:plastic")
    assert catalog.is_unknown("funnymod:other")


def test_info_mentions_the_list_of_known_items(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {})
    (modpack.root / "workbench").mkdir()
    (modpack.root / "workbench" / "known_items.txt").write_text("a:b\nc:*\n", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["server", "info", str(modpack.root), "--mc-version", "1.20.1"])

    assert main() == 0

    out = capsys.readouterr().out
    assert "Known items:" in out and "(2 entries)" in out


def test_the_special_recipes_of_the_game_are_described(modpack) -> None:
    modpack.add_mod("create", {})
    modpack.add_vanilla(
        recipes={
            "minecraft:armordye": {
                "type": "minecraft:crafting_special_armordye",
                "category": "equipment",
            },
            "minecraft:pot": {"type": "minecraft:crafting_decorated_pot", "category": "misc"},
        }
    )
    project = Project.open(modpack.root, mc_version=modpack.profile.name)

    statuses = {e.recipe_id: e.status for e in build_recipe_index(project)}

    assert statuses == {"minecraft:armordye": "clean", "minecraft:pot": "clean"}
