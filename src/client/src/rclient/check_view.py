"""The check page: what is wrong on the server, and fixing unknown item IDs."""

# dearpygui types its "with" blocks as returning an ID, which pyright rejects.
# pyright: reportGeneralTypeIssues=false

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import dearpygui.dearpygui as dpg

from protocol.check import CheckData
from rclient import theme
from rclient.diagnostics import about_fix, summary
from rclient.dialogs import confirm, outcome
from rclient.editor import DEFAULT_PACK
from rclient.history import Page
from rclient.session import Session, SessionError
from rclient.transport import OnProgress, TransportError

_MUTED = theme.MUTED
_PROBLEM = theme.WARNING
_ERROR = theme.ERROR
_PAGE = "page-body"
_FAILURES = (SessionError, TransportError)
_LIMIT = 100

Link = Callable[[int | str, str, Page], Any]


class CheckPage:
    def __init__(
        self,
        session: Session,
        link: Link,
        written: Callable[[str], None],
        progress: OnProgress,
        done: Callable[[], None],
    ) -> None:
        self.session = session
        self.link = link
        self.written = written
        self.progress = progress
        self.done = done  # hides the progress bar
        self.pack = DEFAULT_PACK
        self.unsafe = False
        self.reload = False
        self._report: CheckData | None = None

    def forget(self) -> None:
        """Files changed: the next visit checks again."""
        self._report = None

    def load(self) -> CheckData:
        if self._report is None:
            try:
                self._report = self.session.check(self.progress)
            finally:
                self.done()
        return self._report

    def draw(self, report: CheckData, again: Callable[[], None]) -> None:
        dpg.add_button(label="Run again", parent=_PAGE, callback=lambda: again())
        for line in summary(report):
            self._text(_PAGE, line)
        for warning in report.warnings:
            self._text(_PAGE, warning, _PROBLEM)
        self._fix_controls()
        self._unknown(report)
        self._tags(report)
        self._mods(report)
        self._types(report)

    def _text(self, parent: int | str, text: str, color: tuple[int, ...] = _MUTED) -> None:
        dpg.add_text(text, parent=parent, wrap=0, color=color)

    def _section(self, title: str, count: int, *, open_: bool = True) -> int | str:
        return dpg.add_tree_node(
            label=f"{title} ({count})", parent=_PAGE, default_open=open_ and count > 0
        )

    def _recipes(self, parent: int | str, recipe_ids: list[str]) -> None:
        for recipe_id in recipe_ids[:_LIMIT]:
            self.link(parent, recipe_id, Page("recipe", recipe_id))
        if len(recipe_ids) > _LIMIT:
            self._text(parent, f"... and {len(recipe_ids) - _LIMIT} more")

    def _unknown(self, report: CheckData) -> None:
        node = self._section("Unknown items", len(report.unknown_items))
        for item in report.unknown_items[:_LIMIT]:
            self.link(node, item.item_id, Page("item", item.item_id))
            self._text(node, "    no mod has this item", theme.ERROR)
            if item.hints:
                self._text(node, f"    did you mean {', '.join(item.hints)}?")

    def _tags(self, report: CheckData) -> None:
        node = self._section("Tags that cannot be used", len(report.unusable_tags))
        for tag in report.unusable_tags[:_LIMIT]:
            self.link(node, f"#{tag.tag_id}", Page("tag", tag.tag_id, tag.kind))
            hints = f", did you mean {', '.join(tag.hints)}?" if tag.hints else ""
            self._text(node, f"    {tag.reason}{hints}", theme.ERROR)
            recipes = dpg.add_tree_node(label=f"Recipes ({len(tag.recipes)})", parent=node)
            self._recipes(recipes, tag.recipes)

    def _mods(self, report: CheckData) -> None:
        node = self._section("Recipes of missing mods", len(report.missing_mods), open_=False)
        for mod in report.missing_mods:
            child = dpg.add_tree_node(label=f"{mod.namespace} ({len(mod.recipes)})", parent=node)
            self._recipes(child, [recipe.recipe_id for recipe in mod.recipes])

    def _types(self, report: CheckData) -> None:
        broken = [t for t in report.types if t.problems]
        node = self._section("Problems by recipe type", len(broken), open_=False)
        for checked in broken:
            title = f"{checked.recipe_type}: {checked.total - checked.clean} of {checked.total}"
            child = dpg.add_tree_node(label=title, parent=node)
            for problem in checked.problems:
                text = f"{problem.path}: {problem.message}  x{problem.count}"
                self._text(child, text, theme.status_color(problem.kind))
                self._recipes(child, [example.recipe_id for example in problem.examples])
        other = self._section("Types without a description", len(report.undescribed), open_=False)
        for recipe_type, count in report.undescribed.items():
            self._text(other, f"{count}  {recipe_type}")

    # -- fixes ------------------------------------------------------------------

    def _fix_controls(self) -> None:
        dpg.add_separator(parent=_PAGE)
        with dpg.group(horizontal=True, parent=_PAGE):
            dpg.add_button(label="Preview fixes", callback=lambda: self.ask_fix())
            dpg.add_checkbox(
                label="Include unsafe",
                default_value=self.unsafe,
                callback=lambda _s, value: setattr(self, "unsafe", value),
            )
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
        dpg.add_text("", tag="fix-error", parent=_PAGE, wrap=0, color=_ERROR)
        dpg.add_separator(parent=_PAGE)

    def ask_fix(self) -> None:
        pack, unsafe, reload = self.pack, self.unsafe, self.reload
        try:
            preview = self.session.fix(pack, unsafe=unsafe, dry_run=True)
        except _FAILURES as exc:
            dpg.set_value("fix-error", str(exc))
            return
        finally:
            self.done()
        lines, diff, anything = about_fix(preview)

        def apply() -> None:
            try:
                result = self.session.fix(pack, unsafe=unsafe, reload=reload)
            except _FAILURES as exc:
                dpg.set_value("fix-error", str(exc))
                return
            self.written(outcome(f"Fixed {len(result.fixes.recipes)} recipes.", result))

        confirm(lines, apply if anything else None, diff)
