import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from rserver.integrations.check import check_recipe, check_recipes
from rserver.integrations.describe import render_recipe
from rserver.integrations.loader import IntegrationError, load_builtins, parse_integration
from rserver.integrations.registry import IntegrationRegistry
from rserver.recipes.search import find_mentions

FIXTURES = sorted((Path(__file__).parent / "fixtures" / "create").glob("*.json"))
REGISTRY = load_builtins()


def _integration(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "format": 1,
        "id": "demo",
        "name": "Demo",
        "recipe_types": {
            "demo:smash": {
                "label": "Smash",
                "fields": [
                    {"path": "input", "kind": "stack", "role": "input", "accepts": ["item"]},
                    {"path": "outputs", "kind": "stacks", "role": "output", "accepts": ["item"]},
                    {"path": "time", "kind": "integer", "min": 1},
                ],
            }
        },
    }
    data.update(overrides)
    return data


def _problems(data: Any) -> list[str]:
    with pytest.raises(IntegrationError) as caught:
        parse_integration(data)
    return caught.value.problems


# --- the real samples ---------------------------------------------------------------


def test_the_real_samples_are_present() -> None:
    assert len(FIXTURES) >= 7, "copy the sample recipes into src/tests/fixtures/create/"


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: path.name)
def test_real_recipe_fits_its_description(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    spec = REGISTRY.spec_for(data["type"])

    assert spec is not None, f"{data['type']} is not described"
    assert check_recipe(spec, data, REGISTRY) == []


def test_builtin_integrations_load() -> None:
    by_id = {integration.id: integration for integration in REGISTRY.integrations}
    assert {"create", "vanilla", "farmersdelight", "createaddition"} <= set(by_id)
    assert "create:crushing" in by_id["create"].recipe_types
    assert "minecraft:crafting_shaped" in by_id["vanilla"].recipe_types
    assert "farmersdelight:cutting" in by_id["farmersdelight"].recipe_types
    assert REGISTRY.spec_for("create:nope") is None
    assert REGISTRY.spec_for(None) is None


# --- the loader ---------------------------------------------------------------------


def test_a_valid_file_loads() -> None:
    integration = parse_integration(_integration())
    assert integration.mod_ids == ("demo",)
    assert integration.recipe_types["demo:smash"].field("time") is not None


def test_all_problems_are_reported_together() -> None:
    data = _integration(format=2, colour="red")

    problems = _problems(data)

    assert any("format" in problem for problem in problems)
    assert any("unknown key 'colour'" in problem for problem in problems)


@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ({"path": "x", "kind": "enum"}, "values: is required"),
        ({"path": "x", "kind": "stacks", "role": "output"}, "accepts: is required"),
        ({"path": "x", "kind": "integer", "role": "input"}, "role of a integer field"),
        ({"path": "x", "kind": "integer", "accepts": ["item"]}, "accepts is not used"),
        ({"path": "x", "kind": "wobble"}, "kind must be one of"),
        ({"path": "x", "kind": "integer", "colour": 1}, "unknown key 'colour'"),
        ({"path": "x", "kind": "stacks", "role": "output", "accepts": ["gem"]}, "unknown values"),
        ({"path": "x", "kind": "stack", "accepts": ["item"]}, "role of a stack field"),
        ({"path": "x", "kind": "pattern"}, "needs key_field"),
        ({"path": "x", "kind": "steps"}, "step_types: is required"),
        ({"path": "x", "kind": "integer", "min": "one"}, "must be a number"),
    ],
)
def test_field_mistakes_are_caught(field: dict[str, Any], expected: str) -> None:
    data = _integration()
    data["recipe_types"]["demo:smash"]["fields"] = [field]

    assert any(expected in problem for problem in _problems(data))


def test_duplicate_paths_and_bad_references_are_caught() -> None:
    data = _integration()
    fields = data["recipe_types"]["demo:smash"]["fields"]
    fields.append(dict(fields[0]))
    fields.append({"path": "grid", "kind": "pattern", "key_field": "time"})

    problems = _problems(data)

    assert any("listed twice" in problem for problem in problems)
    assert any("must be a keyed_stacks field" in problem for problem in problems)


def test_invalid_json_text_is_reported(tmp_path: Path) -> None:
    from rserver.integrations.loader import load_integration_file

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")

    with pytest.raises(IntegrationError, match="invalid JSON"):
        load_integration_file(broken)


