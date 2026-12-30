"""Sort a recipe into what the inspector shows. No window code here."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from typing import Any

from protocol.recipes import RecipeField, RecipePart, RecipeVersion
from rclient.history import Page

_ID_KEYS = ("item", "tag", "fluid", "fluidTag", "id")
_GRID_WITH_NAMES = 3  # wider patterns show symbols only


@dataclass(frozen=True, slots=True)
class Slot:
    label: str  # the field, such as "Results"
    text: str
    links: tuple[Page, ...] = ()  # where a click on the text leads; several for alternatives
    count: int | None = None
    path: str = ""  # the field of the recipe


@dataclass(frozen=True, slots=True)
class Cell:
    text: str
    full: str  # for the tooltip, empty for an empty cell
    links: tuple[Page, ...] = ()


@dataclass(frozen=True, slots=True)
class Step:
    title: str
    slots: tuple[Slot, ...]


@dataclass
class PartSheet:
    title: str
    recipe_type: str = ""
    inputs: list[Slot] = field(default_factory=list)
    grid: list[list[Cell]] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    outputs: list[Slot] = field(default_factory=list)
    parameters: list[Slot] = field(default_factory=list)
    conditions: list[str] = field(default_factory=list)


@dataclass
class VersionSheet:
    heading: str
    effective: bool
    note: str  # why there is nothing to show, or empty
    issues: list[str]
    parts: list[PartSheet]
    raw: str
    disabled: bool = False


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _unwrapped(entry: Any) -> Any:
    """``{"item": {"id": ...}, "chance": 0.5}`` as one object."""
    if isinstance(entry, dict) and isinstance(entry.get("item"), dict):
        return {**entry["item"], **{k: v for k, v in entry.items() if k != "item"}}
    return entry


def stack_text(entry: Any) -> str:
    """``create:iron_sheet x4``, ``#c:plates``, ``fluid minecraft:water 250``."""
    entry = _unwrapped(entry)
    if isinstance(entry, list):
        return " | ".join(stack_text(one) for one in entry)
    if isinstance(entry, str):
        return entry
    key = next((k for k in _ID_KEYS if k in entry), None) if isinstance(entry, dict) else None
    if key is None:
        return _dump(entry)
    prefix = {"item": "", "id": "", "tag": "#", "fluid": "fluid ", "fluidTag": "fluid #"}[key]
    if key == "tag" and "amount" in entry:
        prefix = "fluid #"
    text = f"{prefix}{entry[key]}"
    rest = [k for k in entry if k not in (key, "count", "amount", "chance")]
    if "count" in entry:
        text += f" x{entry['count']}"
    if "amount" in entry:
        text += f" {entry['amount']}"
    if "chance" in entry:
        text += f" (chance {entry['chance']})"
    return " ".join([text, *(f"{k}={_dump(entry[k])}" for k in rest)])


def links_of(entry: Any) -> tuple[Page, ...]:
    """The pages a stack refers to."""
    entry = _unwrapped(entry)
    if isinstance(entry, list):
        return tuple(page for one in entry for page in links_of(one))
    if isinstance(entry, str):
        return (Page("item", entry),) if ":" in entry else ()
    if not isinstance(entry, dict):
        return ()
    for key, kind, folder in (
        ("item", "item", ""),
        ("id", "item", ""),
        ("fluid", "item", ""),
        ("tag", "tag", "items"),
        ("fluidTag", "tag", "fluids"),
    ):
        if isinstance(entry.get(key), str):
            if key == "tag" and "amount" in entry:
                folder = "fluids"
            return (Page(kind, entry[key], folder),)
    return ()


def _slot(label: str, entry: Any) -> Slot:
    count = entry.get("count") if isinstance(entry, dict) else None
    return Slot(
        label, stack_text(entry), links_of(entry), count if isinstance(count, int) else None
    )


def _step(number: int, step: Any) -> Step:
    if not isinstance(step, dict):
        return Step(f"{number}. {_dump(step)}", ())
    slots: list[Slot] = []
    for name, label in (("ingredients", "In"), ("results", "Out")):
        entries = step.get(name)
        if isinstance(entries, list):
            slots.extend(_slot(label, entry) for entry in entries)
    return Step(f"{number}. {step.get('type', 'step')}", tuple(slots))


