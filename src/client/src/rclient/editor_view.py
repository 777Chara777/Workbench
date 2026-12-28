"""The edit page and the Disable and Restore buttons."""

# dearpygui types its "with" blocks as returning an ID, which pyright rejects.
# pyright: reportGeneralTypeIssues=false

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import dearpygui.dearpygui as dpg

from protocol.changes import EditData
from protocol.recipes import RecipeShowData
from rclient import suggest_view
from rclient.dialogs import confirm, draw_diff, outcome
from rclient.editor import ID_KEYS, Draft, FieldDraft, Row, about_disable, about_restore, make_draft
from rclient.session import Session, SessionError
from rclient.transport import TransportError

_MUTED = (150, 150, 160)
_PROBLEM = (240, 170, 60)
_ERROR = (235, 110, 100)
_HEADING = (130, 180, 240)
_PAGE = "page-body"
_FAILURES = (SessionError, TransportError)

Written = Callable[[str], None]


def _text(parent: int | str, text: str, color: tuple[int, ...] = (-255, 0, 0, 255)) -> None:
    dpg.add_text(text, parent=parent, wrap=0, color=color)


class Editor:
    def __init__(self, session: Session, written: Written) -> None:
        self.session = session
        self.written = written  # called after files changed, with what to say
        self.pack = ""
        self.reload = False
        self.draft: Draft | None = None
        self._previewed: list[dict[str, str]] | None = None
        self._leave: int | str | None = None

    # -- buttons above a recipe -------------------------------------------------

    def actions(self, data: RecipeShowData, edit: Callable[[], None]) -> None:
        with dpg.group(horizontal=True, parent=_PAGE):
            dpg.add_button(label="Edit", callback=lambda: edit())
            dpg.add_button(label="Disable", callback=lambda: self.ask_disable(data))
            dpg.add_button(label="Restore", callback=lambda: self.ask_restore(data))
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
        dpg.add_text("", tag="action-error", parent=_PAGE, wrap=0, color=_ERROR)

    def ask_disable(self, data: RecipeShowData) -> None:
        pack, reload = self.pack, self.reload
        try:
            preview = self.session.disable(data.recipe_id, pack, dry_run=True)
        except _FAILURES as exc:
            dpg.set_value("action-error", str(exc))
            return
        lines, force = about_disable(data, preview, pack)

        def apply() -> None:
            try:
                done = self.session.disable(data.recipe_id, pack, force=force, reload=reload)
            except _FAILURES as exc:
                dpg.set_value("action-error", str(exc))
                return
            self.written(outcome(f"Disabled in {pack}.", done))

        confirm(lines, None if preview.already_disabled else apply)

    def ask_restore(self, data: RecipeShowData) -> None:
        pack, reload = self.pack, self.reload
        try:
            preview = self.session.restore(data.recipe_id, pack, dry_run=True)
        except _FAILURES as exc:
            dpg.set_value("action-error", str(exc))
            return

        def apply() -> None:
            try:
                done = self.session.restore(data.recipe_id, pack, reload=reload)
            except _FAILURES as exc:
                dpg.set_value("action-error", str(exc))
                return
            self.written(outcome(f"Restored: removed from {pack}.", done))

        lines = about_restore(data, preview, pack)
        confirm(lines, apply if preview.changed else None)

    # -- the edit page ----------------------------------------------------------

    def open(self, data: RecipeShowData) -> None:
        self._previewed = None
        _text(_PAGE, f"Editing {data.recipe_id}")
        try:
            self.draft = make_draft(data, self.pack)
        except ValueError as exc:
            self.draft = None
            _text(_PAGE, str(exc), _PROBLEM)
            return
        _text(_PAGE, f"Based on {self.draft.source}, saved to the pack {self.pack}", _MUTED)
        dpg.add_group(tag="fields", parent=_PAGE)
        self._draw_fields()
        with dpg.group(horizontal=True, parent=_PAGE):
            dpg.add_button(label="Preview changes", callback=lambda: self.preview())
            dpg.add_button(label="Apply", tag="apply", enabled=False, callback=lambda: self.apply())
        dpg.add_group(tag="preview", parent=_PAGE)

    def _on_leave(self) -> int | str:
        """Check the draft whenever a field is left after a change."""
        if self._leave is None:
            with dpg.item_handler_registry() as registry:
                dpg.add_item_deactivated_after_edit_handler(callback=lambda: self.preview())
            self._leave = registry
        assert self._leave is not None
        return self._leave

    def _changed(self) -> None:
        self._previewed = None
        dpg.configure_item("apply", enabled=False)

    def _draw_fields(self) -> None:
        assert self.draft is not None
        dpg.delete_item("fields", children_only=True)
        for draft in self.draft.fields:
            _text("fields", draft.label, _HEADING)
            if draft.mode == "text":
                self._draw_text(draft)
            else:
                self._draw_rows(draft)

    def _draw_text(self, draft: FieldDraft) -> None:
        def typed(_sender: Any, value: str) -> None:
            draft.text = value
            self._changed()

        lines = draft.text.count("\n") + 1
        item = dpg.add_input_text(
            parent="fields",
            width=-1,
            default_value=draft.text,
            multiline=lines > 1,
            height=min(lines, 12) * 20 + 8 if lines > 1 else 0,
            callback=typed,
        )
        dpg.bind_item_handler_registry(item, self._on_leave())

    def _draw_rows(self, draft: FieldDraft) -> None:
        def typed(_sender: Any, value: str, target: tuple[Any, str]) -> None:
            setattr(target[0], target[1], value)
            self._changed()

        def chosen(sender: Any, value: str, target: tuple[Any, str]) -> None:
            typed(sender, value, target)
            self.preview()

        for index, row in enumerate(draft.rows):
            ref: int | str = 0
            with dpg.group(horizontal=True, parent="fields"):
                if row.new:
                    item = dpg.add_input_text(
                        width=30,
                        hint="key",
                        default_value=row.symbol or "",
                        callback=typed,
                        user_data=(row, "symbol"),
                    )
                    dpg.bind_item_handler_registry(item, self._on_leave())
                elif row.symbol is not None:
                    dpg.add_text(row.symbol)
                dpg.add_combo(
                    list(ID_KEYS),
                    width=90,
                    default_value=row.key,
                    callback=chosen,
                    user_data=(row, "key"),
                )
                # The ID takes what the count and the remove button leave of the panel.
                for name, width, hint in (("ref", -110, "mod:name"), ("amount", 60, "count")):
                    item = dpg.add_input_text(
                        width=width,
                        hint=hint,
                        default_value=getattr(row, name),
                        callback=typed,
                        user_data=(row, name),
                    )
                    dpg.bind_item_handler_registry(item, self._on_leave())
                    if name == "ref":
                        ref = item
                if draft.mode in ("stacks", "keyed"):
                    dpg.add_button(
                        label="x",
                        user_data=(draft, index),
                        callback=lambda _s, _a, target: self._remove(*target),
                    )
            holder = dpg.add_group(parent="fields", indent=20)
            self._suggest_under(ref, holder, row)
        if draft.mode in ("stacks", "keyed"):
            dpg.add_button(
                label="+ Add key" if draft.mode == "keyed" else "+ Add",
                parent="fields",
                user_data=draft,
                callback=lambda _s, _a, target: self._add(target),
            )

    def _suggest_under(self, ref: int | str, holder: int | str, row: Row) -> None:
        def chosen(value: str) -> None:
            row.ref = value
            dpg.set_value(ref, value)
            self.preview()

        def typed(_sender: Any, value: str) -> None:
            row.ref = value
            self._changed()
            suggest_view.show(self.session, holder, row.key, value, chosen)

        dpg.configure_item(ref, callback=typed)

    def _add(self, draft: FieldDraft) -> None:
        draft.add_row()
        self._changed()
        self._draw_fields()

    def _remove(self, draft: FieldDraft, index: int) -> None:
        del draft.rows[index]
        self._changed()
        self._draw_fields()
        self.preview()

    def _request(self, edits: list[dict[str, str]], *, dry_run: bool) -> EditData:
        assert self.draft is not None
        return self.session.edit(
            self.draft.recipe_id,
            edits,
            self.pack,
            dry_run=dry_run,
            reload=self.reload and not dry_run,
        )

    def preview(self) -> None:
        if self.draft is None or not dpg.does_item_exist("preview"):
            return
        self._changed()
        dpg.delete_item("preview", children_only=True)
        try:
            edits = self.draft.edits()
            if not edits:
                _text("preview", "No changes yet.", _MUTED)
                return
            result = self._request(edits, dry_run=True)
        except (ValueError, *_FAILURES) as exc:
            _text("preview", str(exc), _ERROR)
            return
        for line in [*result.item_warnings, *result.warnings, *result.notes]:
            _text("preview", line, _PROBLEM)
        for name in result.other_packs:
            _text("preview", f"pack {name} also has this recipe and may override it.", _PROBLEM)
        draw_diff("preview", result.diff)
        if not result.unchanged:
            self._previewed = edits
            dpg.configure_item("apply", enabled=True)

    def apply(self) -> None:
        # Only what was shown in the diff is written.
        if self.draft is None or self._previewed is None:
            return
        if self.draft.edits() != self._previewed:
            self.preview()
            return
        try:
            result = self._request(self._previewed, dry_run=False)
        except _FAILURES as exc:
            _text("preview", str(exc), _ERROR)
            return
        self.written(outcome(f"Saved to the pack {self.pack}.", result))
