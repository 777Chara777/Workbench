import json
from typing import Any

from rserver.cli import main
from rserver.integrations.check import check_recipe, check_recipes
from rserver.integrations.loader import load_builtins
from rserver.sources.assets import scan_assets
from rserver.sources.modpack import scan_modpack


def _lang(**keys: str) -> str:
    return json.dumps({key.replace("__", "."): value for key, value in keys.items()})


def _catalog(modpack, files: dict[str, str], lang: str = "en_us", mod: str = "create"):
    modpack.add_mod(mod, {}, files)
    return scan_assets(scan_modpack(modpack.root), lang)


CREATE_FILES = {
    "assets/create/lang/en_us.json": _lang(
        item__create__andesite_alloy="Andesite Alloy",
        block__create__cogwheel="Cogwheel",
        item__create__cogwheel__tooltip="Spins things",
        item__create__cogwheel__tooltip__summary="More tooltip",
        item__minecraft__stick="Stick",
        entity__create__seat="Seat",
    ),
    "assets/create/models/item/andesite_alloy.json": "{}",
    "assets/create/models/item/shaft.json": "{}",
    "assets/create/models/item/mechanical_arm/item.json": "{}",
    "assets/create/textures/item/andesite_alloy.png": "png",
    "assets/create/textures/item/only_a_texture.png": "png",
}


def test_ids_come_from_lang_files_and_item_models(modpack) -> None:
    catalog = _catalog(modpack, CREATE_FILES)

    assert sorted(catalog.items) == ["create:andesite_alloy", "create:cogwheel", "create:shaft"]
    assert catalog.items["create:andesite_alloy"].name == "Andesite Alloy"
    assert catalog.items["create:cogwheel"].name == "Cogwheel"
    assert catalog.items["create:shaft"].name is None
    assert catalog.namespaces == {"create"}


def test_tooltips_nested_models_and_foreign_keys_are_not_items(modpack) -> None:
    catalog = _catalog(modpack, CREATE_FILES)

    assert "create:cogwheel.tooltip" not in catalog.items
    assert not any("mechanical_arm" in item_id for item_id in catalog.items)
    assert "minecraft:stick" not in catalog.items
    assert "minecraft" not in catalog.namespaces


def test_a_texture_is_the_icon_but_not_evidence(modpack) -> None:
    catalog = _catalog(modpack, CREATE_FILES)

    expected = "assets/create/textures/item/andesite_alloy.png"
    assert catalog.items["create:andesite_alloy"].texture == expected
    assert catalog.items["create:shaft"].texture is None
    assert "create:only_a_texture" not in catalog.items


def test_the_requested_language_wins_and_english_fills_the_gaps(modpack) -> None:
    files = {
        "assets/m/lang/en_us.json": _lang(item__m__a="Alpha", item__m__b="Beta"),
        "assets/m/lang/ru_ru.json": _lang(item__m__a="Альфа"),
    }

    catalog = _catalog(modpack, files, lang="ru_ru", mod="m")

    assert catalog.items["m:a"].name == "Альфа"
    assert catalog.items["m:b"].name == "Beta"


def test_a_broken_language_file_is_a_warning_not_a_failure(modpack) -> None:
    files = {
        "assets/m/lang/en_us.json": "{broken",
        "assets/m/models/item/a.json": "{}",
    }

    catalog = _catalog(modpack, files, mod="m")

    assert "m:a" in catalog.items
    assert len(catalog.warnings) == 1
    assert "language file" in catalog.warnings[0].message


def test_the_first_jar_wins_for_a_duplicate_id(modpack) -> None:
    modpack.add_mod("aaa", {}, {"assets/x/lang/en_us.json": _lang(item__x__thing="First")})
    modpack.add_mod("bbb", {}, {"assets/x/lang/en_us.json": _lang(item__x__thing="Second")})

    catalog = scan_assets(scan_modpack(modpack.root))

    assert catalog.items["x:thing"].name == "First"
    assert catalog.items["x:thing"].jar_path.endswith("aaa.jar")


def test_unknown_is_only_claimed_for_covered_namespaces(modpack) -> None:
    catalog = _catalog(modpack, CREATE_FILES)

    assert catalog.is_unknown("create:andesite_allloy")
    assert not catalog.is_unknown("create:andesite_alloy")
    assert not catalog.is_unknown("someothermod:anything")
    assert not catalog.is_unknown("stick")


