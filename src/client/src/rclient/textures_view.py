"""The window that says where the game's textures come from."""

# dearpygui types its "with" blocks as returning an ID, which pyright rejects.
# pyright: reportGeneralTypeIssues=false

from __future__ import annotations

from collections.abc import Callable

import dearpygui.dearpygui as dpg

from protocol.assets import AssetsData
from rclient import theme
from rclient.session import Session, SessionError
from rclient.transport import OnProgress, TransportError

_MUTED = theme.MUTED
_PROBLEM = theme.WARNING
_ERROR = theme.ERROR


def describe(data: AssetsData) -> str:
    if data.path is None:
        return f"No game client of Minecraft {data.version} was found: no vanilla icons."
    origins = {"chosen": "chosen by you", "downloaded": "downloaded", "launcher": "your launcher"}
    return f"{data.path}\n({origins.get(data.origin or '', data.origin)})"


class Textures:
    def __init__(
        self,
        session: Session,
        remote: bool,
        changed: Callable[[], None],
        progress: OnProgress,
        done: Callable[[], None],
    ) -> None:
        self.session = session
        self.remote = remote
        self.changed = changed
        self.progress = progress
        self.done = done

    def open(self) -> None:
        if dpg.does_item_exist("textures"):
            dpg.delete_item("textures")
        with dpg.window(
            tag="textures", modal=True, label="Game textures", width=640, pos=(260, 160)
        ):
            dpg.add_text("", tag="textures-status", wrap=610)
            dpg.add_text("", tag="textures-note", wrap=610, color=_PROBLEM)
            if not self.remote:
                dpg.add_text("Path to 1.x.x.jar or to your .minecraft folder", color=_MUTED)
                with dpg.group(horizontal=True):
                    dpg.add_input_text(tag="textures-path", width=520)
                    dpg.add_button(label="Use", callback=lambda: self.use())
            dpg.add_button(
                label="Download from Mojang (about 25 MB)", callback=lambda: self.download()
            )
            dpg.add_text("Saved in the server's workbench/cache folder.", color=_MUTED)
            dpg.add_button(label="Close", callback=lambda: dpg.delete_item("textures"))
        try:
            self._show(self.session.assets())
        except (SessionError, TransportError) as exc:
            self._failed(exc)

    def _show(self, data: AssetsData) -> None:
        dpg.set_value("textures-status", describe(data))
        dpg.set_value("textures-note", data.warning or "")

    def _failed(self, exc: Exception) -> None:
        dpg.set_value("textures-note", str(exc))
        dpg.configure_item("textures-note", color=_ERROR)

    def _apply(self, request: Callable[[], AssetsData]) -> None:
        dpg.configure_item("textures-note", color=_PROBLEM)
        try:
            data = request()
        except (SessionError, TransportError) as exc:
            self._failed(exc)
            return
        finally:
            self.done()
        self._show(data)
        self.changed()

    def use(self) -> None:
        path = dpg.get_value("textures-path").strip()
        if path:
            self._apply(lambda: self.session.use_client_jar(path))

    def download(self) -> None:
        dpg.set_value("textures-note", "Downloading, see the progress bar...")
        self._apply(lambda: self.session.download_client(self.progress))
