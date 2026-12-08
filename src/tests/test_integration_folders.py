"""Descriptions of your own: folders that are read on top of the built-in ones."""

import json
from pathlib import Path
from typing import Any

import pytest

from rserver.cli import main
from rserver.integrations.loader import (
    load_builtins,
    load_registry,
    parse_integration,
    user_integrations_dir,
)
from rserver.integrations.registry import IntegrationRegistry
from rserver.workspace.project import Project


def _description(integration_id: str = "demo", **types: str) -> dict[str, Any]:
    """A small valid description. Each keyword is a recipe type and its label."""
    labels = types or {"demo:machine": "Machine"}
    return {
        "format": 1,
        "id": integration_id,
        "name": integration_id.title(),
        "recipe_types": {
            type_id.replace("__", ":"): {
                "label": label,
                "fields": [{"path": "power", "kind": "integer", "label": "Power"}],
            }
            for type_id, label in labels.items()
        },
    }


def _write(folder: Path, name: str, data: Any) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def test_a_folder_adds_descriptions_to_the_built_in_ones(tmp_path) -> None:
    _write(tmp_path, "demo.json", _description(demo__machine="Machine"))

    load = load_registry([("user folder", tmp_path)])

    spec = load.registry.spec_for("demo:machine")
    assert spec is not None and spec.label == "Machine"
    assert load.registry.spec_for("create:crushing") is not None
    assert load.notes == [] and load.problems == []
    integration = load.registry.integration_for("demo:machine")
    assert integration is not None and integration.origin == "user folder"


def test_a_later_folder_replaces_an_earlier_description(tmp_path) -> None:
    user, server = tmp_path / "user", tmp_path / "server"
    _write(user, "a.json", _description("first", demo__machine="From the user"))
    _write(server, "b.json", _description("second", demo__machine="From the server"))

    load = load_registry([("user folder", user), ("server folder", server)])

    spec = load.registry.spec_for("demo:machine")
    assert spec is not None and spec.label == "From the server"
    assert load.notes == ["demo:machine: second (server folder) replaces first (user folder)"]


def test_a_built_in_description_can_be_replaced(tmp_path) -> None:
    _write(tmp_path, "mine.json", _description("mine", create__crushing="My crushing"))

    load = load_registry([("server folder", tmp_path)])

    spec = load.registry.spec_for("create:crushing")
    assert spec is not None and spec.label == "My crushing"
    assert load.notes == ["create:crushing: mine (server folder) replaces create (built-in)"]
    create = next(i for i in load.registry.integrations if i.id == "create")
    assert "create:crushing" not in load.registry.owned_types(create)
    assert "create:mixing" in load.registry.owned_types(create)


def test_a_broken_file_is_skipped_and_reported_without_stopping_the_rest(tmp_path) -> None:
    _write(tmp_path, "good.json", _description("good"))
    bad = _description("bad")
    bad["recipe_types"]["demo:machine"]["fields"][0]["kind"] = "banana"
    _write(tmp_path, "bad.json", bad)
    _write(tmp_path, "garbage.json", "{not json")
    _write(tmp_path, "notes.txt", "ignored: not a .json file")

    load = load_registry([("user folder", tmp_path)])

    assert load.registry.spec_for("demo:machine") is not None  # from good.json
    text = "\n".join(load.problems)
    assert "bad.json" in text and "kind must be one of" in text
    assert "garbage.json" in text and "invalid JSON" in text
    assert "notes.txt" not in text


def test_a_newer_format_asks_for_an_update() -> None:
    from rserver.integrations.loader import IntegrationError

    data = _description()
    data["format"] = 2

    with pytest.raises(IntegrationError) as caught:
        parse_integration(data)

    assert "newer than this Workbench understands" in "; ".join(caught.value.problems)


def test_missing_folders_are_fine(tmp_path) -> None:
    load = load_registry([("user folder", tmp_path / "nope")])

    assert load.problems == [] and load.registry.spec_for("create:crushing") is not None


