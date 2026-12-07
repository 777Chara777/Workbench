"""Changing a server's datapacks through the service layer: results are data, not text."""

import json
from pathlib import Path
from typing import Any

import pytest

from rserver.integrations.check import check_recipes
from rserver.workspace.changes import (
    FixedRecipe,
    SkippedRecipe,
    apply_item_fixes,
    disable_recipes,
    edit_recipe,
    restore_recipes,
)
from rserver.workspace.project import Project, ProjectError
from rserver.workspace.queries import check_project

CRUSHING: dict[str, Any] = {
    "type": "create:crushing",
    "ingredients": [{"item": "minecraft:amethyst_block"}],
    "results": [{"count": 3, "item": "minecraft:amethyst_shard"}],
}
RID = "create:crushing/amethyst"
LANG = '{"item.create.brass_ingot": "Brass Ingot", "item.create.brass_sheet": "Brass Sheet"}'


def _project(modpack, **options: Any) -> Project:
    return Project.open(modpack.root, mc_version=modpack.profile.name, **options)


def _file(modpack, pack: str, recipe_id: str = RID) -> Path:
    return modpack.root / "world" / "datapacks" / pack / modpack.recipe_path(recipe_id)


def _json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


# --- disable and restore ---


def test_disable_reports_what_it_did(modpack) -> None:
    modpack.add_mod("create", {RID: CRUSHING})
    modpack.add_datapack("workbench", {"create:old": {}, "create:custom": CRUSHING})

    result = disable_recipes(
        _project(modpack), "workbench", [RID, "create:old", "create:custom", "create:ghost"]
    )

    assert result.changed == (RID, "create:ghost")
    assert result.already_disabled == ("create:old",)
    assert result.kept_custom == ("create:custom",)
    assert result.not_found == ("create:ghost",)
    assert result.loader == "fabric" and result.profile.name == modpack.profile.name
    assert {p.name for p in result.written} == {"amethyst.json", "ghost.json"}
    assert _json(_file(modpack, "workbench")) == {
        "fabric:load_conditions": [{"condition": "fabric:false"}]
    }


def test_force_replaces_a_custom_recipe_by_a_disabled_one(modpack) -> None:
    modpack.add_mod("create", {RID: CRUSHING})
    modpack.add_datapack("workbench", {RID: CRUSHING})

    result = disable_recipes(_project(modpack), "workbench", [RID], force=True)

    assert result.changed == (RID,) and result.kept_custom == ()


def test_disable_changes_nothing_when_there_is_nothing_to_do(modpack) -> None:
    modpack.add_mod("create", {})
    modpack.add_datapack("workbench", {"create:old": {}})

    result = disable_recipes(_project(modpack), "workbench", ["create:old"])

    assert result.changed == () and result.written == ()


def test_restore_removes_the_file_and_names_what_was_not_there(modpack) -> None:
    modpack.add_mod("create", {RID: CRUSHING})
    modpack.add_datapack("workbench", {RID: {}})

    result = restore_recipes(_project(modpack), "workbench", [RID, "create:other"])

    assert result.changed == (RID,) and result.not_in_pack == ("create:other",)
    assert len(result.deleted) == 1 and not _file(modpack, "workbench").exists()


def test_restore_needs_the_pack_to_exist(modpack) -> None:
    modpack.add_mod("create", {})

    with pytest.raises(ProjectError, match="not found"):
        restore_recipes(_project(modpack), "nope", [RID])


# --- edit ---


def test_edit_returns_the_diff_and_writes_a_copy(modpack) -> None:
    modpack.add_mod("create", {RID: {**CRUSHING, "someFutureField": {"keep": 1}}})

    result = edit_recipe(_project(modpack), RID, [("results.0.count", "4")], "workbench")

    assert not result.unchanged
    assert result.patched["results"][0]["count"] == 4
    assert result.original["results"][0]["count"] == 3
    assert any(line.startswith("+") and "4" in line for line in result.diff)
    assert [p.name for p in result.written] == ["amethyst.json"]
    assert _json(_file(modpack, "workbench"))["someFutureField"] == {"keep": 1}


def test_a_dry_run_edit_writes_nothing(modpack) -> None:
    modpack.add_mod("create", {RID: CRUSHING})

    result = edit_recipe(
        _project(modpack), RID, [("results.0.count", "4")], "workbench", dry_run=True
    )

    assert result.written == () and result.diff
    assert not _file(modpack, "workbench").exists()


def test_an_edit_that_changes_nothing_says_so(modpack) -> None:
    modpack.add_mod("create", {RID: CRUSHING})

    result = edit_recipe(_project(modpack), RID, [("results.0.count", "3")], "workbench")

    assert result.unchanged and result.written == ()


def test_an_edit_that_breaks_the_description_is_refused(modpack) -> None:
    modpack.add_mod("create", {RID: CRUSHING})

    with pytest.raises(ProjectError, match="breaks the description of create:crushing"):
        edit_recipe(_project(modpack), RID, [("results.0.count", "0")], "workbench")
    with pytest.raises(ProjectError, match="Recipe create:nope was not found"):
        edit_recipe(_project(modpack), "create:nope", [("a", "1")], "workbench")


