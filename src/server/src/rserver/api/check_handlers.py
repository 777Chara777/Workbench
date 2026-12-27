"""The check request."""

from __future__ import annotations

from protocol.check import (
    CheckData,
    CheckedType,
    CheckParams,
    FieldChange,
    FixedRecipeData,
    FixPreview,
    ItemFixData,
    MissingMod,
    NotFixed,
    ProblemData,
    ProblemExample,
    RecipeRef,
    SkippedFix,
    UnknownItem,
    UnusableTag,
)
from rserver.integrations.check import CheckReport
from rserver.sources.assets import ItemCatalog
from rserver.sources.suggest import suggest_items
from rserver.workspace.changes import FixedRecipe, apply_item_fixes
from rserver.workspace.project import Project
from rserver.workspace.queries import check_project, similar_tags


def _types(report: CheckReport) -> list[CheckedType]:
    types: list[CheckedType] = []
    for recipe_type, stats in sorted(report.described.items()):
        ranked = sorted(stats.groups.items(), key=lambda row: -row[1].count)
        problems = [
            ProblemData(
                kind=kind,
                path=path,
                message=message,
                count=group.count,
                examples=[ProblemExample(recipe_id=r, detail=d) for r, d in group.examples],
            )
            for (kind, path, message), group in ranked
        ]
        types.append(
            CheckedType(
                recipe_type=recipe_type, total=stats.total, clean=stats.clean, problems=problems
            )
        )
    return types


def _unusable_tags(project: Project, report: CheckReport) -> list[UnusableTag]:
    rows = sorted(report.bad_tags.items(), key=lambda row: (-len(row[1]), row[0].tag_id))
    return [
        UnusableTag(
            kind=tag.folder,
            tag_id=tag.tag_id,
            reason=tag.reason,
            recipes=recipes,
            hints=[]
            if project.tag_index.has(tag.folder, tag.tag_id)
            else similar_tags(project, tag.tag_id, folder=tag.folder),
        )
        for tag, recipes in rows
    ]


def _fix_preview(
    project: Project, report: CheckReport, catalog: ItemCatalog, params: CheckParams
) -> FixPreview:
    outcome = apply_item_fixes(
        project,
        report,
        catalog,
        unsafe=params.unsafe_fixes,
        dry_run=True,
        pack_name=params.pack,
    )
    preview = FixPreview(
        fixes=[
            ItemFixData(item_id=f.item_id, replacement=f.replacement, reason=f.reason, safe=f.safe)
            for f in outcome.plan.fixes
        ],
        not_fixed=[NotFixed(item_id=s.item_id, reason=s.reason) for s in outcome.plan.not_fixed],
        recipes=[],
        skipped=[],
    )
    for item in outcome.items:
        if isinstance(item, FixedRecipe):
            preview.recipes.append(
                FixedRecipeData(
                    recipe_id=item.recipe_id,
                    source=item.source,
                    target=item.target,
                    changes=[FieldChange(path=p, old=o, new=n) for p, o, n in item.changes],
                    diff=list(item.diff),
                )
            )
        else:
            preview.skipped.append(SkippedFix(recipe_id=item.recipe_id, reason=item.reason))
    return preview


def run_check(project: Project, params: CheckParams) -> CheckData:
    outcome = check_project(
        project,
        only_type=params.recipe_type,
        use_assets=params.use_assets,
        skip_namespaces=tuple(params.skip_namespaces),
    )
    report, catalog = outcome.report, outcome.catalog
    unknown = sorted(report.unknown_ids.items(), key=lambda row: (-len(row[1]), row[0]))
    return CheckData(
        warnings=[*project.integration_load.problems, *outcome.warnings],
        namespaces=len(catalog.namespaces) if catalog else None,
        known_items=len(catalog.items) if catalog else None,
        types=_types(report),
        undescribed={} if params.recipe_type else dict(report.undescribed.most_common()),
        unknown_items=[
            UnknownItem(
                item_id=item_id,
                recipes=recipes,
                hints=[hint.item_id for hint in suggest_items(catalog, item_id)],
            )
            for item_id, recipes in unknown
        ]
        if catalog
        else [],
        unusable_tags=_unusable_tags(project, report),
        missing_mods=[
            MissingMod(
                namespace=namespace,
                recipes=[RecipeRef(recipe_id=r, source=s) for r, s in recipes],
            )
            for namespace, recipes in sorted(report.absent.items())
        ],
        guarded=report.guarded,
        disabled=report.disabled,
        unreadable=report.unreadable,
        fix_preview=_fix_preview(project, report, catalog, params)
        if params.fix_preview and catalog
        else None,
    )
