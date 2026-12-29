"""The game client JAR: the only place where the game's own textures and names are.

It is looked for in this order: the path you chose, the copy downloaded earlier, the folder of
the official launcher. Downloading happens only when asked for, from Mojang's servers.
"""

from __future__ import annotations

import hashlib
import json
import os
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any
from urllib.parse import urlparse
from urllib.request import urlopen

from rserver.progress import track

MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
_CHUNK = 1 << 20
_TIMEOUT = 30

Fetch = Callable[[str], IO[bytes]]


class ClientJarError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class ClientJar:
    path: Path
    origin: str  # "chosen", "downloaded" or "launcher"
    warning: str | None = None


def _choice_file(root: Path) -> Path:
    return root / "workbench" / "client_jar.txt"


def download_path(root: Path, version: str) -> Path:
    return root / "workbench" / "cache" / f"minecraft-client-{version}.jar"


def launcher_folders() -> list[Path]:
    folders = [Path.home() / ".minecraft"]
    if appdata := os.environ.get("APPDATA"):
        folders.insert(0, Path(appdata) / ".minecraft")
    folders.append(Path.home() / "Library" / "Application Support" / "minecraft")
    return folders


def _in_folder(folder: Path, version: str) -> Path | None:
    for path in (folder / "versions" / version / f"{version}.jar", folder / f"{version}.jar"):
        if path.is_file():
            return path
    return None


def inspect_jar(path: Path, version: str | None) -> str | None:
    """Check that it is a client JAR. Returns a warning when it is of another version."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if not any(n.startswith("assets/minecraft/textures/item/") for n in names):
                raise ClientJarError(f"{path} has no game textures: it is not a client JAR")
            found = None
            if "version.json" in names:
                data: Any = json.loads(archive.read("version.json"))
                found = data.get("id") if isinstance(data, dict) else None
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        raise ClientJarError(f"Cannot read {path}: {exc}") from exc
    if version and found and found != version:
        return f"The client JAR is for Minecraft {found}, the server runs {version}"
    return None


def find_client_jar(root: Path, version: str | None) -> ClientJar | None:
    candidates: list[tuple[Path, str]] = []
    choice = _choice_file(root)
    if choice.is_file():
        candidates.append((Path(choice.read_text(encoding="utf-8").strip()), "chosen"))
    if version:
        candidates.append((download_path(root, version), "downloaded"))
        candidates.extend(
            (path, "launcher")
            for folder in launcher_folders()
            if (path := _in_folder(folder, version))
        )
    for path, origin in candidates:
        if path.is_file():
            try:
                return ClientJar(path, origin, inspect_jar(path, version))
            except ClientJarError:
                continue
    return None


def choose_client_jar(root: Path, given: str, version: str | None) -> None:
    """Remember a JAR, or a ``.minecraft`` folder to take it from."""
    path = Path(given.strip().strip('"')).expanduser()
    if path.is_dir():
        found = _in_folder(path, version) if version else None
        if found is None:
            raise ClientJarError(f"No client JAR of Minecraft {version} under {path}")
        path = found
    # "!" separates a JAR from a JAR inside it everywhere else in the program.
    if "!" in str(path):
        raise ClientJarError("A path with '!' in it cannot be used")
    inspect_jar(path, version)
    choice = _choice_file(root)
    choice.parent.mkdir(parents=True, exist_ok=True)
    choice.write_text(str(path.resolve()), encoding="utf-8")


def _open_url(url: str) -> IO[bytes]:
    return urlopen(url, timeout=_TIMEOUT)


def _checked(url: Any) -> str:
    parsed = urlparse(url if isinstance(url, str) else "")
    if parsed.scheme != "https" or not (parsed.hostname or "").endswith(".mojang.com"):
        raise ClientJarError(f"Not a Mojang address: {url!r}")
    return url


def _json(fetch: Fetch, url: str) -> Any:
    with fetch(_checked(url)) as response:
        return json.loads(response.read())


def download_client_jar(root: Path, version: str, fetch: Fetch = _open_url) -> Path:
    try:
        manifest = _json(fetch, MANIFEST_URL)
        entry = next((v for v in manifest["versions"] if v["id"] == version), None)
        if entry is None:
            raise ClientJarError(f"Mojang has no version {version}")
        client = _json(fetch, entry["url"])["downloads"]["client"]
        url, sha1, size = _checked(client["url"]), client["sha1"], int(client["size"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ClientJarError(f"Unexpected answer from Mojang: {exc!r}") from exc

    target = download_path(root, version)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    digest = hashlib.sha1()
    try:
        with fetch(url) as response, partial.open("wb") as out:
            # One step per megabyte, so the progress has a known end.
            for _ in track(range(size // _CHUNK + 1), "Downloading the game client, MB"):
                chunk = response.read(_CHUNK)
                digest.update(chunk)
                out.write(chunk)
            while chunk := response.read(_CHUNK):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != sha1:
            raise ClientJarError("The download is damaged: its checksum does not match")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return target
