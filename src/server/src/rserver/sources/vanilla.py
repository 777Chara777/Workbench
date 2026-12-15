"""Find the Minecraft server JAR and read it like a mod: its recipes, tags and item names.

The server JAR holds the data of the game itself (``data/minecraft``) and its language file,
which is where the names of all vanilla items come from.
"""

from __future__ import annotations

import json
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from rserver.sources.archives import BUNDLED_SERVER, bundled_server_path, open_jar
from rserver.sources.modpack import ModInfo, RecipeFile, recipe_from_path


@dataclass(frozen=True, slots=True)
class VanillaJar:
    mod: ModInfo
    version: str | None


def find_vanilla(root: Path, override: str | Path | None = None) -> VanillaJar | None:
    """Look for the server JAR: the given one, the one the Fabric launcher names, then others."""
    for candidate in _candidates(root, override):
        found = _inspect(root, candidate)
        if found is not None:
            return found
    return None


def _candidates(root: Path, override: str | Path | None) -> Iterator[Path]:
    seen: set[Path] = set()

    def fresh(path: Path) -> Path | None:
        absolute = path if path.is_absolute() else root / path
        key = absolute.resolve()
        if key in seen or not absolute.is_file():
            return None
        seen.add(key)
        return absolute

    if override:
        given = Path(override).expanduser()
        found = fresh(given.resolve() if given.exists() else given)
        if found:
            yield found
    launcher = _launcher_server_jar(root)
    if launcher:
        found = fresh(Path(launcher))
        if found:
            yield found
    for path in [Path("server.jar"), *sorted(root.glob("*.jar"), key=lambda p: p.name.lower())]:
        found = fresh(path)
        if found:
            yield found
    remapped = root / ".fabric" / "remappedJars"
    if remapped.is_dir():
        for path in sorted(remapped.rglob("*.jar")):
            found = fresh(path)
            if found:
                yield found


def _launcher_server_jar(root: Path) -> str | None:
    """The ``serverJar`` setting of the Fabric server launcher, if there is one."""
    try:
        text = (root / "fabric-server-launcher.properties").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip() == "serverJar" and value.strip():
            return value.strip()
    return None


def _display(root: Path, path: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _inspect(root: Path, path: Path) -> VanillaJar | None:
    display = _display(root, path)
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if bundled_server_path(archive) is not None:
                jar_path = f"{display}!{BUNDLED_SERVER}"
            elif any(name.startswith("data/minecraft/") for name in names):
                jar_path = display
            else:
                return None
        with open_jar(root, jar_path) as server:
            names = set(server.namelist())
            if not any(name.startswith("data/minecraft/") for name in names):
                return None
            version = _version(server)
    except (OSError, KeyError, zipfile.BadZipFile):
        return None
    recipes: tuple[RecipeFile, ...] = tuple(
        sorted(
            (recipe for name in names if (recipe := recipe_from_path(name)) is not None),
            key=lambda recipe: recipe.archive_path,
        )
    )
    mod = ModInfo(jar_path, "minecraft", "Minecraft", version, "vanilla", recipes)
    return VanillaJar(mod, version)


def _version(server: zipfile.ZipFile) -> str | None:
    try:
        data = json.loads(server.read("version.json").decode("utf-8"))
    except (KeyError, ValueError, OSError):
        return None
    name = data.get("id") or data.get("name") if isinstance(data, dict) else None
    return name if isinstance(name, str) else None
