"""Requests that change datapacks or ask the game server to reload them."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from protocol.assets import (
    ASSETS_DOWNLOAD,
    ASSETS_USE,
    AssetsParams,
    UseClientJarParams,
)
from protocol.changes import (
    CHECK_FIX,
    RECIPES_DISABLE,
    RECIPES_EDIT,
    RECIPES_RESTORE,
    SERVER_RELOAD,
    TAGS_ADD,
    TAGS_REMOVE,
    DisableData,
    DisableParams,
    EditData,
    EditParams,
    FixData,
    FixParams,
    ReloadData,
    ReloadParams,
    RestoreData,
    RestoreParams,
    TagEditData,
    TagEditParams,
    WriteParams,
)
from rserver.api import asset_handlers, check_handlers
from rserver.workspace.changes import (
    apply_item_fixes,
    disable_recipes,
    edit_recipe,
    restore_recipes,
)
from rserver.workspace.project import Project, ProjectError
from rserver.workspace.queries import check_project
from rserver.workspace.rcon import RconError, reload_datapacks
from rserver.workspace.tag_changes import TagChange, add_to_tag, remove_from_tag


def _reload(root: Path) -> ReloadData:
    # Host, port and password come from the server's own files, never from a request.
    try:
        _, reply = reload_datapacks(root)
    except RconError as exc:
        return ReloadData(sent=False, reply="", error=str(exc))
    return ReloadData(sent=True, reply=reply, error=None)


def _paths(files: Sequence[Path]) -> list[str]:
    return [str(file) for file in files]


def _after(project: Project, params: WriteParams, *files: Sequence[Path]) -> ReloadData | None:
    return _reload(project.root) if params.reload and any(files) else None


def _warnings(*parts: str | None, problems: Sequence[str] = ()) -> list[str]:
    return [*problems, *(part for part in parts if part)]


def disable(project: Project, params: DisableParams) -> DisableData:
    result = disable_recipes(
        project,
        params.pack,
        params.recipe_ids,
        force=params.force,
        loader=params.loader,
        dry_run=params.dry_run,
    )
    return DisableData(
        dry_run=params.dry_run,
        written=_paths(result.written),
        deleted=[],
        warnings=_warnings(result.pack_format_warning, problems=result.problems),
        reload=_after(project, params, result.written),
        changed=list(result.changed),
        already_disabled=list(result.already_disabled),
        kept_custom=list(result.kept_custom),
        not_found=list(result.not_found),
    )


def restore(project: Project, params: RestoreParams) -> RestoreData:
    result = restore_recipes(project, params.pack, params.recipe_ids, dry_run=params.dry_run)
    return RestoreData(
        dry_run=params.dry_run,
        written=[],
        deleted=_paths(result.deleted),
        warnings=_warnings(result.pack_format_warning, problems=result.problems),
        reload=_after(project, params, result.deleted),
        changed=list(result.changed),
        not_in_pack=list(result.not_in_pack),
    )


def edit(project: Project, params: EditParams) -> EditData:
    edits = [
        (e.path, e.value if isinstance(e.value, str) else json.dumps(e.value)) for e in params.edits
    ]
    result = edit_recipe(
        project,
        params.recipe_id,
        edits,
        params.pack,
        allow_new=params.add,
        check=params.check,
        dry_run=params.dry_run,
        loader=params.loader,
    )
    item_warnings: list[str] = []
    for warning in result.item_warnings:
        issue = warning.issue
        hints = ", ".join(hint.item_id for hint in warning.hints)
        suffix = f". Did you mean {hints}?" if hints else ""
        item_warnings.append(f"{issue.path}: {issue.message} ({issue.detail}){suffix}")
    return EditData(
        dry_run=params.dry_run,
        written=_paths(result.written),
        deleted=[],
        warnings=_warnings(
            result.pack_format_warning, result.jar_warning, problems=result.problems
        ),
        reload=_after(project, params, result.written),
        source=result.source,
        unchanged=result.unchanged,
        diff=list(result.diff),
        patched=result.patched,
        notes=list(result.notes),
        item_warnings=item_warnings,
        other_packs=list(result.other_packs),
    )


def _tag_data(project: Project, params: TagEditParams, change: TagChange) -> TagEditData:
    members = [
        f"{w.member}: {w.message}" + (f". Did you mean {', '.join(w.hints)}?" if w.hints else "")
        for w in change.warnings
    ]
    return TagEditData(
        dry_run=params.dry_run,
        written=_paths(change.written),
        deleted=_paths(change.deleted),
        warnings=_warnings(change.pack_format_warning, *members, problems=change.problems),
        reload=_after(project, params, change.written, change.deleted),
        tag_id=change.tag_id,
        kind=change.folder,
        unchanged=change.unchanged,
        diff=list(change.diff),
        added=list(change.added),
        removed=list(change.removed),
        already_present=list(change.already_present),
        not_found=list(change.not_found),
        flattened=list(change.flattened),
        snapshot=change.snapshot,
        not_effective={member: list(s) for member, s in change.not_effective.items()},
    )


def tags_add(project: Project, params: TagEditParams) -> TagEditData:
    change = add_to_tag(
        project,
        params.tag_id,
        params.members,
        params.pack,
        folder=params.kind,
        dry_run=params.dry_run,
    )
    return _tag_data(project, params, change)


def tags_remove(project: Project, params: TagEditParams) -> TagEditData:
    change = remove_from_tag(
        project,
        params.tag_id,
        params.members,
        params.pack,
        folder=params.kind,
        dry_run=params.dry_run,
    )
    return _tag_data(project, params, change)


def fix(project: Project, params: FixParams) -> FixData:
    checked = check_project(
        project,
        only_type=params.recipe_type,
        skip_namespaces=tuple(params.skip_namespaces),
    )
    if checked.catalog is None:
        raise ProjectError("Fixes need the item catalog")
    outcome = apply_item_fixes(
        project,
        checked.report,
        checked.catalog,
        unsafe=params.unsafe_fixes,
        dry_run=params.dry_run,
        pack_name=params.pack,
    )
    return FixData(
        dry_run=params.dry_run,
        written=_paths(outcome.written),
        deleted=[],
        warnings=checked.warnings,
        reload=_after(project, params, outcome.written),
        fixes=check_handlers.describe_fixes(outcome),
    )


def reload_server(project: Project, params: ReloadParams) -> ReloadData:
    return _reload(project.root)


CHANGE_REQUESTS = {
    RECIPES_DISABLE: (DisableParams, disable),
    RECIPES_RESTORE: (RestoreParams, restore),
    RECIPES_EDIT: (EditParams, edit),
    TAGS_ADD: (TagEditParams, tags_add),
    TAGS_REMOVE: (TagEditParams, tags_remove),
    CHECK_FIX: (FixParams, fix),
    SERVER_RELOAD: (ReloadParams, reload_server),
    ASSETS_USE: (UseClientJarParams, asset_handlers.use_client_jar),
    ASSETS_DOWNLOAD: (AssetsParams, asset_handlers.download),
}
