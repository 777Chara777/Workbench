from typing import Any

from rserver.recipes.search import find_mentions, search_recipe

AMETHYST: dict[str, Any] = {
    "type": "create:crushing",
    "ingredients": [{"item": "minecraft:amethyst_block"}],
    "processingTime": 150,
    "results": [
        {"count": 3, "item": "minecraft:amethyst_shard"},
        {"chance": 0.5, "item": "minecraft:amethyst_shard"},
    ],
}
STONECUTTING: dict[str, Any] = {
    "type": "minecraft:stonecutting",
    "count": 4,
    "ingredient": {"tag": "c:zinc_ingots"},
    "result": "copycats:copycat_beam",
}


def _roles(data: dict[str, Any], query: str, *, exact: bool = False) -> list[tuple[str, str]]:
    return [(m.role, m.path) for m in find_mentions(data, query, exact=exact)]


def test_inputs_and_outputs_are_told_apart() -> None:
    assert _roles(AMETHYST, "amethyst") == [
        ("input", "ingredients.0.item"),
        ("output", "results.0.item"),
        ("output", "results.1.item"),
    ]


def test_a_string_result_is_an_output() -> None:
    assert _roles(STONECUTTING, "copycat_beam") == [("output", "result")]
    assert _roles(STONECUTTING, "zinc") == [("input", "ingredient.tag")]


def test_single_input_and_result_names_are_understood() -> None:
    rolling = {
        "type": "createaddition:rolling",
        "input": {"item": "ad_astra:ostrum_plate"},
        "result": {"item": "funnymod:aluminium_rod", "count": 2},
    }

    assert _roles(rolling, "ostrum") == [("input", "input.item")]
    assert _roles(rolling, "aluminium_rod") == [("output", "result.item")]


def test_fluids_are_found_too() -> None:
    distillation = {
        "type": "createdieselgenerators:distillation",
        "ingredients": [{"fluid": "createdieselgenerators:diesel", "amount": 100}],
        "results": [{"fluid": "ad_astra:fuel", "amount": 50}],
    }

    assert _roles(distillation, "diesel") == [("input", "ingredients.0.fluid")]


def test_type_pattern_and_conditions_are_not_searched() -> None:
    recipe = {
        "fabric:load_conditions": [{"condition": "fabric:tags_populated", "values": ["c:zinc"]}],
        "type": "create:crushing",
        "ingredients": [{"tag": "c:zinc"}],
    }

    assert _roles(recipe, "crushing") == []
    assert _roles(recipe, "c:zinc") == [("input", "ingredients.0.tag")]
    shaped = {"type": "minecraft:crafting_shaped", "pattern": ["##"], "key": {"#": {"item": "a:b"}}}
    assert _roles(shaped, "##") == []


def test_recipes_inside_a_conditional_wrapper_are_searched() -> None:
    wrapper = {
        "type": "porting_lib:conditional",
        "recipes": [
            {
                "fabric:load_conditions": [{"condition": "copycats:feature_enabled"}],
                "recipe": STONECUTTING,
            }
        ],
    }

    assert _roles(wrapper, "copycat_beam") == [("output", "result")]
    hit = search_recipe("copycats:crafting/copycat_beam", "x.jar", wrapper, "copycat_beam")
    assert hit is not None
    assert hit.recipe_type == "minecraft:stonecutting"


def test_exact_matching_needs_the_whole_id() -> None:
    recipe = {"results": [{"item": "minecraft:amethyst_shard"}, {"item": "mod:amethyst_shard_big"}]}

    assert len(find_mentions(recipe, "amethyst_shard")) == 2
    assert [m.value for m in find_mentions(recipe, "amethyst_shard", exact=True)] == [
        "minecraft:amethyst_shard"
    ]
    assert [m.value for m in find_mentions(recipe, "mod:amethyst_shard_big", exact=True)] == [
        "mod:amethyst_shard_big"
    ]


def test_role_filter_keeps_only_that_role() -> None:
    both = search_recipe("a:b", "x.jar", AMETHYST, "amethyst")
    outputs = search_recipe("a:b", "x.jar", AMETHYST, "amethyst", role="output")

    assert both is not None and len(both.mentions) == 3
    assert outputs is not None and {m.role for m in outputs.mentions} == {"output"}
    assert search_recipe("a:b", "x.jar", AMETHYST, "amethyst_block", role="output") is None


def test_non_object_json_is_ignored() -> None:
    assert search_recipe("a:b", "x.jar", ["amethyst"], "amethyst") is None