def test_the_registry_refuses_a_second_description_unless_told_to_replace() -> None:
    registry = load_builtins()
    other = parse_integration(_description("mine", create__crushing="Mine"))

    with pytest.raises(ValueError, match="described by both create and mine"):
        registry.add(other)
    replaced = registry.add(other, replace=True)

    assert [r.type_id for r in replaced] == ["create:crushing"]
    assert isinstance(registry, IntegrationRegistry)


def test_the_user_folder_can_be_moved_with_an_environment_variable(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("WORKBENCH_CONFIG_DIR", str(tmp_path / "portable"))

    assert user_integrations_dir() == tmp_path / "portable" / "integrations"


# --- in a project and in the commands ---


def _machine_recipe() -> dict[str, Any]:
    return {"type": "demo:machine", "power": 5}


def test_a_server_picks_up_its_own_descriptions(modpack) -> None:
    modpack.add_mod("demo", {"demo:thing": _machine_recipe()})
    _write(modpack.root / "workbench" / "integrations", "demo.json", _description())

    project = Project.open(modpack.root)

    assert project.registry.spec_for("demo:machine") is not None
    assert [f[0] for f in project.integration_folders] == ["user folder", "server folder"]


def test_check_uses_the_servers_descriptions(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod(
        "demo",
        {"demo:thing": _machine_recipe(), "demo:bad": {**_machine_recipe(), "power": "lots"}},
    )
    _write(modpack.root / "workbench" / "integrations", "demo.json", _description())
    monkeypatch.setattr("sys.argv", ["server", "check", str(modpack.root), "--no-assets"])

    assert main() == 0

    out = capsys.readouterr().out
    assert "demo:machine: 2 recipes, 1 without problems" in out
    assert "power: must be a whole number" in out


def test_a_broken_description_file_is_mentioned_when_checking(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("demo", {})
    _write(modpack.root / "workbench" / "integrations", "broken.json", "{oops")
    monkeypatch.setattr("sys.argv", ["server", "check", str(modpack.root), "--no-assets"])

    assert main() == 0

    assert "broken.json" in capsys.readouterr().err


def test_integrations_list_shows_origins_replacements_and_problems(
    modpack, monkeypatch, capsys
) -> None:
    folder = modpack.root / "workbench" / "integrations"
    _write(folder, "mine.json", _description("mine", create__crushing="Mine", demo__machine="M"))
    _write(folder, "broken.json", "{oops")
    monkeypatch.setattr("sys.argv", ["server", "integrations", "list", str(modpack.root)])

    assert main() == 0

    out = capsys.readouterr().out
    assert "built-in:" in out and "server folder:" in out
    assert "create " in out and "1 replaced by a later file" in out
    assert "create:crushing: mine (server folder) replaces create (built-in)" in out
    assert "Files that could not be used:" in out and "broken.json" in out
    assert "(2 files)" in out


def test_validate_accepts_a_good_file_and_says_what_it_replaces(
    tmp_path, monkeypatch, capsys
) -> None:
    path = _write(
        tmp_path, "mine.json", _description("mine", create__crushing="Mine", demo__machine="M")
    )
    monkeypatch.setattr("sys.argv", ["server", "integrations", "validate", str(path)])

    assert main() == 0

    out = capsys.readouterr().out
    assert "OK" in out and "mine (Mine), 2 recipe types" in out
    assert "create:crushing  (replaces the built-in description of create)" in out


def test_validate_lists_every_problem_and_fails(tmp_path, monkeypatch, capsys) -> None:
    bad = _description()
    bad["recipe_types"]["demo:machine"]["fields"][0]["colour"] = "red"
    bad["recipe_types"]["demo:machine"]["fields"].append({"path": "x", "kind": "banana"})
    path = _write(tmp_path, "bad.json", bad)
    monkeypatch.setattr("sys.argv", ["server", "integrations", "validate", str(path)])

    assert main() == 1

    out = capsys.readouterr().out
    assert "FAILED" in out and "unknown key 'colour'" in out and "kind must be one of" in out
