"""Answer protocol requests using the service layer."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from protocol.assets import ASSETS_USE
from protocol.envelope import ProtocolError, Request, Response
from protocol.modpack import (
    MODPACK_SCAN,
    ModpackScanData,
    ModpackScanParams,
    ModSummary,
    ScanWarningSummary,
)
from protocol.recipes import (
    RECIPE_FIND,
    RECIPE_LIST,
    RECIPE_SHOW,
    FoundRecipe,
    RecipeField,
    RecipeFindData,
    RecipeFindParams,
    RecipeIssue,
    RecipeListData,
    RecipeListParams,
    RecipeMention,
    RecipePart,
    RecipeShowData,
    RecipeShowParams,
    RecipeSummary,
    RecipeVersion,
)
from protocol.server_info import INTEGRATIONS_VALIDATE
from protocol.version import PROTOCOL_VERSION
from rserver.api.change_handlers import CHANGE_REQUESTS
from rserver.api.read_handlers import READ_REQUESTS, NotFoundError
from rserver.progress import Report, reporting
from rserver.workspace.effective import result_item
from rserver.workspace.project import Project, ProjectError
from rserver.workspace.queries import RecipeEntry, build_recipe_index
from rserver.workspace.recipe_views import PartView, find_item_uses, view_recipe


@dataclass
class ServedFolder:
    """The one server folder a network server works on, chosen when it was started."""

    path: str
    world: str | None = None
    mc_version: str | None = None
    vanilla_jar: str | None = None

    def allows(self, params: ModpackScanParams) -> bool:
        if params.world is not None or params.vanilla_jar is not None:
            return False
        asked = params.modpack_path
        return asked == "" or Path(asked).resolve() == Path(self.path).resolve()


@dataclass
class ServerState:
    """What the server remembers between requests."""

    served: ServedFolder | None = None  # None: in-process, any folder may be asked for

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

    served = state.served
    if served is not None:
        if not served.allows(params):
            return _error(request, "forbidden", "This server works only on the folder it serves")
        params = ModpackScanParams(
            modpack_path=served.path,
            world=served.world,
            mc_version=params.mc_version or served.mc_version,
            vanilla_jar=served.vanilla_jar,
        )
    try:
        project = Project.open(
            params.modpack_path,
            world=params.world,
            mc_version=params.mc_version,
            vanilla_jar=params.vanilla_jar,
        )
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
    if params.change is not None and entry.change != params.change:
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
        namespaces=Counter(e.recipe_id.partition(":")[0] for e in state.index),
        recipe_types=Counter(e.recipe_type for e in state.index if e.recipe_type),
        offset=params.offset,
        limit=params.limit,
        recipes=[
            RecipeSummary(
                recipe_id=e.recipe_id,
                source=e.source,
                recipe_type=e.recipe_type,
                status=e.status,
                issue_count=e.issue_count,
                change=e.change,
                mod_source=e.mod_source,
                packs=list(e.packs),
                result=e.result,
            )
            for e in page
        ],
    )
    return _ok(request, data.model_dump())


def _handle_recipe_find(request: Request, state: ServerState) -> Response:
    if state.project is None:
        return _error(request, "no_modpack", "Send modpack.scan first")
    try:
        params = RecipeFindParams.model_validate(request.payload)
    except ValidationError as exc:
        return _error(request, "invalid_payload", str(exc))
    uses = find_item_uses(
        state.project, params.item, role=params.role, only_type=params.recipe_type
    )
    data = RecipeFindData(
        total=len(uses.hits),
        offset=params.offset,
        limit=params.limit,
        item=uses.item,
        tags=list(uses.tags),
        recipes=[
            FoundRecipe(
                recipe_id=hit.recipe_id,
                source=hit.source,
                recipe_type=hit.recipe_type,
                mentions=[
                    RecipeMention(role=m.role, path=m.path, value=m.value, via_tag=via_tag)
                    for m, via_tag in zip(hit.mentions, through, strict=True)
                ],
                change=uses.recipes[hit.recipe_id].change,
                mod_source=uses.recipes[hit.recipe_id].mod_source,
                packs=list(uses.recipes[hit.recipe_id].packs),
                result=result_item(uses.recipes[hit.recipe_id].data),
            )
            for hit, through in uses.hits[params.offset : params.offset + params.limit]
        ],
    )
    return _ok(request, data.model_dump())


def _part(view: PartView) -> RecipePart:
    return RecipePart(
        recipe_type=view.recipe_type,
        integration=view.integration.name if view.integration else None,
        label=view.spec.label if view.spec else None,
        conditions=view.conditions,
        fields=[
            RecipeField(
                path=spec.path,
                label=spec.label,
                kind=spec.kind,
                role=spec.role,
                required=spec.required,
                value=value,
            )
            for spec, value in view.fields
        ],
        undescribed=view.undescribed,
        issues=[
            RecipeIssue(kind=i.kind, path=i.path, message=i.message, detail=i.detail)
            for i in view.issues
        ],
        missing_mods=view.missing_mods,
    )


def _handle_recipe_show(request: Request, state: ServerState) -> Response:
    if state.project is None:
        return _error(request, "no_modpack", "Send modpack.scan first")
    try:
        params = RecipeShowParams.model_validate(request.payload)
    except ValidationError as exc:
        return _error(request, "invalid_payload", str(exc))
    views = view_recipe(state.project, params.recipe_id)
    if not views:
        return _error(request, "not_found", f"Recipe {params.recipe_id} was not found")
    data = RecipeShowData(
        recipe_id=params.recipe_id,
        versions=[
            RecipeVersion(
                source=v.source,
                effective=v.effective,
                error=v.error,
                disabled=v.disabled,
                raw=v.raw,
                parts=[_part(part) for part in v.parts],
            )
            for v in views
        ],
    )
    return _ok(request, data.model_dump())


def _handle_table(request: Request, state: ServerState) -> Response:
    if state.project is None:
        return _error(request, "no_modpack", "Send modpack.scan first")
    model, answer = {**READ_REQUESTS, **CHANGE_REQUESTS}[request.type]
    try:
        params = model.model_validate(request.payload)
    except ValidationError as exc:
        return _error(request, "invalid_payload", str(exc))
    try:
        data = answer(state.project, params)
    except NotFoundError as exc:
        return _error(request, "not_found", str(exc))
    except (ProjectError, OSError) as exc:
        return _error(request, "failed", str(exc))
    finally:
        if request.type in CHANGE_REQUESTS:
            state.index = None
    return _ok(request, data.model_dump())


def handle_request(
    request: Request, state: ServerState | None = None, progress: Report | None = None
) -> Response:
    with reporting(progress):
        return _dispatch(request, state)


def _dispatch(request: Request, state: ServerState | None) -> Response:
    if state is None:
        state = ServerState()
    if request.protocol_version != PROTOCOL_VERSION:
        return _error(request, "version_mismatch", f"Server supports protocol {PROTOCOL_VERSION}")
    if request.type == "ping":
        return _ok(request, {"server_protocol_version": PROTOCOL_VERSION})
    if request.type in (INTEGRATIONS_VALIDATE, ASSETS_USE) and state.served is not None:
        return _error(request, "forbidden", "Paths to files can be given only in-process")
    if request.type == MODPACK_SCAN:
        return _handle_scan(request, state)
    if request.type == RECIPE_LIST:
        return _handle_recipe_list(request, state)
    if request.type == RECIPE_FIND:
        return _handle_recipe_find(request, state)
    if request.type == RECIPE_SHOW:
        return _handle_recipe_show(request, state)
    if request.type in READ_REQUESTS or request.type in CHANGE_REQUESTS:
        return _handle_table(request, state)
    return _error(request, "unknown_request", f"Unknown request type: {request.type}")
