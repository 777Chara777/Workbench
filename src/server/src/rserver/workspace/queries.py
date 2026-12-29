"""Read-only operations on a Project. They return data and never print."""

from __future__ import annotations

import dataclasses
from collections import Counter
from dataclasses import dataclass
from typing import Any, Literal

from rserver.integrations.check import CheckReport, check_recipe, check_recipes
from rserver.integrations.tag_check import TagChecker
from rserver.progress import track
from rserver.recipes.datapack_state import is_disabled
from rserver.recipes.search import SearchHit, recipe_type, search_recipe, unwrap
from rserver.sources.assets import ItemCatalog
from rserver.sources.suggest import suggest_ids
from rserver.sources.tags import ResolvedTag, canonical_folder
from rserver.workspace.effective import Change, effective_recipes, result_item
from rserver.workspace.overlay import Disabled, OverlayEntry, ResourceKey
from rserver.workspace.project import PackSession, Project, read_known_items

RecipeStatus = Literal["clean", "issues", "undescribed", "disabled"]


@dataclass(frozen=True, slots=True)
class RecipeEntry:
    """A line of the recipe list: what a recipe is, where it comes from and how it checks out."""

    recipe_id: str
    source: str  # the JAR path, or "pack <name>"
    recipe_type: str | None
    status: RecipeStatus
    issue_count: int
    change: Change = "none"
    mod_source: str | None = None
    packs: tuple[str, ...] = ()
    result: str | None = None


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
    """Every recipe once, as the game is expected to see it, and how it checks out."""
    entries: list[RecipeEntry] = []
    for recipe in track(effective_recipes(project), "Indexing recipes", every=250):
        entry = _entry_for(project, recipe.recipe_id, recipe.source, recipe.data)
        kind = entry.recipe_type
        if recipe.change == "disabled" and isinstance(recipe.mod_data, dict):
            kind = recipe_type(recipe.mod_data)  # still say what was switched off
        entries.append(
            dataclasses.replace(
                entry,
                recipe_type=kind,
                change=recipe.change,
                mod_source=recipe.mod_source,
                packs=recipe.packs,
                result=result_item(recipe.data) or result_item(recipe.mod_data),
            )
        )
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


def installed_namespaces(
    project: Project, catalog: ItemCatalog, extra: tuple[str, ...] = ()
) -> frozenset[str]:
    """Namespaces that something on the server provides, as far as it can be seen."""
    return frozenset(
        {"minecraft", *extra}
        | {item_id.partition(":")[0] for item_id in catalog.items}
        | {mod.mod_id for mod in project.scan.mods if mod.mod_id}
        | read_known_items(project.known_items_file)[1]
    )


@dataclass
class CheckOutcome:
    report: CheckReport
    catalog: ItemCatalog | None  # None when item IDs were not checked
    warnings: list[str]  # things to tell the user before the report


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
        # For namespaces whose items have no assets (custom mods, KubeJS) the check is blind.
        catalog = dataclasses.replace(
            catalog, namespaces=catalog.namespaces - frozenset(skip_namespaces)
        )
    if catalog is not None:
        warnings.extend(f"{w.path}: {w.message}" for w in catalog.warnings)

    # A mod's recipe that a datapack overrides never takes effect, so it is not checked.
    effective = project.iter_recipes(include_shadowed=False)
    items = ((r.recipe_id, r.source, r.data) for r in effective)
    tags = TagChecker(project.tag_index)
    installed = None
    if catalog is not None:
        installed = installed_namespaces(project, catalog, skip_namespaces)
    report = check_recipes(items, project.registry, only_type, catalog, tags, installed)
    warnings.extend(project.tag_index.warnings)
    return CheckOutcome(report, catalog, warnings)


@dataclass(frozen=True, slots=True)
class Sample:
    recipe_type: str  # "no_type" when the recipe has none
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
    rows: tuple[tuple[str, str], ...]  # (label, ID); label is "disabled", "custom" or "tag"
    problems: tuple[str, ...]


def _pack_row(key: ResourceKey, entry: OverlayEntry) -> tuple[str, str]:
    if key.kind == "tag":
        return "tag", f"#{key.id} ({key.folder})"
    return ("disabled" if isinstance(entry, Disabled) else "custom"), key.id


def list_pack(project: Project, name: str) -> PackListing:
    """What a datapack disables and what it replaces."""
    session: PackSession = project.open_pack(name, must_exist=True)
    rows = sorted(
        (_pack_row(key, entry) for key, entry in session.overlay.entries.items()),
        key=lambda row: row[1].removeprefix("#"),
    )
    return PackListing(name, tuple(rows), tuple(session.problems))


@dataclass(frozen=True, slots=True)
class TagSummary:
    folder: str
    tag_id: str
    files: int  # how many files define it
    values: int  # members after merging
    problems: int  # missing required references and cycles


def list_tags(
    project: Project,
    query: str | None = None,
    *,
    folder: str = "items",
    namespace: str | None = None,
    only_problems: bool = False,
) -> list[TagSummary]:
    """The tags of one kind, merged, filtered by part of the ID and by namespace."""
    index = project.tag_index
    folder = canonical_folder(folder)
    needle = query.lower() if query else None
    summaries: list[TagSummary] = []
    for tag_id in index.tag_ids(folder):
        if namespace is not None and tag_id.partition(":")[0] != namespace:
            continue
        if needle is not None and needle not in tag_id.lower():
            continue
        resolved = index.resolve(folder, tag_id)
        if resolved is None:
            continue
        problems = len(resolved.missing) + len(resolved.cycles) + len(resolved.broken)
        if only_problems and not problems:
            continue
        summaries.append(
            TagSummary(folder, tag_id, len(resolved.files), len(resolved.values), problems)
        )
    return summaries


def show_tag(project: Project, tag_id: str, *, folder: str = "items") -> ResolvedTag | None:
    """One tag with all its files merged, or None when no file defines it."""
    return project.tag_index.resolve(canonical_folder(folder), tag_id.removeprefix("#"))


def similar_tags(project: Project, tag_id: str, *, folder: str = "items") -> list[str]:
    """Tag IDs that look like ``tag_id``: for a hint when it does not exist."""
    ids = project.tag_index.tag_ids(canonical_folder(folder))
    return [hint.item_id for hint in suggest_ids(ids, tag_id.removeprefix("#"))]