def _slots(spec: RecipeField) -> list[Slot]:
    return [replace(slot, path=spec.path) for slot in _field_slots(spec)]


def _field_slots(spec: RecipeField) -> list[Slot]:
    value = spec.value
    if spec.kind == "keyed_stacks" and isinstance(value, dict):
        return [_slot(symbol, one) for symbol, one in value.items()]
    if spec.kind == "stacks" and isinstance(value, list):
        return [_slot(spec.label, one) for one in value]
    return [_slot(spec.label, value)]


def _grid(rows: list[Any], keys: dict[str, Any]) -> list[list[Cell]]:
    width = max((len(str(row)) for row in rows), default=0)
    cells: list[list[Cell]] = []
    for row in rows:
        line: list[Cell] = []
        for symbol in str(row).ljust(width):
            if symbol == " ":
                line.append(Cell("", ""))
                continue
            full = stack_text(keys[symbol]) if symbol in keys else f"{symbol} is not in the key"
            tag = "#" if full.startswith("#") else ""
            short = tag + full.rsplit(":", 1)[-1] if width <= _GRID_WITH_NAMES else symbol
            line.append(Cell(short, full, links_of(keys.get(symbol))))
        cells.append(line)
    return cells


def _part(part: RecipePart) -> PartSheet:
    if part.integration is None:
        sheet = PartSheet(f"{part.recipe_type}: no integration describes this type")
    else:
        sheet = PartSheet(f"{part.integration}: {part.label}  ({part.recipe_type})")
    sheet.recipe_type = part.recipe_type or ""
    keys = next((f.value for f in part.fields if f.kind == "keyed_stacks"), {})
    for spec in part.fields:
        if spec.kind == "pattern" and isinstance(spec.value, list):
            sheet.grid = _grid(spec.value, keys if isinstance(keys, dict) else {})
        elif spec.kind == "steps" and isinstance(spec.value, list):
            sheet.steps = [_step(n, step) for n, step in enumerate(spec.value, 1)]
        elif spec.role == "input":
            sheet.inputs.extend(_slots(spec))
        elif spec.role in ("output", "intermediate"):
            sheet.outputs.extend(_slots(spec))
        else:
            sheet.parameters.append(Slot(spec.label, _dump(spec.value)))
    for name, value in part.undescribed.items():
        sheet.parameters.append(Slot(f"{name} (not described)", _dump(value)))
    sheet.conditions = [_dump(value) for value in part.conditions.values()]
    return sheet


def _issues(version: RecipeVersion) -> list[str]:
    lines: list[str] = []
    for part in version.parts:
        lines.extend(f"Makes items of a mod that was not found: {m}" for m in part.missing_mods)
        for issue in part.issues:
            detail = f" ({issue.detail})" if issue.detail else ""
            lines.append(f"{issue.path}: {issue.message}{detail}")
    return lines


def item_ids(versions: list[VersionSheet]) -> list[str]:
    """Every item a page links to, for loading the icons at once."""
    parts = [part for version in versions for part in version.parts]
    slots = [s for p in parts for s in (*p.inputs, *p.outputs)]
    slots += [s for p in parts for step in p.steps for s in step.slots]
    cells = [c for p in parts for row in p.grid for c in row]
    links = [link for holder in (*slots, *cells) for link in holder.links]
    return list(dict.fromkeys(link.target for link in links if link.kind == "item"))


def sheets(versions: list[RecipeVersion]) -> list[VersionSheet]:
    """The version the game uses comes first."""
    found: list[VersionSheet] = []
    for version in sorted(versions, key=lambda v: not v.effective):
        state = "in effect" if version.effective else "overridden"
        note = version.error or ""
        if version.disabled:
            note = "This file switches the recipe off."
        found.append(
            VersionSheet(
                f"{version.source}  ({state})",
                version.effective,
                note,
                _issues(version),
                [_part(part) for part in version.parts],
                json.dumps(version.raw, indent=2, ensure_ascii=False),
                version.disabled,
            )
        )
    return found