def test_an_unknown_item_is_a_warning_with_guesses(modpack) -> None:
    modpack.add_mod(
        "create",
        {RID: CRUSHING},
        files={"assets/create/lang/en_us.json": LANG},
    )

    result = edit_recipe(
        _project(modpack), RID, [("results.0.item", "create:brass_sheat")], "workbench"
    )

    (warning,) = result.item_warnings
    assert warning.issue.detail == "create:brass_sheat"
    assert [h.item_id for h in warning.hints] == ["create:brass_sheet"]


def test_edit_names_the_other_packs_that_define_the_recipe(modpack) -> None:
    modpack.add_mod("create", {RID: CRUSHING})
    modpack.add_datapack("other", {RID: CRUSHING})

    result = edit_recipe(_project(modpack), RID, [("results.0.count", "4")], "workbench")

    assert result.other_packs == ("other",)


# --- fixing item IDs ---


def _typo_recipe() -> dict[str, Any]:
    return {
        "type": "create:pressing",
        "ingredients": [{"item": "create:brass_ingot"}],
        "results": [{"item": "create:brass_sheat"}],
    }


def test_fixes_are_applied_to_the_pack_or_overridden_for_mods(modpack) -> None:
    modpack.add_mod(
        "create",
        {"create:pressing/from_mod": _typo_recipe()},
        files={"assets/create/lang/en_us.json": LANG},
    )
    modpack.add_datapack("tweaks", {"create:pressing/in_pack": _typo_recipe()})
    project = _project(modpack)
    outcome = check_project(project)
    assert outcome.catalog is not None

    fixed = apply_item_fixes(project, outcome.report, outcome.catalog, unsafe=True)

    kinds = {
        i.recipe_id: (type(i).__name__, i.target) for i in fixed.items if isinstance(i, FixedRecipe)
    }
    assert kinds == {
        "create:pressing/from_mod": ("FixedRecipe", "workbench"),
        "create:pressing/in_pack": ("FixedRecipe", "tweaks"),
    }
    assert len(fixed.written) == 2 and not fixed.dry_run
    again = check_project(_project(modpack))
    assert again.report.unknown_ids == {}


def test_a_dry_run_fix_carries_the_diff_and_writes_nothing(modpack) -> None:
    modpack.add_mod(
        "create",
        {"create:pressing/a": _typo_recipe()},
        files={"assets/create/lang/en_us.json": LANG},
    )
    project = _project(modpack)
    outcome = check_project(project)
    assert outcome.catalog is not None

    fixed = apply_item_fixes(project, outcome.report, outcome.catalog, dry_run=True)

    (item,) = fixed.items
    assert isinstance(item, FixedRecipe) and item.diff
    assert item.changes == (("results.0.item", "create:brass_sheat", "create:brass_sheet"),)
    assert fixed.written == () and fixed.dry_run
    assert not (modpack.root / "world").exists()


def test_check_leaves_out_a_mod_recipe_that_a_pack_overrides(modpack) -> None:
    modpack.add_mod(
        "create",
        {"create:pressing/a": _typo_recipe()},
        files={"assets/create/lang/en_us.json": LANG},
    )
    modpack.add_datapack("tweaks", {"create:pressing/a": _typo_recipe()})

    report = check_project(_project(modpack)).report

    assert [(u.recipe_id, u.source) for u in report.uses] == [("create:pressing/a", "pack tweaks")]


def test_a_fix_never_touches_a_mod_recipe_that_a_pack_overrides(modpack) -> None:
    modpack.add_mod(
        "create",
        {"create:pressing/a": _typo_recipe()},
        files={"assets/create/lang/en_us.json": LANG},
    )
    modpack.add_datapack("tweaks", {"create:pressing/a": _typo_recipe()})
    project = _project(modpack)
    catalog = project.catalog()
    # A report that still contains the mod's copy, as one made without the shadow rule would.
    everything = ((r.recipe_id, r.source, r.data) for r in project.iter_recipes())
    report = check_recipes(everything, project.registry, None, catalog)

    fixed = apply_item_fixes(project, report, catalog, unsafe=True)

    skipped = [i for i in fixed.items if isinstance(i, SkippedRecipe)]
    assert [s.reason for s in skipped] == ["a datapack (tweaks) overrides it"]
    assert not (modpack.root / "world" / "datapacks" / "workbench").exists()


def test_nothing_is_planned_when_no_item_is_unknown(modpack) -> None:
    modpack.add_mod("create", {"create:pressing/a": _typo_recipe() | {"results": []}})
    project = _project(modpack)
    report = check_recipes([], project.registry)

    fixed = apply_item_fixes(project, report, project.catalog())

    assert fixed.items == () and fixed.written == () and not fixed.plan.fixes
