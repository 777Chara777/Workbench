"""Adding items to a tag and removing them."""

import json
from pathlib import Path
from typing import Any

import pytest

from rserver.cli import main
from rserver.workspace.project import Project, ProjectError
from rserver.workspace.queries import list_pack
from rserver.workspace.tag_changes import add_to_tag, remove_from_tag

LANG = json.dumps({"item.a.iron": "Iron", "item.a.bar": "Bar", "item.a.new": "New"})
IRON = "c:ingots/iron"


def _values(*values: Any, **extra: Any) -> str:
    return json.dumps({"values": list(values), **extra})


def _server(modpack) -> Project:
    modpack.add_mod(
        "a",
        {},
        files={
            "assets/a/lang/en_us.json": LANG,
            modpack.tag_path(IRON): _values("a:iron", "a:bar"),
            modpack.tag_path("c:all"): _values("#c:ingots/iron", "a:extra"),
        },
    )
    return Project.open(modpack.root, mc_version=modpack.profile.name)


def _file(modpack, pack: str = "workbench", tag: str = IRON) -> Path:
    return modpack.root / "world" / "datapacks" / pack / modpack.tag_path(tag)


def _merged(modpack, tag: str = IRON) -> set[str]:
    resolved = Project.open(modpack.root).tag_index.resolve("items", tag)
    return set(resolved.values) if resolved else set()


# --- adding ---


def test_adding_creates_a_tag_file_that_joins_the_tag(modpack) -> None:
    project = _server(modpack)

    change = add_to_tag(project, IRON, ["a:new", "#c:all"], "workbench")

    assert change.added == ("a:new", "#c:all") and not change.snapshot
    assert json.loads(_file(modpack).read_text(encoding="utf-8")) == {
        "replace": False,
        "values": ["a:new", "#c:all"],
    }
    assert change.written == (_file(modpack),)
    assert {"a:iron", "a:bar", "a:new"} <= _merged(modpack)


def test_adding_what_is_already_there_changes_nothing(modpack) -> None:
    project = _server(modpack)

    change = add_to_tag(project, IRON, ["a:iron"], "workbench")

    assert change.unchanged and change.already_present == ("a:iron",)
    assert not _file(modpack).exists()


def test_adding_extends_the_pack_file_and_keeps_its_flags(modpack) -> None:
    _server(modpack)
    modpack.add_datapack("workbench", {}, tags={IRON: {"replace": True, "values": ["a:iron"]}})
    project = Project.open(modpack.root, mc_version=modpack.profile.name)

    add_to_tag(project, IRON, ["a:new"], "workbench")

    assert json.loads(_file(modpack).read_text(encoding="utf-8")) == {
        "replace": True,
        "values": ["a:iron", "a:new"],
    }


def test_a_missing_namespace_means_minecraft_and_bad_ids_are_refused(modpack) -> None:
    project = _server(modpack)

    change = add_to_tag(project, IRON, ["iron_ingot"], "workbench")
    assert change.added == ("minecraft:iron_ingot",)
    with pytest.raises(ProjectError, match="not a valid item or tag ID"):
        add_to_tag(project, IRON, ["Not Valid"], "workbench")


def test_a_brand_new_tag_can_be_made(modpack) -> None:
    project = _server(modpack)

    add_to_tag(project, "mypack:special", ["a:iron"], "workbench")

    assert _merged(modpack, "mypack:special") == {"a:iron"}


def test_unknown_items_and_tags_get_warnings_with_hints(modpack) -> None:
    project = _server(modpack)

    change = add_to_tag(project, IRON, ["a:barr", "#c:ingots/iorn"], "workbench", dry_run=True)

    by_member = {w.member: w for w in change.warnings}
    assert "no mod assets define this item" in by_member["a:barr"].message
    assert by_member["a:barr"].hints == ("a:bar (1 letter off)",)
    assert by_member["#c:ingots/iorn"].hints == ("c:ingots/iron",)


def test_a_dry_run_shows_the_change_and_writes_nothing(modpack) -> None:
    project = _server(modpack)

    change = add_to_tag(project, IRON, ["a:new"], "workbench", dry_run=True)

    assert change.written == () and change.diff
    assert not _file(modpack).exists()


def test_an_addition_that_a_later_pack_would_drop_is_reported(modpack) -> None:
    _server(modpack)
    modpack.add_datapack("zzz", {}, tags={IRON: {"replace": True, "values": ["z:only"]}})
    project = Project.open(modpack.root, mc_version=modpack.profile.name)

    change = add_to_tag(project, IRON, ["a:new"], "workbench")

    assert change.not_effective == {"a:new": ("pack zzz",)}


# --- removing ---


def test_what_only_this_pack_added_is_just_taken_out_of_its_file(modpack) -> None:
    _server(modpack)
    modpack.add_datapack("workbench", {}, tags={IRON: _values_dict("a:new", "a:other")})
    project = Project.open(modpack.root, mc_version=modpack.profile.name)

    change = remove_from_tag(project, IRON, ["a:new"], "workbench")

    assert not change.snapshot
    assert json.loads(_file(modpack).read_text(encoding="utf-8")) == {
        "replace": False,
        "values": ["a:other"],
    }


def _values_dict(*values: Any) -> dict[str, Any]:
    return {"replace": False, "values": list(values)}


def test_an_emptied_pack_file_is_deleted(modpack) -> None:
    _server(modpack)
    modpack.add_datapack("workbench", {}, tags={IRON: _values_dict("a:new")})
    project = Project.open(modpack.root, mc_version=modpack.profile.name)

    change = remove_from_tag(project, IRON, ["a:new"], "workbench")

    assert change.data is None and change.deleted == (_file(modpack),)
    assert not _file(modpack).exists()


