"""Answer protocol requests using the service layer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from protocol.envelope import ProtocolError, Request, Response
from protocol.modpack import (
    MODPACK_SCAN,
    ModpackScanData,
    ModpackScanParams,
    ModSummary,
    ScanWarningSummary,
)
from protocol.recipes import RECIPE_LIST, RecipeListData, RecipeListParams, RecipeSummary
from protocol.version import PROTOCOL_VERSION
from rserver.workspace.project import Project, ProjectError
from rserver.workspace.queries import RecipeEntry, build_recipe_index


@dataclass
class ServerState:
    """What the server remembers between requests."""

    project: Project | None = None
    index: list[RecipeEntry] | None = None  # built when the recipes are first asked for


def _error(request: Request, code: str, message: str) -> Response:
    return Response(
        request_id=request.request_id,
        type=request.type,
        success=False,
        error=ProtocolError(code=code, message=message),
    )


def _ok(request: Request, payload: dict[str, Any]) -> Response:
    return Response(request_id=request.request_id, type=request.type, success=True, payload=payload)


def _handle_scan(request: Request, state: ServerState) -> Response:
    try:
        params = ModpackScanParams.model_validate(request.payload)
    except ValidationError as exc:
        return _error(request, "invalid_payload", str(exc))

    project = Project(params.modpack_path)
    try:
        result = project.scan
    except ProjectError as exc:
        return _error(request, "scan_failed", str(exc))

    state.project = project
    state.index = None
    data = ModpackScanData(
        modpack_path=result.modpack_path,
        mod_count=len(result.mods),
        recipe_count=result.recipe_count,
        mods=[
            ModSummary(
                jar_path=mod.jar_path,
                mod_id=mod.mod_id,
                name=mod.name,
                version=mod.version,
                loader=mod.loader,
                recipe_count=len(mod.recipes),
            )
            for mod in result.mods
        ],
        warnings=[ScanWarningSummary(path=w.path, message=w.message) for w in result.warnings],
    )
    return _ok(request, data.model_dump())


def _matches(entry: RecipeEntry, params: RecipeListParams) -> bool:
    if params.namespace is not None and entry.recipe_id.partition(":")[0] != params.namespace:
        return False
    if params.recipe_type is not None and entry.recipe_type != params.recipe_type:
        return False
    if params.status is not None and entry.status != params.status:
        return False
    return not (params.query and params.query.lower() not in entry.recipe_id.lower())


def _handle_recipe_list(request: Request, state: ServerState) -> Response:
    if state.project is None:
        return _error(request, "no_modpack", "Send modpack.scan first")
    try:
        params = RecipeListParams.model_validate(request.payload)
    except ValidationError as exc:
        return _error(request, "invalid_payload", str(exc))
    if state.index is None:
        state.index = build_recipe_index(state.project)

    matched = [entry for entry in state.index if _matches(entry, params)]
    page = matched[params.offset : params.offset + params.limit]
    data = RecipeListData(
        total=len(matched),
        offset=params.offset,
        limit=params.limit,
        recipes=[
            RecipeSummary(
                recipe_id=e.recipe_id,
                source=e.source,
                recipe_type=e.recipe_type,
                status=e.status,
                issue_count=e.issue_count,
            )
            for e in page
        ],
    )
    return _ok(request, data.model_dump())


def handle_request(request: Request, state: ServerState | None = None) -> Response:
    if state is None:
        state = ServerState()
    if request.protocol_version != PROTOCOL_VERSION:
        return _error(request, "version_mismatch", f"Server supports protocol {PROTOCOL_VERSION}")
    if request.type == "ping":
        return _ok(request, {"server_protocol_version": PROTOCOL_VERSION})
    if request.type == MODPACK_SCAN:
        return _handle_scan(request, state)
    if request.type == RECIPE_LIST:
        return _handle_recipe_list(request, state)
    return _error(request, "unknown_request", f"Unknown request type: {request.type}")
