"""The draft of an edited recipe, and what to say before a change. No window code here."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from protocol.changes import DisableData, RestoreData, TagEditData
from protocol.recipes import RecipeField, RecipeShowData, RecipeVersion

DEFAULT_PACK = "workbench"
ID_KEYS = ("item", "tag", "fluid", "fluidTag")
_AMOUNT_KEYS = {"item": "count", "tag": "count", "fluid": "amount", "fluidTag": "amount"}


@dataclass
class Row:
    """One ingredient or result. Keys of the entry that are not shown here are kept."""

    symbol: str | None  # the letter of a shaped recipe
    key: str
    ref: str
    amount: str
    original: dict[str, Any] = field(default_factory=dict)
    new: bool = False  # added here, so its letter can still be chosen

    def value(self) -> dict[str, Any]:
        entry: dict[str, Any] = {}
        old_key = next((k for k in ID_KEYS if k in self.original), None)
        for name, value in self.original.items():
            if name == old_key:
                entry[self.key] = self.ref.strip()
            elif name not in ("count", "amount"):
                entry[name] = value
        entry.setdefault(self.key, self.ref.strip())
        if self.amount.strip():
            try:
                entry[_AMOUNT_KEYS[self.key]] = int(self.amount)
            except ValueError:
                raise ValueError(f"{self.amount!r} is not a whole number") from None
        return entry


def _row(entry: Any, symbol: str | None = None) -> Row | None:
    """None when the entry is too unusual for a row: alternatives, a plain string."""
    if not isinstance(entry, dict):
        return None
    keys = [k for k in ID_KEYS if k in entry]
    if len(keys) != 1 or not isinstance(entry[keys[0]], str):
        return None
    amount = entry.get(_AMOUNT_KEYS[keys[0]], "")
    return Row(symbol, keys[0], entry[keys[0]], str(amount), entry)


@dataclass
class FieldDraft:
    path: str
    label: str
    mode: str  # "keyed", "stacks", "stack" or "text"
    original: Any
    rows: list[Row] = field(default_factory=list)
    text: str = ""

    def value(self) -> Any:
        if self.mode == "keyed":
            symbols = [row.symbol or "" for row in self.rows]
            for symbol in symbols:
                if len(symbol) != 1 or symbol == " ":
                    raise ValueError(f"a key is one character, not {symbol!r}")
                if symbols.count(symbol) > 1:
                    raise ValueError(f"the key {symbol!r} is used twice")
            return {row.symbol: row.value() for row in self.rows}
        if self.mode == "stacks":
            return [row.value() for row in self.rows]
        if self.mode == "stack":
            return self.rows[0].value()
        if isinstance(self.original, str):
            return self.text
        try:
            return json.loads(self.text)
        except ValueError as exc:
            raise ValueError(f"not valid JSON ({exc})") from None

    def add_row(self) -> None:
        symbol = "" if self.mode == "keyed" else None
        self.rows.append(Row(symbol, "item", "", "", new=True))


def _field(path: str, label: str, kind: str, value: Any) -> FieldDraft:
    entries: list[tuple[str | None, Any]] = []
    mode = "text"
    if kind == "keyed_stacks" and isinstance(value, dict):
        mode = "keyed"
        entries.extend(value.items())
    elif kind == "stacks" and isinstance(value, list):
        mode = "stacks"
        entries.extend((None, one) for one in value)
    elif kind == "stack":
        mode = "stack"
        entries.append((None, value))
    rows = [_row(entry, symbol) for symbol, entry in entries]
    if mode != "text" and all(rows):
        return FieldDraft(path, label, mode, value, [row for row in rows if row])
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
    return FieldDraft(path, label, "text", value, text=text)


@dataclass
class Draft:
    recipe_id: str
    source: str  # the file the changes are applied to
    fields: list[FieldDraft]

    def edits(self) -> list[dict[str, str]]:
        """Changed fields only. A value goes as JSON text, so its type survives the trip."""
        edits: list[dict[str, str]] = []
        for draft in self.fields:
            try:
                value = draft.value()
            except ValueError as exc:
                raise ValueError(f"{draft.label}: {exc}") from None
            if value != draft.original:
                edits.append({"path": draft.path, "value": json.dumps(value, ensure_ascii=False)})
        self._match_pattern({edit["path"] for edit in edits})
        return edits

    def _match_pattern(self, changed: set[str]) -> None:
        """The game refuses a recipe whose pattern and key do not use the same letters."""
        fields = {draft.path: draft for draft in self.fields}
        key, pattern = fields.get("key"), fields.get("pattern")
        if not key or not pattern or key.mode != "keyed" or not changed & {"key", "pattern"}:
            return
        rows = pattern.value()
        if not isinstance(rows, list):
            return
        used = {letter for row in rows for letter in str(row)} - {" "}
        defined = set(key.value())
        if used - defined:
            raise ValueError(f"the pattern uses {', '.join(sorted(used - defined))} without a key")
        if defined - used:
            raise ValueError(
                f"the pattern does not use the key {', '.join(sorted(defined - used))}"
            )


def default_pack(data: RecipeShowData) -> str:
    """The pack whose version is in effect, so a change is not hidden by it."""
    source = next((v.source for v in data.versions if v.effective), "")
    return source.removeprefix("pack ") if source.startswith("pack ") else DEFAULT_PACK


def _base(data: RecipeShowData, pack: str) -> RecipeVersion | None:
    """What the server edits: the recipe of that pack, else the one in the mod."""
    own = next((v for v in data.versions if v.source == f"pack {pack}" and not v.disabled), None)
    return own or next((v for v in data.versions if not v.source.startswith("pack ")), None)


def make_draft(data: RecipeShowData, pack: str) -> Draft:
    """Raises ValueError when the recipe cannot be edited field by field."""
    version = _base(data, pack)
    if version is None:
        raise ValueError(f"No mod has this recipe, and it is not in the pack {pack}")
    raw = version.raw
    if not isinstance(raw, dict) or "type" not in raw or len(version.parts) != 1:
        raise ValueError("Conditional and unreadable recipes cannot be edited here yet")
    part = version.parts[0]
    described: list[RecipeField] = part.fields
    fields = [_field(f.path, f.label, f.kind, f.value) for f in described]
    fields += [_field(name, name, "", value) for name, value in part.undescribed.items()]
    return Draft(data.recipe_id, version.source, fields)


def _other_winner(data: RecipeShowData, pack: str) -> str:
    source = next((v.source for v in data.versions if v.effective), "")
    if source.startswith("pack ") and source != f"pack {pack}":
        return f"Note: {source} has its own version and may override this change."
    return ""


def about_disable(data: RecipeShowData, preview: DisableData, pack: str) -> tuple[list[str], bool]:
    """Lines for the confirmation, and whether confirming has to force."""
    if preview.already_disabled:
        return [f"Already disabled in {pack}."], False
    if preview.kept_custom:
        return [
            f"{pack} has a custom version of {data.recipe_id}.",
            "Disabling replaces that file; the custom recipe is lost.",
        ], True
    lines = [f"Disable {data.recipe_id} in the pack {pack}."]
    if preview.not_found:
        lines.append("Note: no mod has this recipe.")
    return [*lines, *filter(None, [_other_winner(data, pack)])], False


def about_restore(data: RecipeShowData, preview: RestoreData, pack: str) -> list[str]:
    if preview.not_in_pack:
        return [f"The pack {pack} does not change this recipe."]
    lines = [f"Delete the file of {data.recipe_id} from the pack {pack}."]
    if not any(not v.source.startswith("pack ") for v in data.versions):
        lines.append("No mod has this recipe: it will be gone.")
    return lines


def about_tag(preview: TagEditData, pack: str) -> list[str]:
    """What a change of a tag would do, for the confirmation."""
    tag = f"#{preview.tag_id}"
    lines = [f"Change {tag} in the pack {pack}." if not preview.unchanged else "Nothing to change."]
    lines.extend(f"Add {member}" for member in preview.added)
    lines.extend(f"Remove {member}" for member in preview.removed)
    lines.extend(f"Already in the tag: {member}" for member in preview.already_present)
    lines.extend(f"Not in the tag itself: {member}" for member in preview.not_found)
    if preview.snapshot and not preview.unchanged:
        lines.append(
            'The whole tag is written with "replace": true, so later mods can no longer add to it.'
        )
    lines.extend(f"Nested tag written out: #{name}" for name in preview.flattened)
    for member, sources in preview.not_effective.items():
        lines.append(f"{member} still comes from {', '.join(sources)}, which loads later.")
    return [*lines, *preview.warnings]
