"""The window: browse recipes, then follow links between recipes, items and tags."""

# dearpygui types its "with" blocks as returning an ID, which pyright rejects.
# pyright: reportGeneralTypeIssues=false

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import dearpygui.dearpygui as dpg

from protocol.recipes import RecipeShowData
from protocol.wire import Progress
from rclient.browser import ANY, CHANGES, STATUSES, Browser, options
from rclient.check_view import CheckPage
from rclient.editor import default_pack
from rclient.editor_view import Editor
from rclient.history import History, Page
from rclient.icons import IconStore
from rclient.inspector import sheets
from rclient.inspector_view import Panel
from rclient.machine_view import Machines
from rclient.session import Session, SessionError
from rclient.tag_view import TagEditor
from rclient.textures_view import Textures
from rclient.transport import TransportError

_MUTED = (150, 150, 160)
_ERROR = (235, 110, 100)
_DONE = (130, 210, 130)
_LIST_ICON = 24
_STATUS_COLORS = {"issues": (240, 170, 60), "undescribed": _MUTED, "disabled": _MUTED}
_FONTS = ("C:/Windows/Fonts/segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
_COLUMNS = ("Recipe", "Type", "Status", "Change", "Source")
_FILTERS = (
    ("status", "Status", [ANY, *STATUSES], 130),
    ("namespace", "Mod", [ANY], 180),
    ("recipe_type", "Type", [ANY], 260),
    ("change", "Change", [ANY, *CHANGES], 130),
)


class App:
    def __init__(self, session: Session, *, folder: str | None, remote: str | None) -> None:
        self.session = session
        self.folder = folder
        self.remote = remote  # the address of "server serve"; it has its own folder
        self.browser = Browser()
        self.opened = False
        self.history = History()
        self.rows: list[int | str] = []  # the clickable cells of the list
        self.icons = IconStore(session)
        machines = Machines(session, self.icons, self.visit)
        self.machines = machines
        self.panel = Panel("page-body", self.visit, self.icons, machines)
        self.editor = Editor(session, self.written)
        self.tags = TagEditor(session, self.written)
        self.textures = Textures(
            session, bool(remote), self.textures_changed, self.progressed, self.done
        )
        self.checks = CheckPage(session, self.panel.link, self.written, self.progressed, self.done)
        self.notice = ""  # what the last change did, shown once above the page
        self.pack_for = ""  # the recipe the pack field was filled in for

    def build(self) -> None:
        with dpg.theme() as theme, dpg.theme_component(dpg.mvButton, enabled_state=False):
            dpg.add_theme_color(dpg.mvThemeCol_Text, (110, 110, 118))
        dpg.bind_theme(theme)
        with dpg.window(tag="main"):
            with dpg.group(horizontal=True):
                if self.remote:
                    dpg.add_text(f"Connected to {self.remote}")
                    dpg.add_button(label="Reload from disk", callback=self.open)
                else:
                    dpg.add_input_text(
                        tag="folder",
                        width=560,
                        default_value=self.folder or "",
                        hint="Server folder (the one with mods/)",
                        on_enter=True,
                        callback=self.open,
                    )
                    dpg.add_button(label="Browse...", callback=lambda: dpg.show_item("dialog"))
                    dpg.add_button(label="Open", callback=self.open)
            with dpg.group(horizontal=True):
                dpg.add_button(label="Check server", callback=lambda: self.check())
                dpg.add_button(label="Reload game", callback=lambda: self.reload_game())
                dpg.add_button(label="Game textures", callback=lambda: self.show_textures())
            dpg.add_progress_bar(tag="progress", width=-1, show=False)
            dpg.add_text("Open a server folder to see its recipes.", tag="status", color=_MUTED)
            dpg.add_separator()
            self._build_filters()
            with dpg.group(horizontal=True):
                with dpg.child_window(width=-500, border=False):
                    with dpg.group(horizontal=True):
                        dpg.add_button(label="< Previous", callback=lambda: self.turn(-1))
                        dpg.add_button(label="Next >", callback=lambda: self.turn(1))
                        dpg.add_text("", tag="page", color=_MUTED)
                    with dpg.table(
                        tag="recipes",
                        header_row=True,
                        resizable=True,
                        row_background=True,
                        borders_innerV=True,
                        scrollY=True,
                        height=-1,
                        policy=dpg.mvTable_SizingStretchProp,
                    ):
                        for name, weight in zip(_COLUMNS, (3.0, 2.3, 1.4, 1.1, 1.6), strict=True):
                            dpg.add_table_column(label=name, init_width_or_weight=weight)
                with dpg.child_window(tag="details"):
                    with dpg.group(horizontal=True):
                        dpg.add_button(label="< Back", callback=lambda: self.move(-1))
                        dpg.add_button(label="Forward >", callback=lambda: self.move(1))
                    with dpg.child_window(tag="page-body", border=False, horizontal_scrollbar=True):
                        dpg.add_text("Select a recipe to inspect it.", color=_MUTED)
        if not self.remote:
            dpg.add_file_dialog(
                tag="dialog",
                directory_selector=True,
                show=False,
                modal=True,
                width=760,
                height=460,
                callback=self.picked,
            )

    def _build_filters(self) -> None:
        with dpg.group(horizontal=True):
            dpg.add_input_text(
                tag="query",
                width=560,
                hint="Search by recipe ID",
                callback=self.filtered,
                user_data="query",
            )
            dpg.add_button(label="Reset filters", callback=self.reset)
        with dpg.group(horizontal=True):
            for name, label, items, width in _FILTERS:
                dpg.add_text(label, color=_MUTED)
                dpg.add_combo(
                    items,
                    tag=f"filter-{name}",
                    width=width,
                    default_value=ANY,
                    callback=self.filtered,
                    user_data=name,
                )

    def picked(self, _sender: Any, data: dict[str, Any]) -> None:
        dpg.set_value("folder", data["file_path_name"])
        self.open()

    def progressed(self, progress: Progress) -> None:
        dpg.configure_item("progress", show=True)
        if progress.total:
            dpg.set_value("progress", progress.current / progress.total)
            count = f"{progress.current}/{progress.total}"
        else:
            count = str(progress.current)
        dpg.configure_item("progress", overlay=f"{progress.message}: {count}")

    def _say(self, text: str, color: tuple[int, int, int] = _MUTED) -> None:
        dpg.set_value("status", text)
        dpg.configure_item("status", color=color)

    def open(self, *_: Any) -> None:
        path = "" if self.remote else dpg.get_value("folder").strip().strip('"')
        if not self.remote and not path:
            self._say("Type or pick a server folder first.", _ERROR)
            return
        self._say("Opening...")
        self.opened = False
        self.browser.reset()
        self._clear()
        self._close_details()
        self._show_no_filters()
        try:
            scan = self.session.open(path, self.progressed)
            self.opened = True
            self._say(f"{scan.modpack_path}: mods: {scan.mod_count}")
            if scan.warnings:
                self._say(f"{dpg.get_value('status')}, {len(scan.warnings)} scan warnings")
            self.refresh()
        except (SessionError, TransportError) as exc:
            self._say(str(exc), _ERROR)
        finally:
            dpg.configure_item("progress", show=False)

    def done(self) -> None:
        dpg.configure_item("progress", show=False)

    def check(self) -> None:
        if self.opened:
            self.visit(Page("check", ""))
        else:
            self._say("Open a server folder first.", _ERROR)

    def check_again(self) -> None:
        self.checks.forget()
        self.show_page()

    def reload_game(self) -> None:
        if not self.opened:
            self._say("Open a server folder first.", _ERROR)
            return
        try:
            result = self.session.reload_game()
        except (SessionError, TransportError) as exc:
            self._say(str(exc), _ERROR)
            return
        if result.sent:
            self._say(f"Game reloaded: {result.reply}", _DONE)
        else:
            self._say(f"Reload failed: {result.error}", _ERROR)

    def show_textures(self) -> None:
        if self.opened:
            self.textures.open()
        else:
            self._say("Open a server folder first.", _ERROR)

    def textures_changed(self) -> None:
        """Draw everything again: the old pictures are gone."""
        self._clear()
        dpg.delete_item("page-body", children_only=True)
        self.icons.clear()
        self.machines.clear()
        self.refresh()
        self.show_page()

    def filtered(self, _sender: Any, value: str, name: str) -> None:
        self.browser.set_filter(name, value)
        self.refresh()

    def reset(self, *_: Any) -> None:
        self.browser.reset()
        self._show_no_filters()
        self.refresh()

    def _show_no_filters(self) -> None:
        dpg.set_value("query", "")
        for name, *_rest in _FILTERS:
            dpg.set_value(f"filter-{name}", ANY)

    def turn(self, pages: int) -> None:
        if self.browser.turn(pages):
            self.refresh()

    def _clear(self) -> None:
        dpg.delete_item("recipes", children_only=True, slot=1)
        self.rows = []
        dpg.set_value("page", "")

    def refresh(self) -> None:
        if not self.opened:
            return
        try:
            data = self.session.recipes(self.browser.params(), self.progressed)
        except (SessionError, TransportError) as exc:
            self._say(str(exc), _ERROR)
            return
        finally:
            dpg.configure_item("progress", show=False)
        self._clear()
        dpg.set_value("page", self.browser.received(data))
        dpg.configure_item("filter-namespace", items=options(data.namespaces))
        dpg.configure_item("filter-recipe_type", items=options(data.recipe_types))
        self.rows = []
        for recipe in data.recipes:
            with dpg.table_row(parent="recipes"):
                with dpg.group(horizontal=True):
                    holder = dpg.top_container_stack()
                    assert holder is not None
                    self.icons.image(recipe.result, holder, _LIST_ICON)
                    cell = dpg.add_selectable(
                        label=recipe.recipe_id,
                        span_columns=True,
                        user_data=recipe,
                        callback=self.selected,
                    )
                self.rows.append(cell)
                dpg.add_text(recipe.recipe_type or "-")
                status = recipe.status
                if recipe.issue_count:
                    status = f"{status} ({recipe.issue_count})"
                color = _STATUS_COLORS.get(recipe.status)
                dpg.add_text(status, **({"color": color} if color else {}))
                dpg.add_text("" if recipe.change == "none" else recipe.change)
                dpg.add_text(Path(recipe.source.replace("\\", "/")).name)

    def selected(self, sender: int | str, _value: Any, recipe: Any) -> None:
        for cell in self.rows:
            dpg.set_value(cell, cell == sender)
        self.visit(Page("recipe", recipe.recipe_id))

    def visit(self, page: Page) -> None:
        self.history.visit(page)
        self.show_page()

    def move(self, steps: int) -> None:
        if self.history.move(steps):
            self.show_page()

    def show_page(self) -> None:
        page = self.history.current
        if page is None:
            return
        dpg.delete_item("page-body", children_only=True)
        self.panel.message("Loading...")
        try:
            if page.kind in ("recipe", "edit"):
                data = self.session.show(page.target)
                if self.pack_for != page.target:
                    self.pack_for = page.target
                    self.editor.pack = default_pack(data)
                if page.kind == "edit":
                    draw = partial(self.editor.open, data)
                else:
                    draw = partial(self._recipe, data)
            elif page.kind == "item":
                made = self.session.find(page.target, "output")
                used = self.session.find(page.target, "input")
                draw = partial(self.panel.item, made, used)
            elif page.kind == "check":
                report = self.checks.load()
                draw = partial(self.checks.draw, report, self.check_again)
            else:
                draw = self._tag(page)
        except (SessionError, TransportError) as exc:
            draw = partial(self.panel.message, str(exc), _ERROR)
        dpg.delete_item("page-body", children_only=True)
        dpg.set_y_scroll("page-body", 0)
        if self.notice:
            self.panel.message(self.notice, _DONE)
            self.notice = ""
        draw()

    def _tag(self, page: Page) -> Callable[[], None]:
        """A tag that does not exist gets the same controls, so it can be created."""
        try:
            tag = self.session.tag(page.target, page.folder)
        except SessionError as exc:
            missing = str(exc)

            def draw_missing() -> None:
                self.panel.message(f"#{page.target}  ({page.folder} tag)")
                self.tags.controls(page.target, page.folder)
                self.panel.message(missing, _ERROR)

            return draw_missing

        def draw() -> None:
            self.tags.controls(tag.tag_id, tag.kind)
            remove = partial(self.tags.ask, tag.tag_id, tag.kind, adding=False)
            self.panel.tag(tag, lambda member: remove(member=member))

        return draw

    def _recipe(self, data: RecipeShowData) -> None:
        self.editor.actions(data, lambda: self.visit(Page("edit", data.recipe_id)))
        self.panel.recipe(data.recipe_id, sheets(data.versions))

    def written(self, notice: str) -> None:
        """Files changed: show the recipe as it is now and update the list."""
        page = self.history.current
        if page and page.kind == "edit" and not self.history.move(-1):
            self.history.visit(Page("recipe", page.target))
        self.notice = notice
        self.checks.forget()
        self.show_page()
        self.refresh()

    def _close_details(self) -> None:
        self.history.clear()
        self.icons.clear()
        self.machines.clear()
        self.checks.forget()
        self.pack_for = ""
        dpg.delete_item("page-body", children_only=True)
        dpg.add_text("Select a recipe to inspect it.", parent="page-body", color=_MUTED)

    def run(self) -> None:
        dpg.create_context()
        font = next((path for path in _FONTS if Path(path).is_file()), None)
        if font:
            with dpg.font_registry(), dpg.font(font, 17) as loaded:
                dpg.add_font_range_hint(dpg.mvFontRangeHint_Cyrillic)
            dpg.bind_font(loaded)
        self.build()
        dpg.create_viewport(title="Modpack Workbench", width=1280, height=800)
        dpg.setup_dearpygui()
        dpg.show_viewport()
        dpg.set_primary_window("main", True)
        self.icons.start()
        # After the first frame, so the window is visible while the folder is read.
        if self.remote or self.folder:
            dpg.set_frame_callback(2, self.open)
        dpg.start_dearpygui()
        dpg.destroy_context()
