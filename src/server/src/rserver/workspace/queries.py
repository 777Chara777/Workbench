"""Read-only operations on a Project. They return data and never print."""

from __future__ import annotations

import dataclasses
from collections import Counter
from dataclasses import dataclass
from typing import Any, Literal

from rserver.integrations.check import CheckReport, check_recipe, check_recipes
from rserver.recipes.datapack_state import is_disabled
from rserver.recipes.search import SearchHit, recipe_type, search_recipe, unwrap
from rserver.sources.assets import ItemCatalog
from rserver.workspace.overlay import Disabled
from rserver.workspace.project import PackSession, Project

RecipeStatus = Literal["clean", "issues", "undescribed", "disabled"]


@dataclass(frozen=True, slots=True)
class RecipeEntry:
    """A line of the recipe list: what a recipe is, where it comes from and how it checks out."""

    recipe_id: str
    source: str  # the JAR path, or "pack <name>"
    recipe_type: str | None
    status: RecipeStatus
    issue_count: int


def search_recipes(
    project: Project,
    query: str,
    *,
    exact: bool = False,
    role: str = "any",
    recipe_type: str | None = None,
    namespace: str | None = None,
) -> list[SearchHit]:
    """Recipes that mention an item, fluid or tag, sorted by recipe ID."""
    hits: list[SearchHit] = []
    for item in project.iter_recipes(namespace):
        hit = search_recipe(
            item.recipe_id,
            item.source,
            item.data,
            query,
            exact=exact,
            role=role,
            integrations=project.registry,
        )
        if hit is not None and (recipe_type is None or hit.recipe_type == recipe_type):
            hits.append(hit)
    hits.sort(key=lambda hit: (hit.recipe_id, hit.source))
    return hits


def build_recipe_index(project: Project) -> list[RecipeEntry]:
    """Every recipe of the mods and datapacks, with its type and whether it fits its description."""
    entries: list[RecipeEntry] = []
    for item in project.iter_recipes():
        entries.append(_entry_for(project, item.recipe_id, item.source, item.data))
    entries.sort(key=lambda entry: (entry.recipe_id, entry.source))
    return entries


def _entry_for(project: Project, recipe_id: str, source: str, data: Any) -> RecipeEntry:
    if not isinstance(data, dict):
        return RecipeEntry(recipe_id, source, None, "issues", 1)
    if is_disabled(data):
        return RecipeEntry(recipe_id, source, None, "disabled", 0)
    kind = recipe_type(data)
    issues = 0
    described = False
    for recipe in unwrap(data):
        spec = project.registry.spec_for(recipe.get("type"))
        if spec is not None:
            described = True
            issues += len(check_recipe(spec, recipe, project.registry))
    if not described:
        return RecipeEntry(recipe_id, source, kind, "undescribed", 0)
    return RecipeEntry(recipe_id, source, kind, "issues" if issues else "clean", issues)


@dataclass
class CheckOutcome:
    report: CheckReport
    catalog: ItemCatalog | None
    warnings: list[str]


def check_project(
    project: Project,
    *,
    only_type: str | None = None,
    use_assets: bool = True,
    skip_namespaces: tuple[str, ...] = (),
) -> CheckOutcome:
    """Check every recipe against the descriptions, and item IDs against the mod assets."""
    warnings: list[str] = []
    version = project.minecraft_version
    for integration in project.registry.integrations:
        if integration.minecraft and version not in integration.minecraft:
            checked = ", ".join(integration.minecraft)
            warnings.append(
                f"{integration.name} was checked against Minecraft {checked}, "
                f"this server runs {version or 'an unknown version'}"
            )

    catalog = project.catalog() if use_assets else None
    if catalog is not None and skip_namespaces:
        catalog = dataclasses.replace(
            catalog, namespaces=catalog.namespaces - frozenset(skip_namespaces)
        )
    if catalog is not None:
        warnings.extend(f"{w.path}: {w.message}" for w in catalog.warnings)

    effective = project.iter_recipes(include_shadowed=False)
    items = ((r.recipe_id, r.source, r.data) for r in effective)
    report = check_recipes(items, project.registry, only_type, catalog)
    return CheckOutcome(report, catalog, warnings)


@dataclass(frozen=True, slots=True)
class Sample:
    recipe_type: str
    recipe_id: str
    data: Any


def collect_samples(project: Project, per_type: int = 2) -> list[Sample]:
    """A few recipes of every type found in the mods, to study or to keep as test data."""
    taken: Counter[str] = Counter()
    samples: list[Sample] = []
    for item in project.iter_recipes(packs=False):
        kind = (recipe_type(item.data) if isinstance(item.data, dict) else None) or "no_type"
        if taken[kind] >= per_type:
            continue
        taken[kind] += 1
        samples.append(Sample(kind, item.recipe_id, item.data))
    return samples


@dataclass(frozen=True, slots=True)
class PackListing:
    name: str
    rows: tuple[tuple[str, str], ...]
    problems: tuple[str, ...]


def list_pack(project: Project, name: str) -> PackListing:
    """What a datapack disables and what it replaces."""
    session: PackSession = project.open_pack(name, must_exist=True)
    rows = sorted(
        (
            ("disabled" if isinstance(entry, Disabled) else "custom", key.id)
            for key, entry in session.overlay.entries.items()
        ),
        key=lambda row: row[1],
    )
    return PackListing(name, tuple(rows), tuple(session.problems))
