from typing import Any

from rserver.cli import main

AMETHYST: dict[str, Any] = {
    "type": "create:crushing",
    "ingredients": [{"item": "minecraft:amethyst_block"}],
    "results": [{"count": 3, "item": "minecraft:amethyst_shard"}],
}
MIXING: dict[str, Any] = {
    "type": "create:mixing",
    "ingredients": [{"item": "minecraft:amethyst_block"}],
    "results": [{"item": "create:foo"}],
}
RECIPES = {"create:crushing/amethyst_block": AMETHYST, "create:mixing/uses_block": MIXING}


def _find(monkeypatch, modpack, capsys, *argv: str) -> tuple[int, str]:
    monkeypatch.setattr("sys.argv", ["server", "find", str(modpack.root), *argv])
    code = main()
    return code, capsys.readouterr().out


def test_find_lists_recipes_that_mention_the_item(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", RECIPES)

    code, out = _find(monkeypatch, modpack, capsys, "amethyst_shard")

    assert code == 0
    assert "create:crushing/amethyst_block" in out
    assert "output  " in out and "results.0.item = minecraft:amethyst_shard" in out
    assert "create:mixing/uses_block" not in out
    assert "Recipes found: 1" in out


def test_role_filter(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", RECIPES)

    _, as_input = _find(monkeypatch, modpack, capsys, "amethyst_block", "--role", "input")
    _, as_output = _find(monkeypatch, modpack, capsys, "amethyst_block", "--role", "output")

    assert "Recipes found: 2" in as_input
    assert "Recipes found: 0" in as_output


def test_type_and_namespace_filters(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", RECIPES)
    modpack.add_mod("other", {"other:thing": AMETHYST})

    _, by_type = _find(monkeypatch, modpack, capsys, "amethyst", "--type", "create:mixing")
    _, by_namespace = _find(monkeypatch, modpack, capsys, "amethyst", "--namespace", "other")

    assert "create:mixing/uses_block" in by_type and "Recipes found: 1" in by_type
    assert "other:thing" in by_namespace and "Recipes found: 1" in by_namespace


def test_datapack_recipes_are_searched_and_labelled(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", RECIPES)
    changed = {**AMETHYST, "results": [{"count": 9, "item": "minecraft:amethyst_shard"}]}
    modpack.add_datapack("tweaks", {"create:crushing/amethyst_block": changed})

    _, out = _find(monkeypatch, modpack, capsys, "amethyst_shard")

    assert "pack tweaks" in out
    assert "Recipes found: 2" in out  # the mod's version and the pack's version


def test_limit_and_empty_result(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", RECIPES)

    _, limited = _find(monkeypatch, modpack, capsys, "amethyst", "--limit", "1")
    _, nothing = _find(monkeypatch, modpack, capsys, "no_such_item")

    assert "Recipes found: 2 (showing 1)" in limited
    assert "Recipes found: 0" in nothing
