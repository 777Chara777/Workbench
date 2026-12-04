"""Shapes found by running `check` on a real modpack, kept as regression tests."""

from typing import Any

from rserver.cli import main
from rserver.integrations.check import check_recipe, check_recipes
from rserver.integrations.describe import render_recipe
from rserver.integrations.loader import load_builtins, parse_integration
from rserver.integrations.registry import IntegrationRegistry
from rserver.recipes.search import search_recipe

REGISTRY = load_builtins()


def _problems(recipe: dict[str, Any]) -> list[tuple[str, str, str]]:
    spec = REGISTRY.spec_for(recipe["type"])
    assert spec is not None, f"{recipe['type']} is not described"
    return [(i.kind, i.path, i.message) for i in check_recipe(spec, recipe, REGISTRY)]


def _deploying(*ingredients: Any) -> dict[str, Any]:
    return {
        "type": "create:deploying",
        "ingredients": list(ingredients),
        "results": [{"item": "create:incomplete_track"}],
    }


# --- ingredients that are a list of alternatives ----------------------------------------


def test_an_input_may_be_a_list_of_alternatives() -> None:
    alternatives = [{"item": "iron_nugget"}, {"tag": "c:nuggets/zinc"}]

    assert _problems(_deploying({"item": "create:incomplete_track"}, alternatives)) == []


def test_alternatives_are_not_valid_in_results() -> None:
    recipe = _deploying({"item": "a:b"}, {"item": "a:c"})
    recipe["results"] = [[{"item": "a:d"}, {"item": "a:e"}]]

    assert ("invalid", "results.0", "must be an object") in _problems(recipe)


def test_alternatives_cannot_be_empty_or_nested() -> None:
    empty = _problems(_deploying({"item": "a:b"}, []))
    nested = _problems(_deploying({"item": "a:b"}, [[{"item": "a:c"}]]))

    assert ("invalid", "ingredients.1", "a list of alternatives cannot be empty") in empty
    assert ("invalid", "ingredients.1.0", "must be an object") in nested


def test_each_alternative_is_checked_like_a_stack() -> None:
    problems = _problems(_deploying({"item": "a:b"}, [{"item": "a:c"}, {"fluid": "a:water"}]))

    assert any(kind == "invalid" and path == "ingredients.1.1" for kind, path, _ in problems)


# --- details of real recipes --------------------------------------------------------------


def test_ids_without_a_namespace_are_valid() -> None:
    assert _problems(_deploying({"item": "stripped_jungle_log"}, {"tag": "c:logs"})) == []


def test_a_fluid_tag_is_accepted_in_mixing_ingredients_only() -> None:
    recipe = {
        "type": "create:mixing",
        "ingredients": [{"fluidTag": "c:chocolate", "amount": 81000}, {"item": "a:cocoa"}],
        "results": [{"fluid": "a:hot_chocolate", "amount": 81000}],
    }
    assert _problems(recipe) == []

    recipe["results"] = [{"fluidTag": "c:chocolate", "amount": 1}]
    assert any(path == "results.0" and "not accepted" in msg for _, path, msg in _problems(recipe))


def test_nbt_is_a_known_field_of_a_stack() -> None:
    ok = _deploying({"item": "a:b", "nbt": {"Potion": "minecraft:water"}}, {"item": "a:c"})
    bad = _deploying({"item": "a:b", "nbt": 5}, {"item": "a:c"})

    assert _problems(ok) == []
    assert ("invalid", "ingredients.0.nbt", "must be an object or a string") in _problems(bad)


def test_custom_ingredients_are_kept_as_they_are() -> None:
    custom = {
        "fabric:type": "fabric:difference",
        "base": {"tag": "c:ores"},
        "subtracted": {"item": "a:ore"},
    }
    assert _problems(_deploying(custom, {"item": "a:b"})) == []

    recipe = _deploying({"item": "a:b"}, {"item": "a:c"})
    recipe["results"] = [custom]
    assert ("invalid", "results.0", "a custom ingredient is only valid as an input") in _problems(
        recipe
    )


def test_a_step_type_that_is_allowed_but_not_described_is_reported() -> None:
    integration = parse_integration(
        {
            "format": 1,
            "id": "demo",
            "name": "Demo",
            "recipe_types": {
                "demo:main": {
                    "label": "Main",
                    "fields": [
                        {
                            "path": "steps",
                            "kind": "steps",
                            "step_types": ["demo:main", "demo:ghost"],
                        }
                    ],
                }
            },
        }
    )
    registry = IntegrationRegistry([integration])
    spec = registry.spec_for("demo:main")
    assert spec is not None

    issues = check_recipe(spec, {"type": "demo:main", "steps": [{"type": "demo:ghost"}]}, registry)

    assert [(i.kind, i.path, i.message) for i in issues] == [
        ("undeclared", "steps.0", "step type has no description")
    ]


# --- disabled recipes ------------------------------------------------------------------------


