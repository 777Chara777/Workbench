from protocol.envelope import ProtocolError, Request, Response
from protocol.modpack import (
    MODPACK_SCAN,
    ModpackScanData,
    ModpackScanParams,
    ModSummary,
    ScanWarningSummary,
)
from protocol.version import PROTOCOL_VERSION
from pydantic import ValidationError

from rserver.sources.modpack import ModpackScanError, scan_modpack


def _error(request: Request, code: str, message: str) -> Response:
    return Response(
        request_id=request.request_id,
        type=request.type,
        success=False,
        error=ProtocolError(code=code, message=message),
    )


def _ok(request: Request, payload: dict) -> Response:
    return Response(
        request_id=request.request_id,
        type=request.type,
        success=True,
        payload=payload,
    )


def _handle_scan(request: Request) -> Response:
    try:
        params = ModpackScanParams.model_validate(request.payload)
    except ValidationError as exc:
        return _error(request, "invalid_payload", str(exc))

    try:
        result = scan_modpack(params.modpack_path)
    except ModpackScanError as exc:
        return _error(request, "scan_failed", str(exc))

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


def handle_request(request: Request) -> Response:
    if request.protocol_version != PROTOCOL_VERSION:
        return _error(request, "version_mismatch", f"Server supports protocol {PROTOCOL_VERSION}")
    if request.type == "ping":
        return _ok(request, {"server_protocol_version": PROTOCOL_VERSION})
    if request.type == MODPACK_SCAN:
        return _handle_scan(request)
    return _error(request, "unknown_request", f"Unknown request type: {request.type}")
