"""The inspector: how the fields of a recipe are sorted into sections."""

from typing import Any

from rclient.history import History, Page
from rclient.inspector import links_of, sheets, stack_text
from rclient.launch import in_process
from rclient.session import Session

SHAPED = {
    "type": "minecraft:crafting_shaped",
    "key": {"#": {"item": "create:iron_sheet"}, "I": {"tag": "c:gone"}},
    "pattern": ["#", "I "],
    "result": {"item": "create:chute", "count": 4},
}


def _shown(modpack, recipes: dict[str, Any]) -> Session:
    modpack.add_mod("create", recipes)
    session = Session(in_process())
    session.open(str(modpack.root))
    return session


def test_stacks_are_written_shortly() -> None:
    assert stack_text({"item": "a:b", "count": 2, "chance": 0.5}) == "a:b x2 (chance 0.5)"
    assert stack_text({"fluidTag": "c:water", "amount": 250}) == "fluid #c:water 250"
    assert stack_text([{"item": "a:b"}, {"tag": "c:d"}]) == "a:b | #c:d"


def test_a_shaped_recipe_has_a_grid_inputs_outputs_and_issues(modpack) -> None:
    session = _shown(modpack, {"create:chute": SHAPED})

    (sheet,) = sheets(session.show("create:chute").versions)
    part = sheet.parts[0]

    assert [[c.text for c in row] for row in part.grid] == [["iron_sheet", ""], ["#gone", ""]]
    assert [(s.label, s.text) for s in part.inputs] == [
        ("#", "create:iron_sheet"),
        ("I", "#c:gone"),
    ]
    assert [s.text for s in part.outputs] == ["create:chute x4"]
    assert any("c:gone" in line for line in sheet.issues)


def test_the_version_in_effect_comes_first(modpack) -> None:
    modpack.add_datapack("off", {"create:chute": {}})
    session = _shown(modpack, {"create:chute": SHAPED})

    first, second = sheets(session.show("create:chute").versions)

    assert first.effective and first.note and first.parts == []
    assert not second.effective and second.parts


def test_an_unknown_type_shows_its_fields_as_parameters(modpack) -> None:
    session = _shown(modpack, {"create:x": {"type": "other:machine", "speed": 2}})

    part = sheets(session.show("create:x").versions)[0].parts[0]

    assert "no integration" in part.title
    assert [(s.label, s.text) for s in part.parameters] == [("speed (not described)", "2")]


def test_stacks_link_to_items_and_tags() -> None:
    assert links_of([{"item": "a:b"}, {"fluidTag": "c:water", "amount": 1}]) == (
        Page("item", "a:b"),
        Page("tag", "c:water", "fluids"),
    )
    assert links_of({"nbt": {}}) == ()


def test_the_slots_of_a_recipe_carry_links(modpack) -> None:
    session = _shown(modpack, {"create:chute": SHAPED})

    part = sheets(session.show("create:chute").versions)[0].parts[0]

    assert [s.links for s in part.inputs] == [
        (Page("item", "create:iron_sheet"),),
        (Page("tag", "c:gone", "items"),),
    ]
    assert part.grid[0][0].links == (Page("item", "create:iron_sheet"),)


def test_history_goes_back_and_drops_the_forward_pages_on_a_new_visit() -> None:
    history = History()
    first, second, third = Page("item", "a:1"), Page("item", "a:2"), Page("item", "a:3")
    history.visit(first)
    history.visit(second)

    assert history.move(-1) and history.current == first and not history.move(-1)
    history.visit(third)

    assert history.pages == [first, third] and not history.move(1)