def test_removing_what_a_mod_gives_writes_a_snapshot_with_replace(modpack) -> None:
    project = _server(modpack)

    change = remove_from_tag(project, IRON, ["a:bar"], "workbench")

    assert change.snapshot and change.removed == ("a:bar",)
    assert json.loads(_file(modpack).read_text(encoding="utf-8")) == {
        "replace": True,
        "values": ["a:iron"],
    }
    assert _merged(modpack) == {"a:iron"}


def test_removing_an_item_that_comes_through_an_included_tag_flattens_it(modpack) -> None:
    project = _server(modpack)

    change = remove_from_tag(project, "c:all", ["a:bar"], "workbench")

    assert change.flattened == (IRON,)
    data = json.loads(_file(modpack, tag="c:all").read_text(encoding="utf-8"))
    assert data["replace"] is True
    assert sorted(data["values"]) == ["a:extra", "a:iron"]
    assert _merged(modpack, "c:all") == {"a:iron", "a:extra"}


def test_an_included_tag_can_be_removed_too(modpack) -> None:
    project = _server(modpack)

    change = remove_from_tag(project, "c:all", ["#c:ingots/iron"], "workbench")

    assert change.removed == ("#c:ingots/iron",)
    assert _merged(modpack, "c:all") == {"a:extra"}


def test_optional_entries_stay_optional_in_a_snapshot(modpack) -> None:
    modpack.add_mod(
        "a",
        {},
        files={
            modpack.tag_path(IRON): json.dumps(
                {"values": ["a:iron", {"id": "b:maybe", "required": False}]}
            )
        },
    )
    project = Project.open(modpack.root, mc_version=modpack.profile.name)

    remove_from_tag(project, IRON, ["a:iron"], "workbench")

    data = json.loads(_file(modpack).read_text(encoding="utf-8"))
    assert data == {"replace": True, "values": [{"id": "b:maybe", "required": False}]}


def test_removing_what_is_not_there_changes_nothing(modpack) -> None:
    project = _server(modpack)

    change = remove_from_tag(project, IRON, ["a:ghost", "#c:nothing"], "workbench")

    assert change.unchanged and change.not_found == ("a:ghost", "#c:nothing")
    assert not _file(modpack).exists()


def test_a_removal_that_a_later_pack_undoes_is_reported(modpack) -> None:
    _server(modpack)
    modpack.add_datapack("zzz", {}, tags={IRON: _values_dict("a:bar")})
    project = Project.open(modpack.root, mc_version=modpack.profile.name)

    change = remove_from_tag(project, IRON, ["a:bar"], "workbench")

    assert change.not_effective == {"a:bar": ("pack zzz",)}


def test_removing_from_a_tag_that_does_not_exist_suggests_the_right_one(modpack) -> None:
    project = _server(modpack)

    with pytest.raises(
        ProjectError, match=r"not found among the items tags\. Did you mean c:ingots/iron\?"
    ):
        remove_from_tag(project, "c:ingots/iorn", ["a:iron"], "workbench")


# --- overlays and the command ---


def test_tag_files_of_a_pack_show_up_in_its_overlay_and_listing(modpack) -> None:
    modpack.add_datapack("tweaks", {"create:a": {}}, tags={IRON: _values_dict("a:new")})
    project = Project.open(modpack.root)

    rows = list_pack(project, "tweaks").rows

    assert rows == (("tag", f"#{IRON} (items)"), ("disabled", "create:a")) or set(rows) == {
        ("tag", f"#{IRON} (items)"),
        ("disabled", "create:a"),
    }


def _run(monkeypatch, capsys, modpack, *argv: str) -> tuple[int, str, str]:
    monkeypatch.setattr(
        "sys.argv",
        [
            "server",
            "tags",
            argv[0],
            str(modpack.root),
            *argv[1:],
            "--mc-version",
            modpack.profile.name,
        ],
    )
    code = main()
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_the_add_command_reports_and_writes(modpack, monkeypatch, capsys) -> None:
    _server(modpack)

    code, out, err = _run(monkeypatch, capsys, modpack, "add", IRON, "a:new", "a:iron", "a:nwe")

    assert code == 0
    assert "adding: a:new, a:nwe" in out and "already in the tag: a:iron" in out
    assert "a:nwe: no mod assets define this item" in err
    assert "Run /reload" in out
    assert "a:new" in _file(modpack).read_text(encoding="utf-8")


def test_the_remove_command_explains_the_snapshot(modpack, monkeypatch, capsys) -> None:
    _server(modpack)

    code, out, _ = _run(monkeypatch, capsys, modpack, "remove", IRON, "a:bar")

    assert code == 0
    assert "removing: a:bar" in out
    assert 'writes the whole tag again with "replace": true' in out
    assert _merged(modpack) == {"a:iron"}


def test_tag_commands_can_dry_run_and_reload(modpack, monkeypatch, capsys, rcon_server) -> None:
    _server(modpack)

    _, out, _ = _run(monkeypatch, capsys, modpack, "add", IRON, "a:new", "--dry-run")
    assert "Dry run: nothing was written." in out and not _file(modpack).exists()

    _run(
        monkeypatch,
        capsys,
        modpack,
        "add",
        IRON,
        "a:new",
        "--reload",
        "--rcon-port",
        str(rcon_server.port),
        "--rcon-password",
        "secret",
    )
    assert rcon_server.commands == ["reload"]


def test_a_tag_command_for_a_missing_tag_fails_with_a_hint(modpack, monkeypatch, capsys) -> None:
    _server(modpack)

    code, _, err = _run(monkeypatch, capsys, modpack, "remove", "c:ingots/iorn", "a:iron")

    assert code == 2 and "Did you mean c:ingots/iron?" in err
