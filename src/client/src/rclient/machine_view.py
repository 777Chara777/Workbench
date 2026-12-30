"""Draw a recipe on the screen of its machine. A click on a slot follows its link."""

# dearpygui types its "with" blocks as returning an ID, which pyright rejects.
# pyright: reportGeneralTypeIssues=false

from __future__ import annotations

import base64
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import dearpygui.dearpygui as dpg

from protocol.templates import MachineTemplate
from rclient import theme
from rclient.history import Page
from rclient.icons import IconStore
from rclient.inspector import PartSheet
from rclient.machine import SLOT, Placed, cut, place, slot_at
from rclient.session import Session, SessionError
from rclient.transport import TransportError

SCALE = 2
_MUTED = theme.MUTED
_WHITE = (255, 255, 255)


@dataclass
class _Machine:
    template: MachineTemplate
    background: int | str
    progress: int | str | None


class Machines:
    def __init__(
        self, session: Session, icons: IconStore, open_page: Callable[[Page], None]
    ) -> None:
        self.session = session
        self.icons = icons
        self.open_page = open_page
        self._loaded: dict[str, _Machine | str | None] = {}  # str: why there is no picture
        self._registry: int | str | None = None

    def clear(self) -> None:
        if self._registry is not None and dpg.does_item_exist(self._registry):
            dpg.delete_item(self._registry)
        self._registry = None
        self._loaded.clear()

    def draw(self, parent: int | str, part: PartSheet) -> bool:
        """False when the recipe is not shown on a machine."""
        machine = self._machine(part.recipe_type)
        if isinstance(machine, str):
            dpg.add_text(machine, parent=parent, wrap=0, color=_MUTED)
        if not isinstance(machine, _Machine):
            return False
        slots = place(machine.template, part)
        if slots is None:
            return False
        members = {s.link: self._member(s.link) for s in slots if s.link.kind == "tag"}
        shown = {s: members.get(s.link, s.link.target) for s in slots}
        self.icons.fetch([item for item in shown.values() if item])
        self._paint(parent, machine, shown)
        return True

    def _paint(self, parent: int | str, machine: _Machine, shown: dict[Placed, str | None]) -> None:
        back = machine.template.background
        drawing = dpg.add_drawlist(back.width * SCALE, back.height * SCALE, parent=parent)
        dpg.draw_image(
            machine.background, (0, 0), (back.width * SCALE, back.height * SCALE), parent=drawing
        )
        bar = machine.template.progress
        if machine.progress is not None and bar is not None:
            end = ((bar.x + bar.width) * SCALE, (bar.y + bar.height) * SCALE)
            dpg.draw_image(machine.progress, (bar.x * SCALE, bar.y * SCALE), end, parent=drawing)
        for slot, item in shown.items():
            x, y = slot.x * SCALE, slot.y * SCALE
            end = (x + SLOT * SCALE, y + SLOT * SCALE)
            texture = self.icons.texture(item) if item else None
            if texture is not None:
                dpg.draw_image(texture, (x, y), end, parent=drawing)
            else:
                dpg.draw_text((x + 8, y + 6), "?", size=20, color=_WHITE, parent=drawing)
            if slot.link.kind == "tag":
                dpg.draw_text((x + 1, y - 1), "#", size=16, color=_WHITE, parent=drawing)
            if slot.count and slot.count > 1:
                at = (end[0] - 9 * len(str(slot.count)), end[1] - 16)
                dpg.draw_text(at, str(slot.count), size=18, color=_WHITE, parent=drawing)
        slots = list(shown)

        def clicked() -> None:
            mouse_x, mouse_y = dpg.get_drawing_mouse_pos()
            if slot := slot_at(slots, mouse_x / SCALE, mouse_y / SCALE):
                self.open_page(slot.link)

        with dpg.item_handler_registry() as handlers:
            dpg.add_item_clicked_handler(callback=lambda: clicked())
        dpg.bind_item_handler_registry(drawing, handlers)

    def _member(self, tag: Page) -> str | None:
        """The item that stands for a tag in a slot."""
        if tag.folder != "items":
            return None
        try:
            values = self.session.tag(tag.target, tag.folder).values
        except (SessionError, TransportError):
            return None
        return values[0].value if values else None

    def _machine(self, recipe_type: str) -> _Machine | str | None:
        if recipe_type not in self._loaded:
            try:
                data = self.session.template(recipe_type)
            except (SessionError, TransportError):
                return None
            template = data.template
            if template is None:
                self._loaded[recipe_type] = "\n".join(data.problems) or None
            elif data.texture is None:
                self._loaded[recipe_type] = (
                    f"No picture of the {template.name.lower()}: {template.background.texture} "
                    "was not found. Vanilla screens need Game textures."
                )
            else:
                self._loaded[recipe_type] = self._textures(template, base64.b64decode(data.texture))
        return self._loaded[recipe_type]

    def _textures(self, template: MachineTemplate, png: bytes) -> _Machine | str:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "screen.png"
            path.write_bytes(png)
            loaded = dpg.load_image(str(path))
        if not loaded:
            return f"The texture of the {template.name.lower()} cannot be read"
        width, _, _, data = loaded

        def piece(u: int, v: int, size: tuple[int, int]) -> int | str | None:
            pixels = cut(width, data, u, v, size, SCALE)
            if pixels is None:
                return None
            if self._registry is None:
                with dpg.texture_registry() as registry:
                    pass
                self._registry = registry
            assert self._registry is not None
            return dpg.add_static_texture(
                size[0] * SCALE, size[1] * SCALE, pixels, parent=self._registry
            )

        back, bar = template.background, template.progress
        background = piece(back.u, back.v, (back.width, back.height))
        if background is None:
            return f"The template of the {template.name.lower()} does not fit its texture"
        progress = piece(bar.u, bar.v, (bar.width, bar.height)) if bar else None
        return _Machine(template, background, progress)
