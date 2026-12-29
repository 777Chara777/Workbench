"""Icons: which texture an item has, the request and the scaling."""

import base64
import json
from collections.abc import Sequence
from typing import Any

from protocol.envelope import Request
from protocol.icons import ICONS_GET
from protocol.modpack import MODPACK_SCAN
from rclient.icons import ICON_SIZE, scale
from rclient.inspector import item_ids, sheets
from rclient.launch import in_process
from rclient.session import Session
from rserver.api.handler import ServerState, handle_request


def _model(parent: str | None = None, **textures: str) -> str:
    model: dict[str, Any] = {"textures": textures}
    if parent:
        model["parent"] = parent
    return json.dumps(model)


def _state(modpack) -> ServerState:
    files: dict[str, str | bytes] = {
        "assets/create/models/item/ingot.json": _model(
            "item/generated", layer0="create:item/ingot"
        ),
        "assets/create/textures/item/ingot.png": b"ingot",
        "assets/create/models/item/casing.json": _model("create:block/casing"),
        "assets/create/models/block/casing.json": _model(side="#all", all="create:block/steel"),
        "assets/create/textures/block/steel.png": b"steel",
        "assets/create/textures/item/plain.png": b"plain",
    }
    modpack.add_mod("create", {}, files=files)
    state = ServerState()
    scan = Request(type=MODPACK_SCAN, payload={"modpack_path": str(modpack.root)})
    assert handle_request(scan, state).success
    return state


def test_models_lead_to_the_texture_of_items_and_blocks(modpack) -> None:
    wanted = ["create:ingot", "create:casing", "create:plain", "create:nothing", "minecraft:stick"]

    response = handle_request(
        Request(type=ICONS_GET, payload={"item_ids": wanted}), _state(modpack)
    )

    icons = {k: base64.b64decode(v) for k, v in response.payload["icons"].items()}
    assert icons == {"create:ingot": b"ingot", "create:casing": b"steel", "create:plain": b"plain"}
    assert response.payload["missing"] == ["create:nothing", "minecraft:stick"]


def test_scaling_repeats_pixels_and_takes_the_first_frame() -> None:
    red, blue = [1.0, 0.0, 0.0, 1.0], [0.0, 0.0, 1.0, 1.0]
    # A 1x1 texture with two frames.

    class NoSlices(Sequence[float]):
        def __init__(self, values: list[float]) -> None:
            self.values = values

        def __len__(self) -> int:
            return len(self.values)

        def __getitem__(self, index):  # pyright: ignore[reportIncompatibleMethodOverride]
            assert isinstance(index, int)
            return self.values[index]

    pixels = scale(1, 2, NoSlices(red + blue))

    assert pixels == red * ICON_SIZE * ICON_SIZE
    assert scale(0, 0, []) is None and scale(16, 16, red) is None


def test_a_recipe_page_asks_for_all_its_items(modpack) -> None:
    recipe = {
        "type": "create:pressing",
        "ingredients": [{"item": "create:ingot"}],
        "results": [{"item": "create:casing"}, {"item": "create:ingot"}],
    }
    modpack.add_mod("create", {"create:r": recipe})
    session = Session(in_process())
    session.open(str(modpack.root))

    assert item_ids(sheets(session.show("create:r").versions)) == ["create:ingot", "create:casing"]


def test_lists_know_what_each_recipe_makes(modpack) -> None:
    pressing = {"type": "create:pressing", "results": [{"item": "create:casing"}]}
    other = {"type": "other:machine", "output": "create:ingot"}
    modpack.add_mod("create", {"create:a": pressing, "create:b": other, "create:c": pressing})
    modpack.add_datapack("off", {"create:c": {}})
    session = Session(in_process())
    session.open(str(modpack.root))

    listed = session.recipes({}).recipes

    assert [r.result for r in listed] == ["create:casing", "create:ingot", "create:casing"]
    assert [r.result for r in session.find("create:ingot", "output").recipes] == ["create:ingot"]
