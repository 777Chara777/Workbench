"""Read-only operations on a Project."""

from typing import Any

from rserver.workspace.project import Project
from rserver.workspace.queries import (
    build_recipe_index,
    check_project,
    collect_samples,
    list_pack,
    search_recipes,
)

CLEAN: dict[str, Any] = {
    "type": "create:pressing",
    "ingredients": [{"item": "create:brass_ingot"}],
    "results": [{"item": "create:brass_sheet"}],
}
BROKEN: dict[str, Any] = {**CLEAN, "results": [{"item": "create:brass_sheet", "chance": 5}]}
LANG = '{"item.create.brass_ingot": "Brass Ingot", "item.create.brass_sheet": "Brass Sheet"}'


def _statuses(project: Project) -> dict[str, tuple[str | None, str, int]]:
    return {
        e.recipe_id: (e.recipe_type, e.status, e.issue_count) for e in build_recipe_index(project)
    }


def test_the_recipe_index_classifies_every_recipe(modpack) -> None:
    wrapper = {"type": "porting_lib:conditional", "recipes": [{"recipe": CLEAN}]}
    modpack.add_mod(
        "create",
        {
            "create:pressing/clean": CLEAN,
            "create:pressing/broken": BROKEN,
            "other:machine/x": {"type": "other:machine"},
            "create:pressing/wrapped": wrapper,
        },
    )
    modpack.add_datapack("removed", {"create:pressing/gone": {}})

    statuses = _statuses(Project.open(modpack.root))

    assert statuses == {
        "create:pressing/clean": ("create:pressing", "clean", 0),
        "create:pressing/broken": ("create:pressing", "issues", 1),
        "other:machine/x": ("other:machine", "undescribed", 0),
        "create:pressing/wrapped": ("create:pressing", "clean", 0),
        "create:pressing/gone": (None, "disabled", 0),
    }


def test_a_file_that_is_not_an_object_counts_as_having_issues(modpack) -> None:
    modpack.add_mod("create", {"create:pressing/list": ["not", "an", "object"]})

    assert _statuses(Project.open(modpack.root)) == {"create:pressing/list": (None, "issues", 1)}


def test_the_index_is_sorted_and_lists_every_source(modpack) -> None:
    modpack.add_mod("create", {"create:pressing/b": CLEAN, "create:pressing/a": CLEAN})
    modpack.add_datapack("tweaks", {"create:pressing/a": BROKEN})

    entries = build_recipe_index(Project.open(modpack.root))

    assert [(e.recipe_id, e.source.startswith("pack "), e.status) for e in entries] == [
        ("create:pressing/a", False, "clean"),
        ("create:pressing/a", True, "issues"),
        ("create:pressing/b", False, "clean"),
    ]


def test_search_returns_sorted_hits_and_honours_filters(modpack) -> None:
    other = {**CLEAN, "type": "create:cutting"}
    modpack.add_mod("create", {"create:pressing/b": CLEAN, "create:cutting/a": other})
    modpack.add_mod("zzz", {"zzz:thing": CLEAN})
    project = Project.open(modpack.root)

    hits = search_recipes(project, "brass_sheet")
    assert [h.recipe_id for h in hits] == ["create:cutting/a", "create:pressing/b", "zzz:thing"]

    assert [
        h.recipe_id for h in search_recipes(project, "brass", recipe_type="create:cutting")
    ] == ["create:cutting/a"]
    assert [h.recipe_id for h in search_recipes(project, "brass", namespace="zzz")] == ["zzz:thing"]
    assert search_recipes(project, "brass_ingot", role="output") == []


def test_check_reports_problems_and_unknown_items(modpack) -> None:
    typo = {**CLEAN, "results": [{"item": "create:brass_sheat"}]}
    modpack.add_mod(
        "create",
        {"create:pressing/typo": typo, "create:pressing/broken": BROKEN},
        files={"assets/create/lang/en_us.json": LANG},
    )

    outcome = check_project(Project.open(modpack.root, mc_version=modpack.profile.name))

    assert outcome.catalog is not None
    stats = outcome.report.described["create:pressing"]
    assert (stats.total, stats.clean) == (2, 0)
    assert set(outcome.report.unknown_ids) == {"create:brass_sheat"}
    assert [u.path for u in outcome.report.uses] == ["results.0.item"]


def test_check_can_skip_item_ids_or_a_namespace(modpack) -> None:
    typo = {**CLEAN, "results": [{"item": "create:brass_sheat"}]}
    modpack.add_mod(
        "create", {"create:pressing/typo": typo}, files={"assets/create/lang/en_us.json": LANG}
    )
    project = Project.open(modpack.root, mc_version=modpack.profile.name)

    assert check_project(project, use_assets=False).catalog is None
    assert check_project(project, skip_namespaces=("create",)).report.unknown_ids == {}


def test_check_warns_when_the_descriptions_were_made_for_another_version(modpack) -> None:
    modpack.add_mod("create", {})

    old = check_project(Project.open(modpack.root, mc_version="1.20.1"), use_assets=False)
    new = check_project(Project.open(modpack.root, mc_version="1.21.1"), use_assets=False)

    assert not [w for w in old.warnings if "was checked against" in w]
    assert any("this server runs 1.21.1" in w for w in new.warnings)


def test_samples_take_a_few_recipes_of_each_type_from_the_mods(modpack) -> None:
    cutting = {**CLEAN, "type": "create:cutting"}
    modpack.add_mod(
        "create",
        {f"create:pressing/{n}": CLEAN for n in "abc"}
        | {"create:cutting/x": cutting, "create:other/untyped": {"no": "type"}},
    )
    modpack.add_datapack("tweaks", {"create:pressing/from_pack": CLEAN})

    samples = collect_samples(Project.open(modpack.root), per_type=2)

    by_type = {
        s.recipe_type: [x.recipe_id for x in samples if x.recipe_type == s.recipe_type]
        for s in samples
    }
    assert len(by_type["create:pressing"]) == 2
    assert by_type["create:cutting"] == ["create:cutting/x"]
    assert by_type["no_type"] == ["create:other/untyped"]
    assert "create:pressing/from_pack" not in {s.recipe_id for s in samples}


def test_a_pack_listing_tells_disabled_from_custom(modpack) -> None:
    modpack.add_datapack("tweaks", {"create:b": {}, "create:a": CLEAN})

    listing = list_pack(Project.open(modpack.root), "tweaks")

    assert listing.rows == (("custom", "create:a"), ("disabled", "create:b"))
