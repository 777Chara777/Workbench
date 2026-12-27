"""Operations that change datapacks: disable, restore, edit and fix recipes.

Like the rest of the service layer they never print. They return what happened, and the caller
decides how to show it. Problems the user can fix are raised as ProjectError.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rserver.integrations.check import CheckReport, Issue, check_recipe
from rserver.integrations.fixes import FixPlan, plan_fixes
from rserver.integrations.model import RecipeTypeSpec
from rserver.integrations.registry import IntegrationRegistry
from rserver.recipes.editing import EditError, apply_edits, json_diff, parse_path
from rserver.recipes.lookup import find_jar_recipes, read_jar_recipe
from rserver.sources.assets import ItemCatalog
from rserver.sources.suggest import Suggestion, suggest_items
from rserver.versions import VersionProfile
from rserver.workspace.export import disable_style_for, export_overlay
from rserver.workspace.names import is_resource_id
from rserver.workspace.overlay import Disabled, Override, ResourceKey
from rserver.workspace.project import PackSession, Project, ProjectError, pack_format_warning


@dataclass(frozen=True, slots=True)
class DisableResult:
    pack: str
    loader: str
    profile: VersionProfile
    changed: tuple[str, ...]
    already_disabled: tuple[str, ...]
    kept_custom: tuple[str, ...]
    not_found: tuple[str, ...]
    written: tuple[Path, ...]
    pack_format_warning: str | None
    problems: tuple[str, ...]


def _check_ids(*resource_ids: str) -> None:
    for resource_id in resource_ids:
        if not is_resource_id(resource_id):
            raise ProjectError(f"{resource_id!r} is not an ID like mod:name")


def disable_recipes(
    project: Project,
    pack_name: str,
    recipe_ids: list[str],
    *,
    force: bool = False,
    loader: str | None = None,
    dry_run: bool = False,
) -> DisableResult:
    _check_ids(*recipe_ids)
    session = project.open_pack(pack_name)
    profile = project.profile
    warning = pack_format_warning(session, profile)
    chosen_loader = loader or project.loader
    base_ids = project.base_ids

    changed: list[str] = []
    already: list[str] = []
    kept: list[str] = []
    missing: list[str] = []
    for recipe_id in recipe_ids:
        key = ResourceKey("recipe", recipe_id)
        current = session.overlay.entries.get(key)
        if isinstance(current, Disabled):
            already.append(recipe_id)
            continue
        if isinstance(current, Override) and not force:
            kept.append(recipe_id)
            continue
        assumed = recipe_id.startswith("minecraft:") and project.vanilla is None
        if recipe_id not in base_ids and not assumed:
            missing.append(recipe_id)
        session.overlay.set(key, Disabled())
        changed.append(recipe_id)

    written: tuple[Path, ...] = ()
    if changed and not dry_run:
        style = disable_style_for(chosen_loader)
        written = export_overlay(session.overlay, session.directory, profile, style).written
        project.refresh()
    return DisableResult(
        pack_name,
        chosen_loader,
        profile,
        tuple(changed),
        tuple(already),
        tuple(kept),
        tuple(missing),
        written,
        warning,
        tuple(session.problems),
    )


@dataclass(frozen=True, slots=True)
class RestoreResult:
    pack: str
    changed: tuple[str, ...]
    not_in_pack: tuple[str, ...]
    deleted: tuple[Path, ...]
    pack_format_warning: str | None
    problems: tuple[str, ...]


def restore_recipes(
    project: Project, pack_name: str, recipe_ids: list[str], *, dry_run: bool = False
) -> RestoreResult:
    """Bring recipes back: their files are removed from the datapack."""
    _check_ids(*recipe_ids)
    session = project.open_pack(pack_name, must_exist=True)
    profile = project.profile
    warning = pack_format_warning(session, profile)

    changed: list[str] = []
    not_in_pack: list[str] = []
    for recipe_id in recipe_ids:
        key = ResourceKey("recipe", recipe_id)
        if key not in session.overlay.entries:
            not_in_pack.append(recipe_id)
            continue
        session.overlay.set(key, None)
        changed.append(recipe_id)

    deleted: tuple[Path, ...] = ()
    if changed and not dry_run:
        deleted = export_overlay(
            session.overlay, session.directory, profile, "empty_object"
        ).deleted
        project.refresh()
    return RestoreResult(
        pack_name, tuple(changed), tuple(not_in_pack), deleted, warning, tuple(session.problems)
    )


@dataclass(frozen=True, slots=True)
class ItemWarning:
    """An item ID in an edited recipe that no mod assets define, with guesses of what was meant."""

    issue: Issue
    hints: tuple[Suggestion, ...]


@dataclass(frozen=True, slots=True)
class EditResult:
    recipe_id: str
    source: str
    original: dict[str, Any]
    patched: dict[str, Any]
    diff: tuple[str, ...]
    unchanged: bool
    written: tuple[Path, ...]
    notes: tuple[str, ...]
    jar_warning: str | None
    item_warnings: tuple[ItemWarning, ...]
    other_packs: tuple[str, ...]
    pack_format_warning: str | None
    problems: tuple[str, ...]


def edit_recipe(
    project: Project,
    recipe_id: str,
    edits: list[tuple[str, str]],
    pack_name: str,
    *,
    allow_new: bool = False,
    check: bool = True,
    dry_run: bool = False,
    loader: str | None = None,
) -> EditResult:
    """Change fields of a recipe in a copy of it, keeping every other field as it is."""
    _check_ids(recipe_id)
    session = project.open_pack(pack_name)
    profile = project.profile
    warning = pack_format_warning(session, profile)
    scan = project.scan
    key = ResourceKey("recipe", recipe_id)
    current = session.overlay.entries.get(key)

    notes: list[str] = []
    jar_warning: str | None = None
    if isinstance(current, Override):
        original = current.data
        source = f"{pack_name} (datapack)"
    else:
        matches = find_jar_recipes(scan, recipe_id)
        if not matches:
            message = f"Recipe {recipe_id} was not found in the scanned mods"
            if project.vanilla is None and recipe_id.startswith("minecraft:"):
                message += (
                    ". The Minecraft server jar was not found, so recipes of the game are missing "
                    "(run info to see where it is looked for)"
                )
            raise ProjectError(message)
        mod, recipe_file = matches[0]
        if len(matches) > 1:
            jars = ", ".join(m.jar_path for m, _ in matches)
            jar_warning = f"{recipe_id} exists in several JARs ({jars}); using the first"
        try:
            loaded = read_jar_recipe(scan.modpack_path, mod, recipe_file)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            raise ProjectError(f"Could not read {recipe_file.archive_path}: {exc}") from exc
        if not isinstance(loaded, dict):
            raise ProjectError(f"{recipe_id} is not a JSON object")
        original = loaded
        source = mod.jar_path
        if isinstance(current, Disabled):
            notes.append(f"{recipe_id} is disabled in {pack_name}; it will become a custom recipe")

    try:
        patched, created = apply_edits(original, edits)
    except EditError as exc:
        raise ProjectError(str(exc)) from exc

    registry = project.registry
    spec = registry.spec_for(original.get("type"))
    item_warnings: tuple[ItemWarning, ...] = ()
    if spec is None:
        if created and not allow_new:
            raise ProjectError(
                f"{', '.join(created)} does not exist in the recipe. "
                "Check the spelling, or add --add to create the field."
            )
    elif check:
        item_warnings = _validate_edit(project, registry, spec, original, patched, edits, allow_new)

    diff = tuple(json_diff(original, patched, source, f"{pack_name} (new)"))
    common = {
        "recipe_id": recipe_id,
        "source": source,
        "original": original,
        "patched": patched,
        "diff": diff,
        "notes": tuple(notes),
        "jar_warning": jar_warning,
        "item_warnings": item_warnings,
        "pack_format_warning": warning,
        "problems": tuple(session.problems),
    }
    if not diff:
        return EditResult(**common, unchanged=True, written=(), other_packs=())

    others = tuple(name for name in project.pack_recipe_ids.get(recipe_id, []) if name != pack_name)
    if dry_run:
        return EditResult(**common, unchanged=False, written=(), other_packs=others)

    session.overlay.set(key, Override(patched))
    style = disable_style_for(loader or project.loader)
    written = export_overlay(session.overlay, session.directory, profile, style).written
    project.refresh()
    return EditResult(**common, unchanged=False, written=written, other_packs=others)


def _describe_issue(issue: Issue) -> str:
    return f"{issue.path}: {issue.message}" + (f" ({issue.detail})" if issue.detail else "")


def _validate_edit(
    project: Project,
    registry: IntegrationRegistry,
    spec: RecipeTypeSpec,
    original: dict[str, Any],
    patched: dict[str, Any],
    edits: list[tuple[str, str]],
    allow_new: bool,
) -> tuple[ItemWarning, ...]:
    """Refuse a change that makes the recipe break its description.

    Only problems the change introduces count: a recipe that was already odd can still be
    edited. An item ID that no mod assets define is a warning, because that check is a guess.
    """
    touches_items = any(parse_path(path)[-1] in ("item", "result") for path, _ in edits)
    catalog = project.catalog() if touches_items else None
    known = {(i.kind, i.path, i.message) for i in check_recipe(spec, original, registry, catalog)}
    introduced = [
        issue
        for issue in check_recipe(spec, patched, registry, catalog)
        if (issue.kind, issue.path, issue.message) not in known
    ]
    warnings = tuple(
        ItemWarning(
            issue, tuple(suggest_items(catalog, issue.detail)) if catalog is not None else ()
        )
        for issue in introduced
        if issue.kind == "unknown_id"
    )
    blocking = [
        issue
        for issue in introduced
        if issue.kind == "invalid" or (issue.kind == "undeclared" and not allow_new)
    ]
    if blocking:
        lines = "\n".join(f"  {_describe_issue(issue)}" for issue in blocking)
        raise ProjectError(
            f"This change breaks the description of {spec.type_id}:\n{lines}\n"
            "Use --add for fields the integration does not describe, "
            "or --no-check to skip this check."
        )
    return warnings


@dataclass(frozen=True, slots=True)
class FixedRecipe:
    recipe_id: str
    source: str
    target: str
    changes: tuple[tuple[str, str, str], ...]
    diff: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SkippedRecipe:
    recipe_id: str
    reason: str


@dataclass(frozen=True, slots=True)
class FixOutcome:
    plan: FixPlan
    items: tuple[FixedRecipe | SkippedRecipe, ...]
    written: tuple[Path, ...]
    dry_run: bool


def apply_item_fixes(
    project: Project,
    report: CheckReport,
    catalog: ItemCatalog,
    *,
    unsafe: bool = False,
    dry_run: bool = False,
    pack_name: str = "workbench",
) -> FixOutcome:
    """Replace unknown item IDs by the item they were meant to be.

    A recipe that lives in a datapack is fixed where it is. A recipe from a mod is overridden in
    the datapack ``pack_name``, because the mod itself is never changed.
    """
    plan = plan_fixes(report, catalog, unsafe=unsafe)
    if not plan.fixes:
        return FixOutcome(plan, (), (), dry_run)

    places: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    for fix in plan.fixes:
        for use in fix.uses:
            places.setdefault((use.recipe_id, use.source), []).append(
                (use.path, fix.item_id, fix.replacement)
            )

    sessions: dict[str, PackSession] = {}
    changed: set[str] = set()
    items: list[FixedRecipe | SkippedRecipe] = []
    for (recipe_id, source), changes in sorted(places.items()):
        key = ResourceKey("recipe", recipe_id)
        if source.startswith("pack "):
            target = source.removeprefix("pack ")
        else:
            elsewhere = project.pack_recipe_ids.get(recipe_id)
            if elsewhere:
                reason = f"a datapack ({', '.join(elsewhere)}) overrides it"
                items.append(SkippedRecipe(recipe_id, reason))
                continue
            target = pack_name
        if target not in sessions:
            pack = project.find_pack(target)
            if pack is not None and pack.kind != "directory":
                items.append(SkippedRecipe(recipe_id, f"{target} is a zip file"))
                continue
            sessions[target] = project.open_pack(target)
        session = sessions[target]

        original = _current_recipe_json(project, source, key, session)
        if original is None:
            items.append(SkippedRecipe(recipe_id, f"could not read it from {source}"))
            continue
        try:
            patched, _ = apply_edits(original, [(path, new) for path, _, new in changes])
        except EditError as exc:
            items.append(SkippedRecipe(recipe_id, str(exc)))
            continue
        diff = tuple(json_diff(original, patched, source, target)) if dry_run else ()
        items.append(FixedRecipe(recipe_id, source, target, tuple(changes), diff))
        if not dry_run:
            session.overlay.set(key, Override(patched))
            changed.add(target)

    written: list[Path] = []
    if changed:
        profile = project.profile
        style = disable_style_for(project.loader)
        for name in sorted(changed):
            session = sessions[name]
            written.extend(
                export_overlay(session.overlay, session.directory, profile, style).written
            )
        project.refresh()
    return FixOutcome(plan, tuple(items), tuple(written), dry_run)


def _current_recipe_json(
    project: Project, source: str, key: ResourceKey, session: PackSession
) -> dict[str, Any] | None:
    """The recipe as it is now: from its datapack, or from the JAR named in ``source``."""
    if source.startswith("pack "):
        current = session.overlay.entries.get(key)
        return current.data if isinstance(current, Override) else None
    for mod, recipe_file in find_jar_recipes(project.scan, key.id):
        if mod.jar_path == source:
            try:
                data = read_jar_recipe(project.scan.modpack_path, mod, recipe_file)
            except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                return None
            return data if isinstance(data, dict) else None
    return None
