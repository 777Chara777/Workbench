from rserver.recipes.datapack_state import classify_pack_recipes, find_conflicts
from rserver.sources.datapack import scan_datapacks

DISABLED = {"fabric:load_conditions": [{"condition": "fabric:false"}]}


def _classify(modpack, base_ids):
    packs = scan_datapacks(modpack.root, "world")
    return classify_pack_recipes(modpack.root, packs, base_ids)


def test_each_kind_is_detected(modpack) -> None:
    modpack.add_datapack(
        "tweaks",
        {
            "create:a": {},
            "create:b": DISABLED,
            "create:c": {"type": "create:mixing"},
            "create:new": {"type": "create:mixing"},
            "create:gone": {},
        },
    )

    items = _classify(modpack, {"create:a", "create:b", "create:c"})

    assert {item.recipe_id: item.kind for item in items} == {
        "create:a": "disabled",
        "create:b": "disabled",
        "create:c": "override",
        "create:new": "added",
        "create:gone": "stale",
    }


def test_recipe_type_is_reported(modpack) -> None:
    modpack.add_datapack("tweaks", {"create:c": {"type": "create:mixing"}})
    (item,) = _classify(modpack, {"create:c"})
    assert item.recipe_type == "create:mixing"


def test_broken_json_is_invalid(modpack) -> None:
    pack = modpack.add_datapack("broken", {"create:a": {}})
    (pack / modpack.recipe_path("create:a")).write_text("{not json", encoding="utf-8")

    (item,) = _classify(modpack, {"create:a"})

    assert item.kind == "invalid"
    assert item.error


def test_vanilla_namespace_is_assumed_to_exist(modpack) -> None:
    modpack.add_datapack("tweaks", {"minecraft:stick": {}})
    (item,) = _classify(modpack, set())
    assert item.kind == "disabled"


def test_same_recipe_in_two_packs_is_a_conflict(modpack) -> None:
    modpack.add_datapack("one", {"create:a": {}})
    modpack.add_datapack("two", {"create:a": {"type": "create:mixing"}})

    items = _classify(modpack, {"create:a"})

    assert find_conflicts(items) == {"create:a": ["one", "two"]}


def test_namespace_without_a_scanned_mod_is_unknown(modpack) -> None:
    modpack.add_datapack(
        "tweaks",
        {
            "ad_astra:x": {},
            "ad_astra:y": {"type": "ad_astra:compressing"},
            "create:a": {},
        },
    )

    items = _classify(modpack, {"create:a"})

    assert {item.recipe_id: item.kind for item in items} == {
        "ad_astra:x": "unknown_mod",
        "ad_astra:y": "unknown_mod",
        "create:a": "disabled",
    }
