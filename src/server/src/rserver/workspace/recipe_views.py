"""What a client shows: the recipes around an item, and one recipe with its fields."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rserver.integrations.check import Issue, absent_outputs, check_recipe, is_condition_key
from rserver.integrations.model import FieldSpec, Integration, RecipeTypeSpec
from rserver.integrations.tag_check import TagChecker
from rserver.recipes.datapack_state import is_disabled
from rserver.recipes.search import Mention, SearchHit, find_mentions, recipe_type, unwrap
from rserver.workspace.effective import EffectiveRecipe, effective_recipes
from rserver.workspace.project import Project
from rserver.workspace.queries import installed_namespaces


@dataclass(frozen=True, slots=True)
class ItemUses:
    item: str
    tags: tuple[str, ...]  # item tags that hold it
    hits: list[tuple[SearchHit, tuple[bool, ...]]]  # per mention: was it found through a tag
    recipes: dict[str, EffectiveRecipe]  # by recipe ID, for the hits


def find_item_uses(
    project: Project, item: str, *, role: str = "any", only_type: str | None = None
) -> ItemUses:
    """Recipes in effect that name the item, or a tag holding it. ``#tag`` searches for a tag."""
    is_tag = item.startswith("#")
    wanted = item.removeprefix("#").lower()
    if ":" not in wanted:
        wanted = f"minecraft:{wanted}"
    tags: tuple[str, ...] = ()
    if not is_tag:
        index = project.tag_index
        tags = tuple(
            tag_id
            for tag_id in index.tag_ids("items")
            if (resolved := index.resolve("items", tag_id)) and wanted in resolved.values
        )

    hits: list[tuple[SearchHit, tuple[bool, ...]]] = []
    recipes: dict[str, EffectiveRecipe] = {}
    for recipe in effective_recipes(project):
        if not isinstance(recipe.data, dict):
            continue
        kind = recipe_type(recipe.data)
        if only_type is not None and kind != only_type:
            continue
        found: list[tuple[Mention, bool]] = []
        for needle, through_tag in ((wanted, False), *((tag, True) for tag in tags)):
            for mention in find_mentions(
                recipe.data, needle, exact=True, integrations=project.registry
            ):
                names_a_tag = mention.path.rsplit(".", 1)[-1] == "tag"
                if names_a_tag == (is_tag or through_tag):
                    found.append((mention, through_tag))
        if role != "any":
            found = [row for row in found if row[0].role == role]
        if found:
            mentions = tuple(mention for mention, _ in found)
            hit = SearchHit(recipe.recipe_id, kind, recipe.source, mentions)
            hits.append((hit, tuple(through for _, through in found)))
            recipes[recipe.recipe_id] = recipe
    return ItemUses(wanted, tags, hits, recipes)


@dataclass(frozen=True, slots=True)
class PartView:
    recipe_type: str | None
    integration: Integration | None
    spec: RecipeTypeSpec | None
    conditions: dict[str, Any]
    fields: list[tuple[FieldSpec, Any]]
    undescribed: dict[str, Any]
    issues: list[Issue]
    missing_mods: list[str]


@dataclass(frozen=True, slots=True)
class VersionView:
    source: str
    effective: bool
    error: str | None
    disabled: bool
    raw: Any
    parts: list[PartView]


def view_recipe(project: Project, recipe_id: str) -> list[VersionView]:
    """Every source that defines the recipe. Empty when nothing does."""
    sources = project.read_recipe(recipe_id)
    # Sources come in load order, mods first: the last datapack wins, else the first mod.
    packs = [i for i, source in enumerate(sources) if source.label.startswith("pack ")]
    winner = packs[-1] if packs else 0
    views: list[VersionView] = []
    for number, source in enumerate(sources):
        data = source.data
        parts: list[PartView] = []
        disabled = isinstance(data, dict) and is_disabled(data)
        if isinstance(data, dict) and not disabled:
            parts = [_view_part(project, data, recipe) for recipe in unwrap(data)]
        views.append(
            VersionView(source.label, number == winner, source.error, disabled, data, parts)
        )
    return views


def _view_part(project: Project, data: dict[str, Any], recipe: dict[str, Any]) -> PartView:
    kind = recipe.get("type")
    spec = project.registry.spec_for(kind)
    conditions = {
        key: value
        for holder in (data, recipe)
        for key, value in holder.items()
        if is_condition_key(key)
    }
    rest = {k: v for k, v in recipe.items() if k != "type" and not is_condition_key(k)}
    if spec is None:
        return PartView(kind, None, None, conditions, [], rest, [], [])

    catalog = project.catalog()
    issues = check_recipe(spec, recipe, project.registry, catalog, TagChecker(project.tag_index))
    missing = absent_outputs(spec, recipe, installed_namespaces(project, catalog))
    conditional = recipe is not data or bool(conditions)
    # The same rule as in "check": tags are not judged when the recipe may not load at all.
    if conditional or missing:
        issues = [issue for issue in issues if issue.kind != "bad_tag"]
    fields = [(f, rest.pop(f.path)) for f in spec.fields if f.path in rest]
    return PartView(
        kind,
        project.registry.integration_for(kind),
        spec,
        conditions,
        fields,
        rest,
        issues,
        [] if conditional else missing,
    )
