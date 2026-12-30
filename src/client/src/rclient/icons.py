"""Icons as textures of the window. Each one is asked for once."""

# dearpygui types its "with" blocks as returning an ID, which pyright rejects.
# pyright: reportGeneralTypeIssues=false

from __future__ import annotations

import base64
import tempfile
from collections.abc import Iterable, Sequence
from pathlib import Path

import dearpygui.dearpygui as dpg

from rclient.loader import LazyLoader
from rclient.session import Session, SessionError
from rclient.transport import TransportError

ICON_SIZE = 32
_BATCH = 200
_SOURCE_LIMIT = 256  # larger pictures are not item icons


def scale(width: int, height: int, data: Sequence[float]) -> list[float] | None:
    """An ICON_SIZE square of RGBA values from the first frame of a texture.

    An animated texture is a column of square frames. Pixels are repeated rather than blended,
    so pixel art stays sharp.
    """
    side = min(width, height)
    if side <= 0 or side > _SOURCE_LIMIT or len(data) < side * width * 4:
        return None
    result: list[float] = []
    for y in range(ICON_SIZE):
        row = y * side // ICON_SIZE * width
        for x in range(ICON_SIZE):
            start = (row + x * side // ICON_SIZE) * 4
            # One index at a time: the buffer of dearpygui does not take slices.
            result.extend(data[start + channel] for channel in range(4))
    return result


class IconStore:
    """Pictures for the pages. Lists get theirs later, so they appear at once."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.loader: LazyLoader[int | str] = LazyLoader(self._load_batch)
        self._registry: int | str | None = None
        self._blank: int | str | None = None

    def clear(self) -> None:
        """Another server folder or client JAR: items may look different."""
        self.loader.clear()
        if self._registry is not None and dpg.does_item_exist(self._registry):
            dpg.delete_item(self._registry)
        self._registry = self._blank = None

    def start(self) -> None:
        self.loader.start()

    def texture(self, item_id: str) -> int | str | None:
        return self.loader.ready.get(item_id)

    def image(self, item_id: str | None, parent: int | str, size: int = ICON_SIZE) -> None:
        """A picture in ``parent``; empty until it arrives, and for items without one."""
        if item_id is None:
            dpg.add_spacer(parent=parent, width=size)
            return
        widget = dpg.add_image(self._blank_texture(), parent=parent, width=size, height=size)

        def arrived(texture: int | str) -> None:
            with dpg.mutex():
                # The page may have been left in the meantime.
                if dpg.does_item_exist(widget):
                    dpg.configure_item(widget, texture_tag=texture)

        self.loader.want(item_id, arrived)

    def fetch(self, item_ids: Iterable[str]) -> None:
        """Load now: for the few items of one recipe, where the layout depends on them."""
        wanted = [i for i in dict.fromkeys(item_ids) if i not in self.loader.ready]
        for start in range(0, len(wanted), _BATCH):
            for item_id, texture in self._load_batch(wanted[start : start + _BATCH]).items():
                self.loader.put(item_id, texture)

    def _load_batch(self, item_ids: list[str]) -> dict[str, int | str | None]:
        try:
            data = self.session.icons(item_ids)
        except (SessionError, TransportError):
            return {}  # the page is still readable without pictures
        return {
            item_id: self._load(base64.b64decode(png)) if (png := data.icons.get(item_id)) else None
            for item_id in item_ids
        }

    def _textures(self) -> int | str:
        if self._registry is None or not dpg.does_item_exist(self._registry):
            with dpg.texture_registry() as registry:
                pass
            self._registry = registry
        assert self._registry is not None
        return self._registry

    def _blank_texture(self) -> int | str:
        if self._blank is None:
            pixels = [0.0] * ICON_SIZE * ICON_SIZE * 4
            self._blank = dpg.add_static_texture(
                ICON_SIZE, ICON_SIZE, pixels, parent=self._textures()
            )
        return self._blank

    def _load(self, png: bytes) -> int | str | None:
        # dearpygui reads pictures from files only.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "icon.png"
            path.write_bytes(png)
            loaded = dpg.load_image(str(path))
        if not loaded:
            return None
        width, height, _, data = loaded
        pixels = scale(width, height, data)
        if pixels is None:
            return None
        return dpg.add_static_texture(ICON_SIZE, ICON_SIZE, pixels, parent=self._textures())
