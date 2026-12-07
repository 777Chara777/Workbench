"""The Project class: a server directory opened for work. No output, only data."""

import json
import zipfile

import pytest

from rserver.workspace.project import Project, ProjectError, pack_format_warning

PRESSING = {
    "type": "create:pressing",
    "ingredients": [{"item": "create:brass_ingot"}],
    "results": [{"item": "create:brass_sheet"}],
}


def test_a_path_that_is_not_a_directory_is_refused(tmp_path) -> None:
    with pytest.raises(ProjectError, match="Not a directory"):
        Project.open(tmp_path / "nope")


def test_a_server_without_mods_cannot_be_scanned(tmp_path) -> None:
    with pytest.raises(ProjectError, match="No 'mods' directory"):
        _ = Project.open(tmp_path).scan


def test_the_world_comes_from_server_properties_unless_given(tmp_path) -> None:
    (tmp_path / "server.properties").write_text("level-name=survival\n", encoding="utf-8")

    assert Project.open(tmp_path).world == "survival"
    assert Project.open(tmp_path, world="creative").world == "creative"


def test_the_version_can_be_given_and_unknown_ones_are_refused(tmp_path) -> None:
    assert Project.open(tmp_path, mc_version="1.20.1").profile.pack_format == 15
    with pytest.raises(ProjectError, match=r"Unknown Minecraft version '9\.9'"):
        _ = Project.open(tmp_path, mc_version="9.9").profile


def test_recipes_come_from_mods_and_datapacks(modpack) -> None:
    modpack.add_mod("create", {"create:pressing/a": PRESSING})
    modpack.add_datapack("tweaks", {"create:pressing/b": PRESSING})
    project = Project.open(modpack.root)

    found = list(project.iter_recipes())

    assert {r.recipe_id for r in found} == {"create:pressing/a", "create:pressing/b"}
    assert {r.recipe_id: r.source.startswith("pack ") for r in found} == {
        "create:pressing/a": False,
        "create:pressing/b": True,
    }
    assert {r.recipe_id for r in project.iter_recipes(packs=False)} == {"create:pressing/a"}
    assert {r.recipe_id for r in project.iter_recipes("nothing")} == set()


def test_a_recipe_is_read_from_every_place_that_defines_it(modpack) -> None:
    modpack.add_mod("create", {"create:pressing/a": PRESSING})
    modpack.add_datapack("tweaks", {"create:pressing/a": {**PRESSING, "extra": 1}})

    sources = Project.open(modpack.root).read_recipe("create:pressing/a")

    assert [s.label.startswith("pack ") for s in sources] == [False, True]
    assert sources[1].data["extra"] == 1
    assert all(s.error is None for s in sources)
    assert Project.open(modpack.root).read_recipe("create:nope") == []


def test_an_unreadable_recipe_is_reported_not_raised(modpack) -> None:
    pack = modpack.add_datapack("tweaks", {"create:pressing/a": PRESSING})
    (pack / modpack.recipe_path("create:pressing/a")).write_text("{oops", encoding="utf-8")
    modpack.add_mod("create", {})

    (source,) = Project.open(modpack.root).read_recipe("create:pressing/a")

    assert source.data is None
    assert source.error is not None and "could not read" in source.error


def test_a_new_pack_starts_empty_and_a_missing_one_can_be_required(modpack) -> None:
    modpack.add_datapack("alpha", {})
    project = Project.open(modpack.root)

    session = project.open_pack("fresh")

    assert session.existing is None
    assert session.overlay.entries == {}
    assert session.directory == modpack.root / "world" / "datapacks" / "fresh"
    with pytest.raises(ProjectError, match=r"not found\. Available: alpha"):
        project.open_pack("fresh", must_exist=True)


def test_an_existing_pack_is_loaded_with_its_problems(modpack) -> None:
    pack = modpack.add_datapack("tweaks", {"create:a": {}, "create:b": PRESSING})
    (pack / modpack.recipe_path("create:b")).write_text("{oops", encoding="utf-8")

    session = Project.open(modpack.root).open_pack("tweaks")

    assert [key.id for key in session.overlay.entries] == ["create:a"]
    assert len(session.problems) == 1


def test_a_zip_pack_cannot_be_opened_for_changes(modpack) -> None:
    datapacks = modpack.root / "world" / "datapacks"
    datapacks.mkdir(parents=True)
    with zipfile.ZipFile(datapacks / "packed.zip", "w") as archive:
        archive.writestr("pack.mcmeta", json.dumps({"pack": {"pack_format": 15}}))

    with pytest.raises(ProjectError, match="zip file"):
        Project.open(modpack.root).open_pack("packed.zip")


def test_refresh_makes_new_datapack_files_visible(modpack) -> None:
    modpack.add_mod("create", {})
    project = Project.open(modpack.root)
    assert project.pack_names == []

    modpack.add_datapack("late", {"create:a": {}})
    assert project.pack_names == []  # cached

    project.refresh()
    assert project.pack_names == ["late"]
    assert project.pack_recipe_ids == {"create:a": ["late"]}


def test_a_pack_for_another_version_gets_a_warning(modpack) -> None:
    modpack.add_datapack("tweaks", {})
    project = Project.open(modpack.root, mc_version=modpack.profile.name)
    session = project.open_pack("tweaks")
    assert pack_format_warning(session, project.profile) is None

    meta = modpack.root / "world" / "datapacks" / "tweaks" / "pack.mcmeta"
    meta.write_text(json.dumps({"pack": {"pack_format": 1}}), encoding="utf-8")
    project.refresh()

    warning = pack_format_warning(project.open_pack("tweaks"), project.profile)
    assert warning is not None and "pack_format 1" in warning


def test_a_mod_recipe_that_a_pack_defines_is_shadowed(modpack) -> None:
    modpack.add_mod("create", {"create:pressing/a": PRESSING, "create:pressing/b": PRESSING})
    modpack.add_datapack("tweaks", {"create:pressing/a": {}})
    project = Project.open(modpack.root)

    everything = {(r.recipe_id, r.source.startswith("pack ")) for r in project.iter_recipes()}
    effective = {
        (r.recipe_id, r.source.startswith("pack "))
        for r in project.iter_recipes(include_shadowed=False)
    }

    assert everything == {
        ("create:pressing/a", False),
        ("create:pressing/a", True),
        ("create:pressing/b", False),
    }
    assert effective == {("create:pressing/a", True), ("create:pressing/b", False)}
