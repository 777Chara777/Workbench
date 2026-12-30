"""The list under an input field."""

# dearpygui types its "with" blocks as returning an ID, which pyright rejects.
# pyright: reportGeneralTypeIssues=false

from __future__ import annotations

from collections.abc import Callable

import dearpygui.dearpygui as dpg

from rclient import theme
from rclient.session import Session, SessionError
from rclient.suggest import advise
from rclient.transport import TransportError

_MUTED = theme.MUTED
_COLORS = {True: theme.CLEAN, False: theme.WARNING, None: _MUTED}


def show(
    session: Session,
    holder: int | str,
    key: str,
    typed: str,
    chosen: Callable[[str], None],
) -> None:
    """Refill ``holder`` with what fits ``typed``."""
    dpg.delete_item(holder, children_only=True)
    try:
        advice = advise(session, key, typed)
    except (SessionError, TransportError) as exc:
        dpg.add_text(str(exc), parent=holder, color=_MUTED, wrap=0)
        return
    if advice.note:
        dpg.add_text(advice.note, parent=holder, color=_COLORS[advice.found])
    for match in advice.matches:

        def pick(_sender: object, _value: object, value: str) -> None:
            chosen(value)
            show(session, holder, key, value, chosen)

        dpg.add_selectable(
            label=match.label, parent=holder, width=400, user_data=match.value, callback=pick
        )