def test_a_type_cannot_be_described_twice() -> None:
    first = parse_integration(_integration())
    second = parse_integration(_integration(id="other"))

    with pytest.raises(ValueError, match="described by both"):
        IntegrationRegistry([first, second])


# --- checking recipes ---------------------------------------------------------------

DEMO = IntegrationRegistry([parse_integration(_integration())])
SMASH = DEMO.spec_for("demo:smash")


def _check(recipe: dict[str, Any]) -> list[tuple[str, str, str]]:
    assert SMASH is not None
    return [(i.kind, i.path, i.message) for i in check_recipe(SMASH, recipe, DEMO)]


GOOD: dict[str, Any] = {
    "type": "demo:smash",
    "input": {"item": "a:b"},
    "outputs": [{"item": "c:d", "count": 2}],
    "time": 20,
}


def test_a_good_recipe_has_no_issues() -> None:
    assert _check(GOOD) == []


def test_load_conditions_are_never_reported() -> None:
    recipe = {**GOOD, "fabric:load_conditions": [{"condition": "fabric:true"}], "conditions": []}
    assert _check(recipe) == []


def test_unknown_fields_are_undeclared_not_invalid() -> None:
    recipe = deepcopy(GOOD)
    recipe["heat"] = "hot"
    recipe["outputs"][0]["cooldown"] = 5

    assert _check(recipe) == [
        ("undeclared", "heat", "field is not described by the integration"),
        ("undeclared", "outputs.0.cooldown", "field is not described by the integration"),
    ]


@pytest.mark.parametrize(
    ("change", "path", "message"),
    [
        ({"time": "fast"}, "time", "must be a whole number"),
        ({"time": 0}, "time", "must be at least 1"),
        ({"time": True}, "time", "must be a whole number"),
        ({"input": {"item": "a:b", "tag": "c:d"}}, "input", "needs exactly one of"),
        ({"input": {"tag": "c:d"}}, "input", "tag is not accepted here"),
        ({"input": {"item": "Not An ID"}}, "input.item", "is not a valid ID"),
        ({"outputs": [{"item": "c:d", "count": 0}]}, "outputs.0.count", "at least 1"),
        ({"outputs": [{"item": "c:d", "chance": 0.5}]}, "outputs.0.chance", "not used here"),
        ({"outputs": "oops"}, "outputs", "must be a list"),
    ],
)
def test_wrong_values_are_invalid(change: dict[str, Any], path: str, message: str) -> None:
    found = _check({**GOOD, **change})

    assert any(k == "invalid" and p == path and message in m for k, p, m in found), found


def test_a_missing_required_field_is_reported() -> None:
    data = _integration()
    data["recipe_types"]["demo:smash"]["fields"][0]["required"] = True
    registry = IntegrationRegistry([parse_integration(data)])
    spec = registry.spec_for("demo:smash")
    assert spec is not None

    issues = check_recipe(spec, {"type": "demo:smash"}, registry)

    assert [(i.path, i.message) for i in issues] == [("input", "required field is missing")]


def test_chance_meaning_depends_on_the_recipe_type() -> None:
    crushing = {"type": "create:crushing", "ingredients": [{"item": "a:b"}]}
    crushing["results"] = [{"item": "a:c", "chance": 120.0}]
    assembly_spec = REGISTRY.spec_for("create:sequenced_assembly")
    crushing_spec = REGISTRY.spec_for("create:crushing")
    assert assembly_spec is not None and crushing_spec is not None

    in_crushing = check_recipe(crushing_spec, crushing, REGISTRY)
    weights = {
        "type": "create:sequenced_assembly",
        "ingredient": {"item": "a:b"},
        "transitionalItem": {"item": "a:t"},
        "results": [{"item": "a:c", "chance": 120.0}],
        "sequence": [],
    }
    in_assembly = [i for i in check_recipe(assembly_spec, weights, REGISTRY) if "chance" in i.path]

    assert [i.message for i in in_crushing] == ["a probability must be between 0 and 1"]
    assert in_assembly == []


def test_a_pattern_must_be_rectangular_and_use_known_symbols() -> None:
    spec = REGISTRY.spec_for("create:mechanical_crafting")
    assert spec is not None
    recipe = {
        "type": "create:mechanical_crafting",
        "key": {"A": {"item": "a:b"}},
        "pattern": ["AB", "A"],
        "result": {"item": "a:c"},
    }

    messages = [i.message for i in check_recipe(spec, recipe, REGISTRY)]

    assert "all rows must have the same width" in messages
    assert "uses symbols missing from the key" in messages


