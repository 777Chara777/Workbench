"""Pieces shared by the pages that change files."""

# dearpygui types its "with" blocks as returning an ID, which pyright rejects.
# pyright: reportGeneralTypeIssues=false

from __future__ import annotations

from collections.abc import Callable

import dearpygui.dearpygui as dpg

from protocol.changes import ChangeData

_MUTED = (150, 150, 160)
_ERROR = (235, 110, 100)
_ADDED = (130, 210, 130)


def outcome(done: str, data: ChangeData) -> str:
    lines = [done, *data.warnings]
    if data.reload is not None:
        reload = data.reload
        lines.append("Game reloaded." if reload.sent else f"Reload failed: {reload.error}")
    return "\n".join(lines)


def draw_diff(parent: int | str, diff: list[str]) -> None:
    for line in diff:
        color = _ADDED if line.startswith("+") else _ERROR if line.startswith("-") else _MUTED
        dpg.add_text(line, parent=parent, color=color)


def confirm(
    lines: list[str], action: Callable[[], None] | None, diff: list[str] | None = None
) -> None:
    """A modal question. Without an action there is nothing to confirm, only to read."""
    if dpg.does_item_exist("confirm"):
        dpg.delete_item("confirm")
    with dpg.window(tag="confirm", modal=True, label="Confirm", width=560, pos=(300, 160)):
        for line in lines:
            dpg.add_text(line, wrap=540)
        if diff:
            with dpg.child_window(tag="confirm-diff", height=260, horizontal_scrollbar=True):
                pass
            draw_diff("confirm-diff", diff)

        def accept() -> None:
            dpg.delete_item("confirm")
            if action:
                action()

        with dpg.group(horizontal=True):
            if action:
                dpg.add_button(label="Confirm", callback=lambda: accept())
            dpg.add_button(
                label="Cancel" if action else "Close",
                callback=lambda: dpg.delete_item("confirm"),
            )
