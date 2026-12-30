"""Check raw recipes against an integration.

Used to verify a description on real data: it reports what the integration does not know
about ("undeclared") and what does not fit it ("invalid"). Messages never contain the offending
value, so equal problems in different recipes can be counted together.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from rserver.integrations.model import ID_KEYS, FieldSpec, RecipeTypeSpec
from rserver.integrations.registry import IntegrationRegistry
from rserver.integrations.tag_check import TAG_KEYS, TagChecker
from rserver.progress import track
from rserver.recipes.datapack_state import is_disabled
from rserver.recipes.search import unwrap
from rserver.sources.assets import ItemCatalog

IssueKind = Literal["invalid", "undeclared", "unknown_id", "bad_tag"]

# The namespace is optional: Minecraft reads "stick" as "minecraft:stick".
_RESOURCE_ID = re.compile(r"^([a-z0-9_.-]+:)?[a-z0-9_./-]+$")
# Ingredients made by a loader API, e.g. {"fabric:type": "fabric:difference", ...}.
_CUSTOM_TYPE_KEYS = ("fabric:type", "forge:type", "neoforge:type")


@dataclass(frozen=True, slots=True)
class Issue:
    kind: IssueKind
    path: str  # e.g. "results.1.chance"
    message: str
    detail: str = ""  # the offending value, for examples
    folder: str = ""  # of a bad tag: "items" or "fluids"


def is_condition_key(key: str) -> bool:
    """Load conditions belong to the mod loader, not to the recipe format of a mod."""
    return "conditions" in key.lower()


def check_recipe(
    spec: RecipeTypeSpec,
    data: dict[str, Any],
    registry: IntegrationRegistry,
    catalog: ItemCatalog | None = None,
    tags: TagChecker | None = None,
) -> list[Issue]:
    """Problems in one recipe. With a ``catalog``, item IDs are checked against the mod assets."""
    issues: list[Issue] = []
    declared = {field_spec.path for field_spec in spec.fields}
    for key in data:
        if key != "type" and not is_condition_key(key) and key not in declared:
            issues.append(Issue("undeclared", key, "field is not described by the integration"))
    for field_spec in spec.fields:
        if field_spec.path in data:
            _check_value(field_spec, data[field_spec.path], data, registry, issues, catalog, tags)
        elif field_spec.required:
            issues.append(Issue("invalid", field_spec.path, "required field is missing"))
    return issues


def _check_value(
    spec: FieldSpec,
    value: Any,
    root: dict[str, Any],
    registry: IntegrationRegistry,
    issues: list[Issue],
    catalog: ItemCatalog | None,
    tags: TagChecker | None,
) -> None:
    path = spec.path
    match spec.kind:
        case "stacks":
            if not isinstance(value, list):
                issues.append(Issue("invalid", path, "must be a list", repr(value)))
                return
            _check_count(spec, len(value), issues)
            for index, entry in enumerate(value):
                _check_stack(spec, entry, f"{path}.{index}", issues, catalog, tags)
        case "stack":
            _check_stack(spec, value, path, issues, catalog, tags)
        case "item_id":
            _check_item_id(value, path, issues, catalog)
        case "keyed_stacks":
            if not isinstance(value, dict):
                issues.append(Issue("invalid", path, "must be an object", repr(value)))
                return
            for symbol, entry in value.items():
                if len(str(symbol)) != 1:
                    issues.append(Issue("invalid", path, "symbols must be one character", symbol))
                _check_stack(spec, entry, f"{path}.*", issues, catalog, tags)
        case "integer" | "number":
            _check_number(spec, value, path, issues, integer=spec.kind == "integer")
        case "boolean":
            if not isinstance(value, bool):
                issues.append(Issue("invalid", path, "must be true or false", repr(value)))
        case "object":
            if not isinstance(value, dict):
                issues.append(Issue("invalid", path, "must be an object", repr(value)))
        case "string":
            if not isinstance(value, str):
                issues.append(Issue("invalid", path, "must be a string", repr(value)))
        case "enum":
            if value not in spec.values:
                allowed = ", ".join(spec.values)
                issues.append(Issue("invalid", path, f"must be one of: {allowed}", repr(value)))
        case "pattern":
            _check_pattern(spec, value, root, issues)
        case "steps":
            _check_steps(spec, value, registry, issues, catalog, tags)


def _check_count(spec: FieldSpec, count: int, issues: list[Issue]) -> None:
    if spec.minimum is not None and count < spec.minimum:
        issues.append(Issue("invalid", spec.path, f"needs at least {spec.minimum:g} entries"))
    if spec.maximum is not None and count > spec.maximum:
        issues.append(Issue("invalid", spec.path, f"takes at most {spec.maximum:g} entries"))


def _check_stack(
    spec: FieldSpec,
    entry: Any,
    path: str,
    issues: list[Issue],
    catalog: ItemCatalog | None = None,
    tags: TagChecker | None = None,
    *,
    alternatives_ok: bool = True,
) -> None:
    # An input may be a list of alternatives: [{"item": "a"}, {"tag": "b"}].
    if isinstance(entry, list) and spec.role == "input" and alternatives_ok:
        if not entry:
            issues.append(Issue("invalid", path, "a list of alternatives cannot be empty"))
        tag_issues: list[Issue] = []
        usable = False
        for index, alternative in enumerate(entry):
            found: list[Issue] = []
            _check_stack(
                spec,
                alternative,
                f"{path}.{index}",
                found,
                catalog,
                tags,
                alternatives_ok=False,
            )
            bad = [issue for issue in found if issue.kind == "bad_tag"]
            usable = usable or not bad
            tag_issues.extend(bad)
            issues.extend(issue for issue in found if issue.kind != "bad_tag")
        # One usable alternative is enough: mods often list tags of several loaders.
        if not usable:
            issues.extend(tag_issues)
        return
    if not isinstance(entry, dict):
        issues.append(Issue("invalid", path, "must be an object", repr(entry)))
        return
    if any(key in entry for key in _CUSTOM_TYPE_KEYS):
        # Made by a loader API: not looked into, written back as it is.
        if spec.role != "input":
            issues.append(Issue("invalid", path, "a custom ingredient is only valid as an input"))
        return
    id_keys = [key for key in ID_KEYS if key in entry]
    loader_type = entry.get("type")
    custom = isinstance(loader_type, str) and (
        loader_type.startswith("neoforge:") or loader_type == "farmersdelight:item_ability"
    )
    if custom and not id_keys:
        if spec.role != "input":
            issues.append(Issue("invalid", path, "a custom ingredient is only valid as an input"))
        return  # left as it is
    # Farmer's Delight on 1.21 wraps the stack of a result: {"item": {"id": ...}, "chance": 0.5}
    if spec.role == "output" and "id" in spec.accepts and isinstance(entry.get("item"), dict):
        _check_stack(spec, entry["item"], f"{path}.item", issues, catalog, tags)
        for key, value in entry.items():
            if key == "chance":
                _check_chance(spec, value, f"{path}.{key}", issues)
            elif key != "item":
                issues.append(Issue("undeclared", f"{path}.{key}", "field is not described"))
        return
    if len(id_keys) != 1:
        issues.append(
            Issue("invalid", path, "needs exactly one of item, tag, fluid, fluidTag", str(id_keys))
        )
    else:
        id_key = id_keys[0]
        if id_key not in spec.accepts:
            allowed = ", ".join(spec.accepts)
            issues.append(Issue("invalid", path, f"{id_key} is not accepted here ({allowed})"))
        if not isinstance(entry[id_key], str) or not _RESOURCE_ID.match(entry[id_key]):
            issues.append(
                Issue("invalid", f"{path}.{id_key}", "is not a valid ID", repr(entry[id_key]))
            )
        # Only items can be looked up: tags and fluids have no assets, and a namespace the
        # catalog does not cover (vanilla, mods without assets) is never reported.
        # 1.21 writes "id" for items and, with an amount, for fluids.
        names_an_item = id_key == "item" or (id_key == "id" and "amount" not in entry)
        if (
            names_an_item
            and catalog is not None
            and isinstance(entry[id_key], str)
            and catalog.is_unknown(entry[id_key])
        ):
            issues.append(
                Issue(
                    "unknown_id",
                    f"{path}.{id_key}",
                    "no mod assets define this item (a typo?)",
                    entry[id_key],
                )
            )
        folder = TAG_KEYS.get(id_key)
        # NeoForge names a fluid tag "tag" too; an amount tells it from an item tag.
        if id_key == "tag" and ("amount" in entry or entry.get("type") == "neoforge:tag"):
            folder = "fluids"
        tag_id = entry[id_key]
        if (
            folder is not None
            and tags is not None
            and spec.role == "input"
            and isinstance(tag_id, str)
            and _RESOURCE_ID.match(tag_id)
        ):
            problem = tags.problem(folder, tag_id)
            if problem:
                where = f"{path}.{id_key}"
                issues.append(Issue("bad_tag", where, problem, f"#{tag_id}", folder))
        if id_key in ("fluid", "fluidTag") and "amount" not in entry:
            issues.append(Issue("invalid", path, "a fluid needs an amount"))

    id_key_is_1_21 = "id" in id_keys
    for key, value in entry.items():
        if key in ID_KEYS:
            continue
        sub_path = f"{path}.{key}"
        if key in ("count", "amount"):
            _check_whole(value, sub_path, issues)
        elif key == "chance":
            _check_chance(spec, value, sub_path, issues)
        elif key == "components" and id_key_is_1_21:
            if not isinstance(value, dict):
                issues.append(Issue("invalid", sub_path, "must be an object"))
        elif key == "nbt":
            if not isinstance(value, dict | str):
                issues.append(Issue("invalid", sub_path, "must be an object or a string"))
        elif key == "type":  # a marker some mods put on an ingredient, e.g. a tool kind
            if not isinstance(value, str):
                issues.append(Issue("invalid", sub_path, "must be a string"))
        else:
            issues.append(
                Issue("undeclared", sub_path, "field is not described by the integration")
            )


def _check_item_id(value: Any, path: str, issues: list[Issue], catalog: ItemCatalog | None) -> None:
    if not isinstance(value, str) or not _RESOURCE_ID.match(value):
        issues.append(Issue("invalid", path, "is not a valid ID", repr(value)))
    elif catalog is not None and catalog.is_unknown(value):
        issues.append(Issue("unknown_id", path, "no mod assets define this item (a typo?)", value))


def _check_whole(value: Any, path: str, issues: list[Issue]) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        issues.append(Issue("invalid", path, "must be a whole number, at least 1", repr(value)))


def _check_chance(spec: FieldSpec, value: Any, path: str, issues: list[Issue]) -> None:
    if spec.chance is None:
        issues.append(Issue("invalid", path, "chance is not used here", repr(value)))
    elif isinstance(value, bool) or not isinstance(value, int | float):
        issues.append(Issue("invalid", path, "must be a number", repr(value)))
    elif spec.chance == "probability" and not 0 <= value <= 1:
        issues.append(Issue("invalid", path, "a probability must be between 0 and 1", repr(value)))
    elif spec.chance == "weight" and value < 0:
        issues.append(Issue("invalid", path, "a weight cannot be negative", repr(value)))


def _check_number(
    spec: FieldSpec, value: Any, path: str, issues: list[Issue], *, integer: bool
) -> None:
    expected = int if integer else (int, float)
    if isinstance(value, bool) or not isinstance(value, expected):
        what = "a whole number" if integer else "a number"
        issues.append(Issue("invalid", path, f"must be {what}", repr(value)))
        return
    if spec.minimum is not None and value < spec.minimum:
        issues.append(Issue("invalid", path, f"must be at least {spec.minimum:g}", repr(value)))
    if spec.maximum is not None and value > spec.maximum:
        issues.append(Issue("invalid", path, f"must be at most {spec.maximum:g}", repr(value)))


def _check_pattern(spec: FieldSpec, rows: Any, root: dict[str, Any], issues: list[Issue]) -> None:
    path = spec.path
    if not isinstance(rows, list) or not rows or not all(isinstance(row, str) for row in rows):
        issues.append(Issue("invalid", path, "must be a list of strings"))
        return
    widths = {len(row) for row in rows}
    if len(widths) != 1:
        issues.append(Issue("invalid", path, "all rows must have the same width"))
    if spec.maximum is not None and (len(rows) > spec.maximum or max(widths) > spec.maximum):
        issues.append(Issue("invalid", path, f"is larger than {spec.maximum:g}x{spec.maximum:g}"))
    symbols = root.get(spec.key_field) if spec.key_field else None
    if isinstance(symbols, dict):
        missing = set("".join(rows)) - {" "} - set(symbols)
        if missing:
            issues.append(
                Issue(
                    "invalid", path, "uses symbols missing from the key", "".join(sorted(missing))
                )
            )


def _check_steps(
    spec: FieldSpec,
    value: Any,
    registry: IntegrationRegistry,
    issues: list[Issue],
    catalog: ItemCatalog | None,
    tags: TagChecker | None,
) -> None:
    if not isinstance(value, list):
        issues.append(Issue("invalid", spec.path, "must be a list", repr(value)))
        return
    _check_count(spec, len(value), issues)
    for index, step in enumerate(value):
        step_path = f"{spec.path}.{index}"
        if not isinstance(step, dict):
            issues.append(Issue("invalid", step_path, "must be an object", repr(step)))
            continue
        step_type = step.get("type")
        if step_type not in spec.step_types:
            issues.append(
                Issue(
                    "invalid", f"{step_path}.type", "step type is not allowed here", str(step_type)
                )
            )
        step_spec = registry.spec_for(step_type)
        if step_spec is None:
            issues.append(
                Issue("undeclared", step_path, "step type has no description", str(step_type))
            )
            continue
        for issue in check_recipe(step_spec, step, registry, catalog, tags):
            issues.append(
                Issue(issue.kind, f"{step_path}.{issue.path}", issue.message, issue.detail)
            )


@dataclass(frozen=True, slots=True)
class ItemUse:
    """One place where a recipe names an item that no mod assets define."""

    recipe_id: str
    source: str  # the JAR path, or "pack <name>"
    path: str  # exactly where, e.g. "results.3.item"
    item_id: str
    wrapped: bool  # inside a conditional wrapper: the path is relative to the inner recipe


@dataclass(frozen=True, slots=True)
class BadTag:
    folder: str  # "items" or "fluids"
    tag_id: str
    reason: str


@dataclass
class ProblemGroup:
    count: int = 0
    examples: list[tuple[str, str]] = field(default_factory=list)  # (recipe ID, detail)


@dataclass
class TypeStats:
    total: int = 0
    clean: int = 0
    groups: dict[tuple[str, str, str], ProblemGroup] = field(default_factory=dict)


@dataclass
class CheckReport:
    described: dict[str, TypeStats] = field(default_factory=dict)
    undescribed: Counter[str] = field(default_factory=Counter)
    unreadable: int = 0
    disabled: int = 0  # files that only switch a recipe off
    unknown_ids: dict[str, list[str]] = field(default_factory=dict)  # item ID -> recipe IDs
    uses: list[ItemUse] = field(default_factory=list)  # where each unknown item is written
    bad_tags: dict[BadTag, list[str]] = field(default_factory=dict)  # tag -> recipe IDs
    guarded: int = 0  # recipes with load conditions whose tag problems are not reported
    # namespace of a missing mod -> (recipe ID, source) of the recipes that make its items
    absent: dict[str, list[tuple[str, str]]] = field(default_factory=dict)


def check_recipes(
    items: Iterable[tuple[str, str, Any]],
    registry: IntegrationRegistry,
    only_type: str | None = None,
    catalog: ItemCatalog | None = None,
    tags: TagChecker | None = None,
    installed: frozenset[str] | None = None,
) -> CheckReport:
    """``items`` are (recipe ID, source, JSON). Problems are grouped by where they occur."""
    report = CheckReport()
    for recipe_id, source, data in track(items, "Checking recipes", every=250):
        if not isinstance(data, dict):
            report.unreadable += 1
            continue
        if is_disabled(data):  # {} or a lone fabric:false: nothing to describe
            if only_type is None:
                report.disabled += 1
            continue
        for recipe in unwrap(data):
            raw_type = recipe.get("type")
            recipe_type = raw_type if isinstance(raw_type, str) else None
            if only_type is not None and recipe_type != only_type:
                continue
            spec = registry.spec_for(recipe_type)
            if spec is None:
                report.undescribed[recipe_type or "<no type>"] += 1
                continue
            issues = check_recipe(spec, recipe, registry, catalog, tags)
            conditional = recipe is not data or any(is_condition_key(key) for key in recipe)
            missing = absent_outputs(spec, recipe, installed)
            if missing and not conditional:
                for namespace in missing:
                    report.absent.setdefault(namespace, []).append((recipe_id, source))
                # The recipe is useless as a whole, so what its tags hold does not matter.
                issues = [issue for issue in issues if issue.kind != "bad_tag"]
            if conditional and any(issue.kind == "bad_tag" for issue in issues):
                # Conditions are not evaluated: the game may not load this recipe at all.
                report.guarded += 1
                issues = [issue for issue in issues if issue.kind != "bad_tag"]
            _record(report, spec, recipe_id, issues, source, wrapped=recipe is not data)
    return report


def absent_outputs(
    spec: RecipeTypeSpec, recipe: dict[str, Any], installed: frozenset[str] | None
) -> list[str]:
    """Namespaces of results that no installed mod provides."""
    if installed is None:
        return []
    found: set[str] = set()
    for field_spec in spec.fields:
        if field_spec.role != "output" or field_spec.path not in recipe:
            continue
        value = recipe[field_spec.path]
        for entry in value if isinstance(value, list) else [value]:
            item_id = entry.get("item") if isinstance(entry, dict) else entry
            if isinstance(item_id, str) and ":" in item_id:
                namespace = item_id.partition(":")[0]
                if namespace not in installed:
                    found.add(namespace)
    return sorted(found)


def _record(
    report: CheckReport,
    spec: RecipeTypeSpec,
    recipe_id: str,
    issues: list[Issue],
    source: str,
    *,
    wrapped: bool,
) -> None:
    stats = report.described.setdefault(spec.type_id, TypeStats())
    stats.total += 1
    if not issues:
        stats.clean += 1
        return
    counted: set[tuple[str, str, str]] = set()
    for issue in issues:
        if issue.kind == "unknown_id":
            recipes = report.unknown_ids.setdefault(issue.detail, [])
            if recipe_id not in recipes:
                recipes.append(recipe_id)
            report.uses.append(ItemUse(recipe_id, source, issue.path, issue.detail, wrapped))
        if issue.kind == "bad_tag":
            bad = BadTag(issue.folder, issue.detail.removeprefix("#"), issue.message)
            users = report.bad_tags.setdefault(bad, [])
            if recipe_id not in users:
                users.append(recipe_id)
        key = (issue.kind, _normalize(issue.path), issue.message)
        if key in counted:
            continue  # one recipe counts once per problem
        counted.add(key)
        group = stats.groups.setdefault(key, ProblemGroup())
        group.count += 1
        if len(group.examples) < 2:
            group.examples.append((recipe_id, issue.detail))


def _normalize(path: str) -> str:
    """results.2.chance -> results.*.chance"""
    return re.sub(r"\.\d+(?=\.|$)", ".*", path)