def test_steps_are_checked_with_the_description_of_their_own_type() -> None:
    spec = REGISTRY.spec_for("create:sequenced_assembly")
    assert spec is not None
    recipe = {
        "type": "create:sequenced_assembly",
        "ingredient": {"item": "a:b"},
        "transitionalItem": {"item": "a:t"},
        "results": [{"item": "a:c", "chance": 1}],
        "sequence": [
            {
                "type": "create:deploying",
                "ingredients": [{"item": "a:t"}],
                "results": [{"item": "a:t"}],
            },
            {"type": "create:filling", "ingredients": [{"item": "a:t"}]},
            {"type": "create:wobble"},
        ],
    }

    found = {(i.kind, i.path, i.message) for i in check_recipe(spec, recipe, REGISTRY)}

    assert ("invalid", "sequence.0.ingredients", "needs at least 2 entries") in found
    assert ("invalid", "sequence.1.ingredients", "needs at least 2 entries") in found
    assert ("undeclared", "sequence.2", "step type has no description") in found
    assert ("invalid", "sequence.2.type", "step type is not allowed here") in found


def test_a_report_counts_each_problem_once_per_recipe() -> None:
    bad = {**GOOD, "outputs": [{"item": "a:b", "cooldown": 1}, {"item": "a:c", "cooldown": 2}]}
    items = [("a:one", "x.jar", bad), ("a:two", "x.jar", bad), ("a:ok", "x.jar", GOOD)]
    items.append(("a:other", "x.jar", {"type": "demo:unknown"}))
    items.append(("a:text", "x.jar", ["not", "an", "object"]))  # type: ignore[arg-type]

    report = check_recipes(items, DEMO)

    stats = report.described["demo:smash"]
    assert (stats.total, stats.clean) == (3, 1)
    key = ("undeclared", "outputs.*.cooldown", "field is not described by the integration")
    assert stats.groups[key].count == 2
    assert report.undescribed["demo:unknown"] == 1
    assert report.unreadable == 1


def test_recipes_inside_a_conditional_wrapper_are_checked() -> None:
    wrapper = {"type": "x:conditional", "recipes": [{"recipe": {**GOOD, "heat": 1}}]}

    report = check_recipes([("a:b", "x.jar", wrapper)], DEMO)

    assert report.described["demo:smash"].total == 1


# --- roles in the search and the description ------------------------------------------


def test_the_search_uses_the_roles_of_the_integration() -> None:
    recipe = {"type": "demo:smash", "input": {"item": "a:b"}}

    guessed = [(m.role, m.path) for m in find_mentions(recipe, "a:b")]
    exact = [(m.role, m.path) for m in find_mentions(recipe, "a:b", integrations=DEMO)]

    assert guessed == [("input", "input.item")]  # "input" is a known name
    renamed = {"type": "demo:smash", "outputs": [{"item": "a:b"}], "input": {"item": "a:x"}}
    assert [m.role for m in find_mentions(renamed, "a:b", integrations=DEMO)] == ["output"]
    assert exact == [("input", "input.item")]


def test_a_recipe_is_described_in_words() -> None:
    path = next(p for p in FIXTURES if "aluminum_ore" in p.name)
    data = json.loads(path.read_text(encoding="utf-8"))

    lines = render_recipe(data, REGISTRY)

    assert lines[0] == "Type: create:crushing (Create: Crushing)"
    assert any(line.startswith("Condition fabric:load_conditions") for line in lines)
    assert "Ingredient [input]:" in lines
    assert "  tag c:aluminum_ores" in lines
    assert "Processing time (ticks): 400" in lines
    assert any("probability 0.75" in line for line in lines)


def test_an_unknown_type_is_shown_as_raw_json() -> None:
    lines = render_recipe({"type": "other:thing", "x": 1}, REGISTRY)

    assert "No integration describes this type. Raw JSON:" in lines
    assert any('"x": 1' in line for line in lines)


def test_undescribed_fields_are_listed_as_kept() -> None:
    data = {
        "type": "create:cutting",
        "ingredients": [{"item": "a:b"}],
        "results": [{"item": "a:c"}],
        "x": 1,
    }

    assert "Not described (kept as is): x" in render_recipe(data, REGISTRY)
