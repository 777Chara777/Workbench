"""Adding and removing members on the page of a tag."""

# dearpygui types its "with" blocks as returning an ID, which pyright rejects.
# pyright: reportGeneralTypeIssues=false

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import dearpygui.dearpygui as dpg

from rclient import suggest_view
from rclient.dialogs import confirm, outcome
from rclient.editor import DEFAULT_PACK, about_tag
from rclient.session import Session, SessionError
from rclient.transport import TransportError

_MUTED = (150, 150, 160)
_ERROR = (235, 110, 100)
_PAGE = "page-body"
_FAILURES = (SessionError, TransportError)


class TagEditor:
    def __init__(self, session: Session, written: Callable[[str], None]) -> None:
        self.session = session
        self.written = written
        self.pack = DEFAULT_PACK
        self.reload = False

    def controls(self, tag_id: str, folder: str) -> None:
        def add(*_: Any) -> None:
            member = dpg.get_value("tag-member").strip()
            if member:
                self.ask(tag_id, folder, member, adding=True)

        def chosen(value: str) -> None:
            dpg.set_value("tag-member", value)

        def typed(_sender: Any, value: str) -> None:
            # Blocks, entity types and other kinds have no list to suggest from.
            if folder in ("items", "fluids"):
                key = "fluid" if folder == "fluids" else "item"
                suggest_view.show(self.session, "tag-hints", key, value, chosen)

        with dpg.group(horizontal=True, parent=_PAGE):
            dpg.add_input_text(
                tag="tag-member", width=-70, hint="mod:item or #mod:tag", callback=typed
            )
            dpg.add_button(label="Add", callback=add)
        dpg.add_group(tag="tag-hints", parent=_PAGE)
        with dpg.group(horizontal=True, parent=_PAGE):
            dpg.add_text("Pack", color=_MUTED)
            dpg.add_input_text(
                width=200,
                default_value=self.pack,
                callback=lambda _s, value: setattr(self, "pack", value.strip()),
            )
            dpg.add_checkbox(
                label="Reload game",
                default_value=self.reload,
                callback=lambda _s, value: setattr(self, "reload", value),
            )
        dpg.add_text("", tag="tag-error", parent=_PAGE, wrap=0, color=_ERROR)

    def ask(self, tag_id: str, folder: str, member: str, *, adding: bool) -> None:
        pack, reload = self.pack, self.reload

        def change(dry_run: bool):
            return self.session.change_tag(
                tag_id,
                folder,
                member,
                pack,
                adding=adding,
                dry_run=dry_run,
                reload=reload and not dry_run,
            )

        def apply() -> None:
            try:
                done = change(False)
            except _FAILURES as exc:
                dpg.set_value("tag-error", str(exc))
                return
            self.written(outcome(f"Saved #{done.tag_id} to the pack {pack}.", done))

        try:
            preview = change(True)
        except _FAILURES as exc:
            dpg.set_value("tag-error", str(exc))
            return
        confirm(about_tag(preview, pack), None if preview.unchanged else apply, preview.diff)
