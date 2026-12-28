"""Draw the pages of the side panel. Blue text is a link."""

# dearpygui types its "with" blocks as returning an ID, which pyright rejects.
# pyright: reportGeneralTypeIssues=false

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import dearpygui.dearpygui as dpg

from protocol.recipes import FoundRecipe, RecipeFindData
from protocol.tags import TagShowData
from rclient.history import Page
from rclient.inspector import Cell, PartSheet, Slot, VersionSheet, stack_text

_MUTED = (150, 150, 160)
_PROBLEM = (240, 170, 60)
_HEADING = (130, 180, 240)
_LINK = (110, 185, 255)
_DEFAULT = (-255, 0, 0, 255)  # what dearpygui takes for "the theme's color"
_LIST_LIMIT = 100

Open = Callable[[Page], None]


class Panel:
    def __init__(self, parent: str, open_page: Open) -> None:
        self.parent = parent
        self.open_page = open_page
        self._link_theme: int | str | None = None

    def _text(self, parent: int | str, text: str, color: tuple[int, ...] = _DEFAULT) -> None:
        dpg.add_text(text, parent=parent, wrap=0, color=color)

    def _theme(self) -> int | str:
        if self._link_theme is None:
            with dpg.theme() as theme, dpg.theme_component(dpg.mvSelectable):
                dpg.add_theme_color(dpg.mvThemeCol_Text, _LINK)
            self._link_theme = theme
        assert self._link_theme is not None
        return self._link_theme

    def _link(self, parent: int | str, label: str, page: Page, width: int = 0) -> int | str:
        def clicked(sender: int | str, _value: Any, target: Page) -> None:
            dpg.set_value(sender, False)
            self.open_page(target)

        item = dpg.add_selectable(
            label=label, parent=parent, width=width, user_data=page, callback=clicked
        )
        dpg.bind_item_theme(item, self._theme())
        return item

    def _value(self, slot: Slot) -> None:
        """The text of a slot inside the current table cell, linked where it leads somewhere."""
        parent = dpg.top_container_stack()
        assert parent is not None
        if not slot.links:
            self._text(parent, slot.text)
        elif len(slot.links) == 1:
            self._link(parent, slot.text, slot.links[0])
        else:
            for page in slot.links:
                prefix = "#" if page.kind == "tag" else ""
                self._link(parent, f"{prefix}{page.target}", page)

    def _rows(self, parent: int | str, title: str, slots: list[Slot]) -> None:
        if not slots:
            return
        if title:
            self._text(parent, title, _HEADING)
        with dpg.table(parent=parent, header_row=False, borders_innerH=True):
            dpg.add_table_column(width_fixed=True, init_width_or_weight=110)
            dpg.add_table_column()
            for slot in slots:
                with dpg.table_row():
                    dpg.add_text(slot.label, color=_MUTED, wrap=105)
                    with dpg.table_cell():
                        self._value(slot)

    def _grid(self, parent: int | str, grid: list[list[Cell]]) -> None:
        if not grid or not grid[0]:
            return
        self._text(parent, "Layout", _HEADING)
        width = 130 if len(grid[0]) <= 3 else 30
        with dpg.table(
            parent=parent,
            header_row=False,
            borders_innerH=True,
            borders_innerV=True,
            borders_outerH=True,
            borders_outerV=True,
            policy=dpg.mvTable_SizingFixedFit,
        ):
            for _ in grid[0]:
                dpg.add_table_column(width_fixed=True, init_width_or_weight=width)
            for row in grid:
                with dpg.table_row():
                    for cell in row:
                        if len(cell.links) == 1:
                            holder = dpg.top_container_stack()
                            assert holder is not None
                            item = self._link(holder, cell.text, cell.links[0], width=width)
                        else:
                            item = dpg.add_text(cell.text or " ", wrap=width)
                        if cell.full:
                            with dpg.tooltip(item):
                                dpg.add_text(cell.full)

    def _part(self, parent: int | str, part: PartSheet) -> None:
        self._text(parent, part.title)
        self._grid(parent, part.grid)
        self._rows(parent, "Inputs", part.inputs)
        if part.steps:
            self._text(parent, "Steps", _HEADING)
            for step in part.steps:
                self._text(parent, step.title)
                self._rows(parent, "", list(step.slots))
        self._rows(parent, "Outputs", part.outputs)
        self._rows(parent, "Parameters", part.parameters)
        if part.conditions:
            self._text(parent, "Load conditions", _HEADING)
            for condition in part.conditions:
                self._text(parent, condition)

    def message(self, text: str, color: tuple[int, ...] = _MUTED) -> None:
        self._text(self.parent, text, color)

    def recipe(self, recipe_id: str, versions: list[VersionSheet]) -> None:
        self._text(self.parent, recipe_id)
        for version in versions:
            dpg.add_separator(parent=self.parent)
            self._text(self.parent, version.heading, _MUTED)
            # Overridden versions start closed, so the one in effect stays in view.
            holder: int | str = self.parent
            if not version.effective:
                holder = dpg.add_tree_node(label="Show", parent=self.parent)
            if version.note:
                self._text(holder, version.note, _MUTED)
            if version.issues:
                self._text(holder, "Check issues", _PROBLEM)
                for issue in version.issues:
                    self._text(holder, issue, _PROBLEM)
            for part in version.parts:
                self._part(holder, part)
            source = dpg.add_tree_node(label="JSON", parent=holder)
            dpg.add_text(version.raw, parent=source)

    def _found(self, title: str, found: RecipeFindData) -> None:
        self._text(self.parent, f"{title} ({found.total})", _HEADING)
        for recipe in found.recipes[:_LIST_LIMIT]:
            self._recipe_link(recipe)
        if found.total > _LIST_LIMIT:
            self.message(f"... and {found.total - _LIST_LIMIT} more")

    def _recipe_link(self, recipe: FoundRecipe) -> None:
        through = "  [through a tag]" if any(m.via_tag for m in recipe.mentions) else ""
        label = f"{recipe.recipe_id}{through}"
        self._link(self.parent, label, Page("recipe", recipe.recipe_id))

    def item(self, made: RecipeFindData, used: RecipeFindData) -> None:
        self._text(self.parent, made.item)
        dpg.add_separator(parent=self.parent)
        if made.tags:
            self._text(self.parent, "In tags", _HEADING)
            for tag in made.tags:
                self._link(self.parent, f"#{tag}", Page("tag", tag, "items"))
        self._found("Made by", made)
        self._found("Used in", used)

    def tag(self, data: TagShowData, remove: Callable[[str], None]) -> None:
        self._text(self.parent, f"#{data.tag_id}  ({data.kind} tag)")
        dpg.add_separator(parent=self.parent)
        if data.missing or data.cycles or data.broken:
            self._text(self.parent, "This tag cannot load", _PROBLEM)
            for label, tags in (
                ("Required but missing", data.missing),
                ("Includes itself through", data.cycles),
                ("Includes a broken tag", data.broken),
            ):
                for tag in tags:
                    self._link(self.parent, f"{label}: #{tag}", Page("tag", tag, data.kind))
        self._text(self.parent, f"Contains ({len(data.values)})", _HEADING)
        for value in data.values:
            row = dpg.add_group(horizontal=True, parent=self.parent)
            dpg.add_button(
                label="x",
                parent=row,
                user_data=value.value,
                callback=lambda _s, _a, member: remove(member),
            )
            # Only items and fluids have recipes to go to.
            if data.kind in ("items", "fluids"):
                self._link(row, value.value, Page("item", value.value), width=400)
            else:
                self._text(row, value.value)
        if data.references:
            self._text(self.parent, "Includes tags", _HEADING)
            for tag in data.references:
                self._link(self.parent, f"#{tag}", Page("tag", tag, data.kind))
        self._text(self.parent, f"Defined in ({len(data.files)}), in load order", _HEADING)
        for file in data.files:
            note = "  [replaces earlier]" if file.replace else ""
            node = dpg.add_tree_node(label=f"{file.source}{note}", parent=self.parent)
            for entry in file.entries:
                prefix = "#" if entry.is_tag else ""
                optional = "" if entry.required else "  (optional)"
                page = Page("tag", entry.value, data.kind) if entry.is_tag else None
                if page is None and data.kind in ("items", "fluids"):
                    page = Page("item", entry.value)
                text = f"{prefix}{stack_text(entry.value)}{optional}"
                if page is None:
                    self._text(node, text)
                else:
                    self._link(node, text, page)
