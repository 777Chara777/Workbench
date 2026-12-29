"""Icons as textures of the window. Each one is asked for once."""

# dearpygui types its "with" blocks as returning an ID, which pyright rejects.
# pyright: reportGeneralTypeIssues=false

from __future__ import annotations

import base64
import tempfile
from collections.abc import Iterable, Sequence
from pathlib import Path

import dearpygui.dearpygui as dpg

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
    def __init__(self, session: Session) -> None:
        self.session = session
        self._textures: dict[str, int | str | None] = {}
        self._registry: int | str | None = None

    def clear(self) -> None:
        """Another server folder: its items may look different."""
        if self._registry is not None and dpg.does_item_exist(self._registry):
            dpg.delete_item(self._registry)
        self._registry = None
        self._textures.clear()

    def texture(self, item_id: str) -> int | str | None:
        return self._textures.get(item_id)

    def fetch(self, item_ids: Iterable[str]) -> None:
        wanted = [i for i in dict.fromkeys(item_ids) if i not in self._textures]
        for start in range(0, len(wanted), _BATCH):
            batch = wanted[start : start + _BATCH]
            try:
                data = self.session.icons(batch)
            except (SessionError, TransportError):
                return  # the page is still readable without pictures
            for item_id in batch:
                png = data.icons.get(item_id)
                self._textures[item_id] = self._load(base64.b64decode(png)) if png else None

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
        if self._registry is None:
            with dpg.texture_registry() as registry:
                pass
            self._registry = registry
        assert self._registry is not None
        return dpg.add_static_texture(ICON_SIZE, ICON_SIZE, pixels, parent=self._registry)