def test_search_ranks_exact_then_prefix_then_contains(modpack) -> None:
    files = {
        "assets/m/lang/en_us.json": _lang(
            item__m__steel="Steel",
            item__m__steel_ingot="Steel Ingot",
            item__m__rusty_steel_plate="Rusty Steel Plate",
        )
    }
    catalog = _catalog(modpack, files, mod="m")

    assert [e.item_id for e in catalog.search("steel")] == [
        "m:steel",
        "m:steel_ingot",
        "m:rusty_steel_plate",
    ]
    assert [e.item_id for e in catalog.search("rusty steel")] == ["m:rusty_steel_plate"]
    assert len(catalog.search("steel", limit=2)) == 2
    assert catalog.search("steel", namespace="other") == []


# --- using the catalog in the recipe check -------------------------------------------

REGISTRY = load_builtins()
PRESSING: dict[str, Any] = {
    "type": "create:pressing",
    "ingredients": [{"item": "create:andesite_allloy"}],
    "results": [{"item": "create:andesite_alloy"}],
}


def test_an_unknown_item_id_is_reported_only_with_a_catalog(modpack) -> None:
    catalog = _catalog(modpack, CREATE_FILES)
    spec = REGISTRY.spec_for("create:pressing")
    assert spec is not None

    without = check_recipe(spec, PRESSING, REGISTRY)
    with_catalog = check_recipe(spec, PRESSING, REGISTRY, catalog)

    assert without == []
    assert [(i.kind, i.path, i.detail) for i in with_catalog] == [
        ("unknown_id", "ingredients.0.item", "create:andesite_allloy")
    ]


def test_tags_and_uncovered_namespaces_are_not_checked(modpack) -> None:
    catalog = _catalog(modpack, CREATE_FILES)
    recipe = {
        "type": "create:pressing",
        "ingredients": [{"tag": "c:no_such_tag"}],
        "results": [{"item": "othermod:whatever"}],
    }

    report = check_recipes([("a:b", "x.jar", recipe)], REGISTRY, catalog=catalog)

    assert report.described["create:pressing"].clean == 1


# --- the commands --------------------------------------------------------------------


def _run(monkeypatch, capsys, *argv: str) -> tuple[int, str]:
    monkeypatch.setattr("sys.argv", ["server", *argv])
    code = main()
    return code, capsys.readouterr().out


def test_items_finds_ids_by_name(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {}, CREATE_FILES)

    code, out = _run(monkeypatch, capsys, "items", str(modpack.root), "andesite alloy")

    assert code == 0
    assert "create:andesite_alloy  Andesite Alloy  [item+model]" in out
    assert "Items found: 1" in out


def test_items_without_a_query_lists_namespaces(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {}, CREATE_FILES)

    _, out = _run(monkeypatch, capsys, "items", str(modpack.root))

    assert "Items: 3 in 1 namespaces" in out
    assert "create" in out


def test_items_respects_language_and_namespace(modpack, monkeypatch, capsys) -> None:
    files = {
        "assets/m/lang/en_us.json": _lang(item__m__a="Alpha"),
        "assets/m/lang/ru_ru.json": _lang(item__m__a="Альфа"),
    }
    modpack.add_mod("m", {}, files)

    _, russian = _run(monkeypatch, capsys, "items", str(modpack.root), "альфа", "--lang", "ru_ru")
    _, other = _run(monkeypatch, capsys, "items", str(modpack.root), "a", "--namespace", "zzz")

    assert "m:a  Альфа" in russian
    assert "Items found: 0" in other


def test_check_reports_typos_in_item_ids_and_can_skip_them(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {"create:pressing/typo": PRESSING}, CREATE_FILES)

    _, checked = _run(monkeypatch, capsys, "check", str(modpack.root), "--mc-version", "1.20.1")
    _, skipped = _run(
        monkeypatch, capsys, "check", str(modpack.root), "--mc-version", "1.20.1", "--no-assets"
    )

    assert "unknown_id" in checked and "create:andesite_allloy" in checked
    assert "unknown_id" not in skipped