def test_disabled_recipes_are_counted_apart_from_unknown_types() -> None:
    fabric_false = {"fabric:load_conditions": [{"condition": "fabric:false"}]}
    items = [
        ("a:one", "pack x", {}),
        ("a:two", "pack x", fabric_false),
        ("a:three", "x.jar", {"type": "demo:unknown"}),
    ]

    report = check_recipes(items, REGISTRY)

    assert report.disabled == 2
    assert dict(report.undescribed) == {"demo:unknown": 1}
    assert check_recipes(items, REGISTRY, only_type="demo:unknown").disabled == 0


# --- the vanilla description ---------------------------------------------------------------------


def test_vanilla_recipes_follow_the_description() -> None:
    shaped = {
        "type": "minecraft:crafting_shaped",
        "category": "misc",
        "pattern": ["##", "# "],
        "key": {"#": [{"item": "minecraft:stick"}, {"tag": "minecraft:planks"}]},
        "result": {"item": "minecraft:chest", "count": 2},
    }
    shapeless = {
        "type": "minecraft:crafting_shapeless",
        "ingredients": [{"item": "minecraft:stick"}, {"item": "minecraft:coal"}],
        "result": {"item": "minecraft:torch", "count": 4},
    }
    stonecutting = {
        "type": "minecraft:stonecutting",
        "count": 4,
        "ingredient": {"tag": "c:zinc_ingots"},
        "result": "copycats:copycat_beam",
    }
    smelting = {
        "type": "minecraft:smelting",
        "category": "blocks",
        "ingredient": {"item": "minecraft:cobblestone"},
        "result": "minecraft:stone",
        "experience": 0.1,
        "cookingtime": 200,
    }

    for recipe in (shaped, shapeless, stonecutting, smelting):
        assert _problems(recipe) == [], recipe["type"]


def test_a_plain_item_id_result_is_checked() -> None:
    recipe = {
        "type": "minecraft:stonecutting",
        "ingredient": {"item": "a:b"},
        "result": {"item": "a:c"},
    }

    assert ("invalid", "result", "is not a valid ID") in _problems(recipe)


def test_roles_of_vanilla_fields_come_from_the_description() -> None:
    recipe = {
        "type": "minecraft:stonecutting",
        "ingredient": {"item": "create:andesite_alloy"},
        "result": "create:andesite_bars",
        "count": 4,
    }

    as_output = search_recipe("x:y", "j", recipe, "andesite_bars", integrations=REGISTRY)
    as_input = search_recipe("x:y", "j", recipe, "andesite_alloy", integrations=REGISTRY)

    assert as_output is not None and [m.role for m in as_output.mentions] == ["output"]
    assert as_input is not None and [m.role for m in as_input.mentions] == ["input"]


# --- how recipes read ---


def test_alternatives_and_custom_ingredients_read_clearly() -> None:
    custom = {"fabric:type": "fabric:difference", "base": {"tag": "c:ores"}}
    recipe = _deploying([{"item": "iron_nugget"}, {"tag": "c:nuggets/zinc"}], custom)
    recipe["results"] = [{"item": "a:b"}]

    text = "\n".join(render_recipe(recipe, REGISTRY))

    assert "one of: item iron_nugget | tag c:nuggets/zinc" in text
    assert "custom ingredient fabric:difference (kept as is)" in text
    stonecutting = {
        "type": "minecraft:stonecutting",
        "ingredient": {"item": "a:b"},
        "result": "a:c",
    }
    assert "Result [output]: item a:c" in "\n".join(render_recipe(stonecutting, REGISTRY))


# --- the check command ---


def _check(monkeypatch, capsys, modpack, *extra: str) -> str:
    argv = ["server", "check", str(modpack.root), "--mc-version", "1.20.1", *extra]
    monkeypatch.setattr("sys.argv", argv)
    assert main() == 0
    return capsys.readouterr().out


def test_check_can_skip_a_namespace_whose_items_have_no_assets(
    modpack, monkeypatch, capsys
) -> None:
    recipe = {
        "type": "create:cutting",
        "ingredients": [{"item": "funnymod:known"}],
        "results": [{"item": "funnymod:missing"}],
    }
    lang = '{"item.funnymod.known": "Known"}'
    modpack.add_mod(
        "create", {"create:cutting/x": recipe}, files={"assets/funnymod/lang/en_us.json": lang}
    )

    assert "unknown_id" in _check(monkeypatch, capsys, modpack)
    skipped = _check(monkeypatch, capsys, modpack, "--skip-namespace", "funnymod")

    assert "unknown_id" not in skipped


def test_check_counts_disabled_recipes_instead_of_listing_them_as_untyped(
    modpack, monkeypatch, capsys
) -> None:
    recipe = {
        "type": "create:cutting",
        "ingredients": [{"item": "a:b"}],
        "results": [{"item": "a:c"}],
    }
    modpack.add_mod("create", {"create:cutting/x": recipe})
    modpack.add_datapack("removed", {"create:cutting/y": {}})

    out = _check(monkeypatch, capsys, modpack, "--no-assets")

    assert "Disabled recipes (empty or fabric:false), not checked: 1" in out
    assert "<no type>" not in out
