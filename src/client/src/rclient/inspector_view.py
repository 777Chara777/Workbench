"""Draw the sheets of the inspector."""

# dearpygui types its "with" blocks as returning an ID, which pyright rejects.
# pyright: reportGeneralTypeIssues=false

from __future__ import annotations

import dearpygui.dearpygui as dpg

from rclient.inspector import Cell, PartSheet, Slot, VersionSheet

_MUTED = (150, 150, 160)
_PROBLEM = (240, 170, 60)
_HEADING = (130, 180, 240)
_DEFAULT = (-255, 0, 0, 255)  # what dearpygui takes for "the theme's color"


def _text(parent: int | str, text: str, color: tuple[int, ...] = _DEFAULT) -> None:
    dpg.add_text(text, parent=parent, wrap=0, color=color)


def _rows(parent: int | str, title: str, slots: list[Slot]) -> None:
    if not slots:
        return
    _text(parent, title, _HEADING)
    with dpg.table(parent=parent, header_row=False, borders_innerH=True):
        dpg.add_table_column(width_fixed=True, init_width_or_weight=110)
        dpg.add_table_column()
        for slot in slots:
            with dpg.table_row():
                dpg.add_text(slot.label, color=_MUTED, wrap=105)
                dpg.add_text(slot.text, wrap=0)


def _grid(parent: int | str, grid: list[list[Cell]]) -> None:
    if not grid or not grid[0]:
        return
    _text(parent, "Layout", _HEADING)
    with dpg.table(
        parent=parent,
        header_row=False,
        borders_innerH=True,
        borders_innerV=True,
        borders_outerH=True,
        borders_outerV=True,
        policy=dpg.mvTable_SizingFixedFit,
    ):
        width = 130 if len(grid[0]) <= 3 else 30
        for _ in grid[0]:
            dpg.add_table_column(width_fixed=True, init_width_or_weight=width)
        for row in grid:
            with dpg.table_row():
                for cell in row:
                    item = dpg.add_text(cell.text or " ", wrap=width)
                    if cell.full:
                        with dpg.tooltip(item):
                            dpg.add_text(cell.full)


def _part(parent: int | str, part: PartSheet) -> None:
    _text(parent, part.title)
    _grid(parent, part.grid)
    _rows(parent, "Inputs", part.inputs)
    if part.steps:
        _text(parent, "Steps", _HEADING)
        for number, step in enumerate(part.steps, 1):
            _text(parent, f"{number}. {step}")
    _rows(parent, "Outputs", part.outputs)
    _rows(parent, "Parameters", part.parameters)
    if part.conditions:
        _text(parent, "Load conditions", _HEADING)
        for condition in part.conditions:
            _text(parent, condition)


def draw(parent: int | str, recipe_id: str, versions: list[VersionSheet]) -> None:
    dpg.delete_item(parent, children_only=True)
    _text(parent, recipe_id)
    for version in versions:
        dpg.add_separator(parent=parent)
        _text(parent, version.heading, _MUTED)
        # Overridden versions start closed, so the one in effect stays in view.
        holder = parent
        if not version.effective:
            holder = dpg.add_tree_node(label="Show", parent=parent)
        if version.note:
            _text(holder, version.note, _MUTED)
        if version.issues:
            _text(holder, "Check issues", _PROBLEM)
            for issue in version.issues:
                _text(holder, issue, _PROBLEM)
        for part in version.parts:
            _part(holder, part)
        source = dpg.add_tree_node(label="JSON", parent=holder)
        dpg.add_text(version.raw, parent=source)
