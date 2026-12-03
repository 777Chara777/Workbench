import json
from pathlib import Path
from typing import Any

from rserver.cli import main

RESULTS: list[dict[str, Any]] = [
    {"item": "create:crushed_raw_zinc"},
    {"chance": 0.75, "item": "create:nugget"},
]
CRUSHING: dict[str, Any] = {
    "fabric:load_conditions": [{"condition": "fabric:tags_populated", "values": ["c:zinc_ores"]}],
    "type": "create:crushing",
    "ingredients": [{"tag": "c:zinc_ores"}],
    "processingTime": 400,
    "results": RESULTS,
    "someFutureField": {"keep": "me"},
}
RECIPE_ID = "create:crushing/zinc"


def _run(monkeypatch, *argv: str) -> int:
    monkeypatch.setattr("sys.argv", ["server", *argv])
    return main()


def _pack_file(modpack, pack: str) -> Path:
    return modpack.root / "world" / "datapacks" / pack / modpack.recipe_path(RECIPE_ID)


def _edit(monkeypatch, modpack, *extra: str) -> int:
    return _run(
        monkeypatch,
        "edit",
        str(modpack.root),
        RECIPE_ID,
        "--mc-version",
        modpack.profile.name,
        *extra,
    )


def test_edit_writes_a_patched_copy_of_the_jar_recipe(modpack, monkeypatch) -> None:
    modpack.add_mod("create", {RECIPE_ID: CRUSHING})

    code = _edit(
        monkeypatch, modpack, "--set", "processingTime=200", "--set", "results.1.chance=0.5"
    )

    assert code == 0
    written = json.loads(_pack_file(modpack, "workbench").read_text(encoding="utf-8"))
    assert written == {
        **CRUSHING,
        "processingTime": 200,
        "results": [RESULTS[0], {"chance": 0.5, "item": "create:nugget"}],
    }


def test_dry_run_writes_nothing(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {RECIPE_ID: CRUSHING})

    code = _edit(monkeypatch, modpack, "--set", "processingTime=200", "--dry-run")

    assert code == 0
    assert not (modpack.root / "world" / "datapacks" / "workbench").exists()
    assert '+  "processingTime": 200,' in capsys.readouterr().out


def test_edit_patches_the_pack_recipe_in_place(modpack, monkeypatch) -> None:
    modpack.add_mod("create", {RECIPE_ID: CRUSHING})
    modpack.add_datapack("tweaks", {RECIPE_ID: {**CRUSHING, "processingTime": 100}})

    code = _edit(monkeypatch, modpack, "--pack", "tweaks", "--set", "processingTime=50")

    assert code == 0
    written = json.loads(_pack_file(modpack, "tweaks").read_text(encoding="utf-8"))
    assert written["processingTime"] == 50
    assert written["someFutureField"] == {"keep": "me"}


def test_unknown_recipe_is_an_error(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {RECIPE_ID: CRUSHING})

    code = _run(
        monkeypatch,
        "edit",
        str(modpack.root),
        "create:crushing/nope",
        "--mc-version",
        modpack.profile.name,
        "--set",
        "processingTime=1",
    )

    assert code == 2
    assert "not found" in capsys.readouterr().err


def test_bad_path_writes_nothing(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {RECIPE_ID: CRUSHING})

    code = _edit(monkeypatch, modpack, "--set", "results.9.count=1")

    assert code == 2
    assert "out of range" in capsys.readouterr().err
    assert not _pack_file(modpack, "workbench").exists()


def test_set_without_equals_is_an_error(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {RECIPE_ID: CRUSHING})

    assert _edit(monkeypatch, modpack, "--set", "processingTime") == 2
    assert "--set path=value" in capsys.readouterr().err


def test_warns_when_another_pack_defines_the_recipe(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {RECIPE_ID: CRUSHING})
    modpack.add_datapack("other", {RECIPE_ID: CRUSHING})

    code = _edit(monkeypatch, modpack, "--set", "processingTime=200")

    assert code == 0
    assert "also defined in other" in capsys.readouterr().err


def test_missing_pack_error_lists_available_packs(modpack, monkeypatch, capsys) -> None:
    modpack.add_datapack("alpha", {})

    code = _run(monkeypatch, "list", str(modpack.root), "--pack", "alpa")

    assert code == 2
    assert "Available: alpha" in capsys.readouterr().err


def test_new_field_needs_add_flag(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {RECIPE_ID: CRUSHING})

    assert _edit(monkeypatch, modpack, "--set", "heatRequirment=heated") == 2
    assert "--add" in capsys.readouterr().err
    assert not _pack_file(modpack, "workbench").exists()

    assert _edit(monkeypatch, modpack, "--set", "heatRequirement=heated", "--add") == 0
    written = json.loads(_pack_file(modpack, "workbench").read_text(encoding="utf-8"))
    assert written["heatRequirement"] == "heated"
