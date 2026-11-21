import json
import zipfile
from pathlib import Path

from protocol.envelope import Request, Response
from protocol.modpack import MODPACK_SCAN, ModpackScanData

from rserver.api.handler import handle_request


def _roundtrip(request: Request) -> Response:
    # Имитируем передачу по сети: в JSON и обратно.
    received = Request.model_validate_json(request.model_dump_json())
    return Response.model_validate_json(handle_request(received).model_dump_json())


def test_ping_returns_same_request_id() -> None:
    request = Request(type="ping")
    response = _roundtrip(request)
    assert response.success
    assert response.request_id == request.request_id


def test_unknown_type_returns_error() -> None:
    response = _roundtrip(Request(type="nope"))
    assert not response.success
    assert response.error is not None
    assert response.error.code == "unknown_request"


def test_version_mismatch_returns_error() -> None:
    response = _roundtrip(Request(type="ping", protocol_version=999))
    assert response.error is not None
    assert response.error.code == "version_mismatch"


def _make_modpack(root: Path) -> None:
    mods = root / "mods"
    mods.mkdir()
    with zipfile.ZipFile(mods / "example.jar", "w") as jar:
        jar.writestr(
            "fabric.mod.json",
            json.dumps({"id": "example", "name": "Example", "version": "1.0.0"}),
        )
        jar.writestr("data/example/recipe/new_style.json", "{}")  # 1.21+
        jar.writestr("data/example/recipes/old_style.json", "{}")  # до 1.21


def test_scan_modpack_returns_summary(tmp_path: Path) -> None:
    _make_modpack(tmp_path)
    response = _roundtrip(Request(type=MODPACK_SCAN, payload={"modpack_path": str(tmp_path)}))
    assert response.success
    data = ModpackScanData.model_validate(response.payload)
    assert data.mod_count == 1
    assert data.recipe_count == 2
    assert data.mods[0].mod_id == "example"
    assert data.mods[0].loader == "fabric"


def test_scan_missing_directory_returns_error(tmp_path: Path) -> None:
    missing = tmp_path / "nope"
    response = _roundtrip(Request(type=MODPACK_SCAN, payload={"modpack_path": str(missing)}))
    assert response.error is not None
    assert response.error.code == "scan_failed"


def test_scan_without_path_returns_error() -> None:
    response = _roundtrip(Request(type=MODPACK_SCAN))
    assert response.error is not None
    assert response.error.code == "invalid_payload"
