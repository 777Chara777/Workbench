"""Machine templates: loading, the request and placing a recipe into the slots."""

import base64
import json
from pathlib import Path

from protocol.envelope import Request
from protocol.modpack import MODPACK_SCAN
from protocol.templates import TEMPLATES_GET, MachineTemplate
from rclient.history import Page
from rclient.inspector import sheets
from rclient.launch import in_process
from rclient.machine import cut, place, slot_at
from rclient.session import Session
from rserver.api.handler import ServerState, handle_request
from rserver.templates.loader import BUILTIN_DIR, load_templates


def _builtin(recipe_type: str) -> MachineTemplate:
    return load_templates([]).by_type[recipe_type]


def test_every_built_in_template_is_valid() -> None:
    found = load_templates([])

    assert found.problems == []
    assert len(list(BUILTIN_DIR.glob("*.json"))) == 5
    assert {"minecraft:crafting_shapeless", "minecraft:smoking"} <= set(found.by_type)


def test_a_later_folder_wins_and_a_broken_file_is_reported(tmp_path: Path) -> None:
    mine = json.loads((BUILTIN_DIR / "furnace.json").read_text(encoding="utf-8"))
    mine["name"] = "My furnace"
    (tmp_path / "furnace.json").write_text(json.dumps(mine), encoding="utf-8")
    (tmp_path / "broken.json").write_text('{"format": 1, "typo": true}', encoding="utf-8")

    found = load_templates([tmp_path])

    assert found.by_type["minecraft:smelting"].name == "My furnace"
    assert len(found.problems) == 1 and "broken.json" in found.problems[0]


def test_the_request_gives_the_template_and_its_texture(modpack) -> None:
    pot = json.loads((BUILTIN_DIR / "furnace.json").read_text(encoding="utf-8"))
    pot["recipe_types"] = ["create:pot"]
    pot["background"]["texture"] = "create:gui/pot"
    modpack.add_mod("create", {}, files={"assets/create/textures/gui/pot.png": b"picture"})
    folder = modpack.root / "workbench" / "templates"
    folder.mkdir(parents=True)
    (folder / "pot.json").write_text(json.dumps(pot), encoding="utf-8")
    state = ServerState()
    scan = Request(type=MODPACK_SCAN, payload={"modpack_path": str(modpack.root)})
    assert handle_request(scan, state).success

    def ask(recipe_type: str) -> dict:
        request = Request(type=TEMPLATES_GET, payload={"recipe_type": recipe_type})
        return handle_request(request, state).payload

    assert base64.b64decode(ask("create:pot")["texture"]) == b"picture"
    assert ask("minecraft:smelting")["texture"] is None  # no client JAR
    assert ask("other:thing")["template"] is None


def test_recipes_go_into_the_slots(modpack) -> None:
    shaped = {
        "type": "minecraft:crafting_shaped",
        "key": {"#": {"item": "a:b"}},
        "pattern": ["#", " #"],
        "result": {"item": "a:c", "count": 4},
    }
    smelting = {"type": "minecraft:smelting", "ingredient": {"tag": "c:ores"}, "result": "a:c"}
    modpack.add_mod("a", {"a:shaped": shaped, "a:smelting": smelting})
    session = Session(in_process())
    session.open(str(modpack.root))

    def part(recipe_id: str):
        return sheets(session.show(recipe_id).versions)[0].parts[0]

    crafted = place(_builtin("minecraft:crafting_shaped"), part("a:shaped"))
    smelted = place(_builtin("minecraft:smelting"), part("a:smelting"))

    assert crafted is not None and smelted is not None
    assert [(s.x, s.y, s.count) for s in crafted] == [(30, 17, None), (48, 35, None), (124, 35, 4)]
    assert smelted[0].link == Page("tag", "c:ores", "items")
    assert slot_at(crafted, 49, 36) == crafted[1] and slot_at(crafted, 0, 0) is None
    assert place(_builtin("minecraft:smelting"), part("a:shaped")) is not None


class _Buffer(list):
    """Like the picture buffer of dearpygui: one index at a time."""

    def __getitem__(self, index):
        if isinstance(index, slice):
            raise TypeError("sequence index must be integer, not 'slice'")
        return super().__getitem__(index)


def test_a_piece_is_cut_out_of_a_buffer_without_slices() -> None:
    assert cut(1, _Buffer([1.0] * 4), 0, 0, (1, 1), 1) == [1.0] * 4


def test_a_piece_is_cut_out_and_enlarged() -> None:
    a, b = [1.0] * 4, [0.0] * 4

    assert cut(2, a + b, 1, 0, (1, 1), 2) == b * 4
    assert cut(2, a + b, 1, 0, (2, 1), 1) is None


def test_the_bowl_of_a_cooking_pot_has_its_own_slot(modpack) -> None:
    stew = {
        "type": "farmersdelight:cooking",
        "ingredients": [{"item": f"a:i{n}"} for n in range(6)],
        "container": {"item": "a:bowl"},
        "result": {"item": "a:stew"},
    }
    modpack.add_mod("a", {"a:stew": stew})
    session = Session(in_process())
    session.open(str(modpack.root))
    part = sheets(session.show("a:stew").versions)[0].parts[0]

    slots = place(_builtin("farmersdelight:cooking"), part)

    assert slots is not None and len(slots) == 8
    assert [(s.x, s.y) for s in slots if s.link.target == "a:bowl"] == [(92, 55)]
