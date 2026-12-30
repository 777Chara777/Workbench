"""Read integration files and check that they follow the format.

A hand-written file is easy to get wrong, so every problem is collected and reported at once,
with the place where it was found. Unknown keys are errors: they are almost always typos.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from rserver.integrations.model import (
    FORMAT_VERSION,
    ID_KEYS,
    KINDS,
    ROLES_BY_KIND,
    STACK_KINDS,
    FieldSpec,
    Integration,
    RecipeTypeSpec,
)
from rserver.integrations.registry import IntegrationRegistry

_INTEGRATION_ID = re.compile(r"^[a-z0-9_.-]+$")
_RESOURCE_ID = re.compile(r"^[a-z0-9_.-]+:[a-z0-9_./-]+$")

_TOP_KEYS = frozenset({"format", "id", "name", "mod_ids", "minecraft", "recipe_types"})
_TYPE_KEYS = frozenset({"label", "fields", "notes"})
_FIELD_KEYS = frozenset(
    {
        "path",
        "kind",
        "role",
        "label",
        "required",
        "accepts",
        "chance",
        "min",
        "max",
        "values",
        "key_field",
        "step_types",
        "notes",
    }
)
# Keys that only make sense for some kinds of fields.
_ONLY_FOR_KINDS: dict[str, frozenset[str]] = {
    "accepts": STACK_KINDS,
    "chance": frozenset({"stacks", "stack"}),
    "values": frozenset({"enum"}),
    "key_field": frozenset({"pattern"}),
    "step_types": frozenset({"steps"}),
    "min": frozenset({"stacks", "steps", "integer", "number", "pattern"}),
    "max": frozenset({"stacks", "steps", "integer", "number", "pattern"}),
}


class IntegrationError(ValueError):
    """The file does not follow the integration format."""

    def __init__(self, source: str, problems: list[str]) -> None:
        super().__init__(f"{source}: " + "; ".join(problems))
        self.source = source
        self.problems = problems


class _Problems:
    def __init__(self) -> None:
        self.items: list[str] = []

    def add(self, where: str, message: str) -> None:
        self.items.append(f"{where}: {message}")


def parse_integration(data: Any, source: str = "<memory>") -> Integration:
    problems = _Problems()
    integration = _parse_top(data, problems)
    if problems.items or integration is None:
        raise IntegrationError(source, problems.items)
    return integration


def load_integration_file(path: Path) -> Integration:
    return _parse_text(path.read_text(encoding="utf-8-sig"), str(path))


def load_builtins(minecraft: str | None = None) -> IntegrationRegistry:
    """The integrations that ship with Workbench, for the recipe format of a game version."""
    # 1.21 changed how recipes are written; every other version is read as 1.20.1.
    target = "1.21.1" if (minecraft or "").startswith("1.21") else "1.20.1"
    registry = IntegrationRegistry()
    package = resources.files("rserver.integrations.builtins")
    for entry in sorted(package.iterdir(), key=lambda item: item.name):
        if entry.name.endswith(".json"):
            parsed = _parse_text(entry.read_text(encoding="utf-8-sig"), entry.name)
            if parsed.minecraft and target not in parsed.minecraft:
                continue
            registry.add(dataclasses.replace(parsed, origin="built-in", source=entry.name))
    return registry


CONFIG_DIR_ENV = "WORKBENCH_CONFIG_DIR"


def user_integrations_dir() -> Path:
    """Where a user keeps their own descriptions, for every server.

    ``WORKBENCH_CONFIG_DIR`` moves the whole configuration folder (handy for a portable copy).
    """
    override = os.environ.get(CONFIG_DIR_ENV)
    if override:
        base = Path(override)
    elif os.name == "nt":
        appdata = os.environ.get("APPDATA")
        base = (Path(appdata) if appdata else Path.home() / "AppData" / "Roaming") / "Workbench"
    else:
        config = os.environ.get("XDG_CONFIG_HOME")
        base = (Path(config) if config else Path.home() / ".config") / "workbench"
    return base / "integrations"


@dataclass
class RegistryLoad:
    """Every description in use, and what was said about loading them."""

    registry: IntegrationRegistry
    notes: list[str] = field(default_factory=list)  # a description replaced another one
    problems: list[str] = field(default_factory=list)  # files that were skipped, and why


def load_registry(
    folders: Sequence[tuple[str, Path]] = (), minecraft: str | None = None
) -> RegistryLoad:
    """The built-in descriptions, then the ``*.json`` files of each folder in turn.

    A later description replaces an earlier one for the same recipe type, so the most specific
    place wins. A file that does not follow the format is skipped and reported, never fatal.
    """
    registry = load_builtins(minecraft)
    notes: list[str] = []
    problems: list[str] = []
    for origin, folder in folders:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.json")):
            try:
                parsed = load_integration_file(path)
            except IntegrationError as exc:
                problems.extend(f"{path}: {problem}" for problem in exc.problems)
                continue
            except (OSError, UnicodeDecodeError) as exc:
                problems.append(f"{path}: {exc}")
                continue
            integration = dataclasses.replace(parsed, origin=origin, source=str(path))
            for replaced in registry.add(integration, replace=True):
                notes.append(
                    f"{replaced.type_id}: {integration.id} ({origin}) replaces "
                    f"{replaced.previous.id} ({replaced.previous.origin})"
                )
    return RegistryLoad(registry, notes, problems)


def _parse_text(text: str, source: str) -> Integration:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise IntegrationError(source, [f"invalid JSON: {exc}"]) from exc
    return parse_integration(data, source)


def _parse_top(data: Any, problems: _Problems) -> Integration | None:
    if not isinstance(data, dict):
        problems.add("file", "must be a JSON object")
        return None
    _reject_unknown(data, _TOP_KEYS, "file", problems)
    file_format = data.get("format")
    if isinstance(file_format, int) and file_format > FORMAT_VERSION:
        problems.add(
            "format",
            f"{file_format} is newer than this Workbench understands (format {FORMAT_VERSION}), "
            "please update Workbench",
        )
    elif file_format != FORMAT_VERSION:
        problems.add("format", f"must be {FORMAT_VERSION}, got {file_format!r}")

    integration_id = data.get("id")
    if not isinstance(integration_id, str) or not _INTEGRATION_ID.match(integration_id):
        problems.add("id", "must be lowercase letters, digits and _ . -")
        integration_id = "?"
    name = data.get("name")
    if not isinstance(name, str) or not name:
        problems.add("name", "must be a non-empty string")
        name = "?"
    mod_ids = _string_list(data.get("mod_ids", [integration_id]), "mod_ids", problems)
    minecraft = _string_list(data.get("minecraft", []), "minecraft", problems, allow_empty=True)

    raw_types = data.get("recipe_types")
    types: dict[str, RecipeTypeSpec] = {}
    if not isinstance(raw_types, dict) or not raw_types:
        problems.add("recipe_types", "must be a non-empty object")
    else:
        for type_id, raw in raw_types.items():
            spec = _parse_type(str(type_id), raw, problems)
            if spec is not None:
                types[spec.type_id] = spec
    return Integration(integration_id, name, mod_ids, minecraft, types)


def _parse_type(type_id: str, raw: Any, problems: _Problems) -> RecipeTypeSpec | None:
    where = f"recipe_types.{type_id}"
    if not _RESOURCE_ID.match(type_id):
        problems.add(where, "the type ID must look like namespace:name")
    if not isinstance(raw, dict):
        problems.add(where, "must be an object")
        return None
    _reject_unknown(raw, _TYPE_KEYS, where, problems)
    label = raw.get("label")
    if not isinstance(label, str) or not label:
        problems.add(where, "label must be a non-empty string")
        label = type_id
    notes = raw.get("notes", "")
    if not isinstance(notes, str):
        problems.add(where, "notes must be a string")
        notes = ""

    fields: list[FieldSpec] = []
    raw_fields = raw.get("fields")
    if not isinstance(raw_fields, list) or not raw_fields:
        problems.add(where, "fields must be a non-empty list")
    else:
        seen: set[str] = set()
        for index, raw_field in enumerate(raw_fields):
            spec = _parse_field(raw_field, f"{where}.fields[{index}]", problems)
            if spec is None:
                continue
            if spec.path in seen:
                problems.add(where, f"field {spec.path!r} is listed twice")
            seen.add(spec.path)
            fields.append(spec)
        _check_references(fields, where, problems)
    return RecipeTypeSpec(type_id, label, tuple(fields), notes)


def _parse_field(raw: Any, where: str, problems: _Problems) -> FieldSpec | None:
    if not isinstance(raw, dict):
        problems.add(where, "must be an object")
        return None
    _reject_unknown(raw, _FIELD_KEYS, where, problems)
    path = raw.get("path")
    if not isinstance(path, str) or not path:
        problems.add(where, "path must be a non-empty string")
        return None
    where = f"{where} ({path})"
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in KINDS:
        problems.add(where, f"kind must be one of {', '.join(sorted(KINDS))}")
        return None

    roles = ROLES_BY_KIND[kind]
    role = raw.get("role", roles[0] if len(roles) == 1 else None)
    if role not in roles:
        problems.add(where, f"role of a {kind} field must be one of {', '.join(roles)}")
        role = roles[0]
    for key, kinds in _ONLY_FOR_KINDS.items():
        if key in raw and kind not in kinds:
            problems.add(where, f"{key} is not used by a {kind} field")

    label = raw.get("label", path)
    notes = raw.get("notes", "")
    required = raw.get("required", False)
    if not isinstance(label, str) or not isinstance(notes, str) or not isinstance(required, bool):
        problems.add(where, "label and notes must be strings, required must be true or false")
        label, notes, required = path, "", False

    accepts = _string_list(
        raw.get("accepts"),
        f"{where}.accepts",
        problems,
        required=kind in STACK_KINDS,
        allowed=ID_KEYS,
    )
    values = _string_list(raw.get("values"), f"{where}.values", problems, required=kind == "enum")
    step_types = _string_list(
        raw.get("step_types"), f"{where}.step_types", problems, required=kind == "steps"
    )
    for step_type in step_types:
        if not _RESOURCE_ID.match(step_type):
            problems.add(where, f"step type {step_type!r} must look like namespace:name")

    key_field = raw.get("key_field")
    if kind == "pattern" and not isinstance(key_field, str):
        problems.add(where, "a pattern needs key_field: the field that holds its symbols")
        key_field = None

    chance = raw.get("chance")
    if chance is not None and chance not in ("probability", "weight"):
        problems.add(where, "chance must be probability or weight")
        chance = None

    return FieldSpec(
        path=path,
        kind=kind,
        role=str(role),
        label=label,
        required=required,
        accepts=accepts,
        chance=chance,
        minimum=_number(raw.get("min"), f"{where}.min", problems),
        maximum=_number(raw.get("max"), f"{where}.max", problems),
        values=values,
        key_field=key_field if isinstance(key_field, str) else None,
        step_types=step_types,
        notes=notes,
    )


def _check_references(fields: list[FieldSpec], where: str, problems: _Problems) -> None:
    by_path = {spec.path: spec for spec in fields}
    for spec in fields:
        if spec.kind != "pattern" or spec.key_field is None:
            continue
        target = by_path.get(spec.key_field)
        if target is None or target.kind != "keyed_stacks":
            problems.add(
                where, f"{spec.path}: key_field {spec.key_field!r} must be a keyed_stacks field"
            )


def _reject_unknown(
    data: dict[Any, Any], allowed: frozenset[str], where: str, p: _Problems
) -> None:
    for key in data:
        if key not in allowed:
            p.add(where, f"unknown key {key!r} (allowed: {', '.join(sorted(allowed))})")


def _string_list(
    value: Any,
    where: str,
    problems: _Problems,
    *,
    required: bool = False,
    allow_empty: bool = False,
    allowed: tuple[str, ...] | None = None,
) -> tuple[str, ...]:
    if value is None:
        if required:
            problems.add(where, "is required")
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        problems.add(where, "must be a list of strings")
        return ()
    if not value and not allow_empty:
        problems.add(where, "must not be empty")
    if allowed is not None:
        unknown = [item for item in value if item not in allowed]
        if unknown:
            problems.add(where, f"unknown values {unknown}; allowed: {', '.join(allowed)}")
    return tuple(value)


def _number(value: Any, where: str, problems: _Problems) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        problems.add(where, "must be a number")
        return None
    return value
