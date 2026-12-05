"""'Did you mean ...?' for item IDs that no mod assets define."""

import json

import pytest

from rserver.cli import main
from rserver.sources.assets import ItemCatalog, ItemEntry
from rserver.sources.suggest import _distance, suggest_items


def _catalog(*item_ids: str) -> ItemCatalog:
    entries = {i: ItemEntry(i, None, "x.jar", ("lang_item",), None) for i in item_ids}
    namespaces = frozenset(i.partition(":")[0] for i in item_ids)
    return ItemCatalog(entries, namespaces, ())


@pytest.mark.parametrize(
    ("typo", "meant"),
    [
        ("create:display_beard", "create:display_board"),
        ("createaddition:dismond_grit", "createaddition:diamond_grit"),
        ("create:unknwon", "create:unknown"),
        ("create:andesite_alloyy", "create:andesite_alloy"),
    ],
)
def test_a_single_slip_is_suggested(typo: str, meant: str) -> None:
    catalog = _catalog(meant, typo.split(":")[0] + ":other_thing")

    (best, *_) = suggest_items(catalog, typo)

    assert (best.item_id, best.kind, best.distance) == (meant, "typo", 1)


def test_something_far_away_is_not_a_typo() -> None:
    catalog = _catalog("create:iron_sheet", "create:golden_sheet")

    assert suggest_items(catalog, "create:iron_plate") == []


def test_the_same_name_in_another_mod_is_suggested() -> None:
    catalog = _catalog("create:iron_sheet", "ad_astra:iron_plate", "other:iron_plate")

    hints = suggest_items(catalog, "create:iron_plate")

    assert [(h.item_id, h.kind) for h in hints] == [
        ("ad_astra:iron_plate", "other_mod"),
        ("other:iron_plate", "other_mod"),
    ]


def test_typos_come_before_other_mods_and_closer_before_farther() -> None:
    catalog = _catalog(
        "create:brass_ingot",  # one letter off
        "create:brass_ingots_x",  # farther
        "other:brass_ingat",
    )

    hints = suggest_items(catalog, "create:brass_ingat")

    assert [(h.item_id, h.distance) for h in hints] == [
        ("create:brass_ingot", 1),
        ("other:brass_ingat", 0),
    ]


def test_short_names_and_ids_without_a_namespace_are_left_alone() -> None:
    catalog = _catalog("create:ore", "create:orb", "minecraft:stick")

    assert suggest_items(catalog, "create:orc") == []
    assert suggest_items(catalog, "stick") == []


def test_the_limit_is_respected_and_ties_are_alphabetical() -> None:
    catalog = _catalog("a:cobbleA", "a:cobbleB", "a:cobbleC", "a:cobbleD")

    hints = suggest_items(catalog, "a:cobbleZ", limit=2)

    assert [h.item_id for h in hints] == ["a:cobbleA", "a:cobbleB"]


def test_the_distance_counts_whole_slips() -> None:
    assert _distance("abcdef", "abcdef", 2) == 0
    assert _distance("abcdef", "abdcef", 2) == 1
    assert _distance("abcdef", "abxxef", 2) == 2
    assert _distance("abcdef", "abxxxx", 2) is None


def test_descriptions_read_naturally() -> None:
    hints = suggest_items(
        _catalog("create:display_board", "ad_astra:display_beard"), "create:display_beard"
    )

    assert [h.describe() for h in hints] == [
        "create:display_board (1 letter off)",
        "ad_astra:display_beard (same name in another mod)",
    ]


# --- in the commands ---

LANG = json.dumps({"item.create.diamond_grit": "Diamond Grit", "item.create.other": "Other"})
MIXING = {
    "type": "create:mixing",
    "ingredients": [{"item": "create:dismond_grit"}],
    "results": [{"item": "create:other"}],
}


def test_check_lists_unknown_ids_with_suggestions(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod(
        "create",
        {"create:mixing/a": MIXING, "create:mixing/b": MIXING},
        files={"assets/create/lang/en_us.json": LANG},
    )
    argv = ["server", "check", str(modpack.root), "--mc-version", "1.20.1"]
    monkeypatch.setattr("sys.argv", argv)

    assert main() == 0

    out = capsys.readouterr().out
    assert "Item IDs that no mod assets define (typos?):" in out
    assert "create:dismond_grit  (2 recipes: create:mixing/a, create:mixing/b)" in out
    assert "did you mean create:diamond_grit (1 letter off)?" in out


def test_check_says_so_when_nothing_is_similar(modpack, monkeypatch, capsys) -> None:
    recipe = {**MIXING, "ingredients": [{"item": "create:completely_different"}]}
    modpack.add_mod(
        "create", {"create:mixing/a": recipe}, files={"assets/create/lang/en_us.json": LANG}
    )
    monkeypatch.setattr(
        "sys.argv", ["server", "check", str(modpack.root), "--mc-version", "1.20.1"]
    )

    assert main() == 0
    assert "no similar item found" in capsys.readouterr().out


def test_edit_suggests_a_fix_for_an_unknown_item(modpack, monkeypatch, capsys) -> None:
    recipe = {**MIXING, "ingredients": [{"item": "create:diamond_grit"}]}
    modpack.add_mod(
        "create", {"create:mixing/a": recipe}, files={"assets/create/lang/en_us.json": LANG}
    )
    argv = [
        "server",
        "edit",
        str(modpack.root),
        "create:mixing/a",
        "--mc-version",
        modpack.profile.name,
        "--set",
        "ingredients.0.item=create:dimaond_grit",
    ]
    monkeypatch.setattr("sys.argv", argv)

    assert main() == 0

    err = capsys.readouterr().err
    assert "no mod assets define this item" in err
    assert "Did you mean create:diamond_grit (1 letter off)?" in err
