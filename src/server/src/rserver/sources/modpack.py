"""Discover mods and recipe JSON files in a Minecraft modpack directory.

The scanner reads JAR central directories and small metadata files only. It does
not extract or modify mod archives.
"""

from __future__ import annotations

import dataclasses
import json
import re
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from rserver.progress import track


@dataclass(frozen=True, slots=True)
class RecipeFile:
    """A recipe JSON file stored inside a mod JAR."""

    recipe_id: str
    archive_path: str


@dataclass(frozen=True, slots=True)
class ModInfo:
    """Basic information discovered for one JAR archive."""

    jar_path: str
    mod_id: str | None
    name: str | None
    version: str | None
    loader: str
    recipes: tuple[RecipeFile, ...]


@dataclass(frozen=True, slots=True)
class ScanWarning:
    """A non-fatal issue encountered while scanning a modpack."""

    path: str
    message: str


@dataclass(frozen=True, slots=True)
class ModpackScanResult:
    """Result of scanning a modpack's mods directory."""

    modpack_path: str
    mods_directory: str
    mods: tuple[ModInfo, ...]
    warnings: tuple[ScanWarning, ...]

    @property
    def recipe_count(self) -> int:
        return sum(len(mod.recipes) for mod in self.mods)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation."""
        return {
            "modpack_path": self.modpack_path,
            "mods_directory": self.mods_directory,
            "mod_count": len(self.mods),
            "recipe_count": self.recipe_count,
            "mods": [
                {
                    **asdict(mod),
                    "recipes": [asdict(recipe) for recipe in mod.recipes],
                }
                for mod in self.mods
            ],
            "warnings": [asdict(warning) for warning in self.warnings],
        }


class ModpackScanError(ValueError):
    """Raised when the supplied directory cannot be scanned as a modpack."""


def scan_modpack(modpack_path: str | Path) -> ModpackScanResult:
    """Scan ``<modpack_path>/mods`` for JARs, mod metadata and recipe JSON.

    Resource files remain inside their original JARs. ``archive_path`` records
    the internal ZIP path so later systems can read or preview them on demand.
    """
    root = Path(modpack_path).expanduser().resolve()
    if not root.is_dir():
        raise ModpackScanError(f"Modpack directory does not exist: {root}")

    mods_dir = root / "mods"
    if not mods_dir.is_dir():
        raise ModpackScanError(f"No 'mods' directory found in modpack: {root}")

    mods: list[ModInfo] = []
    warnings: list[ScanWarning] = []
    jars = sorted(mods_dir.glob("*.jar"), key=lambda path: path.name.lower())
    for jar_path in track(jars, "Scanning mods"):
        try:
            mods.append(_scan_jar(jar_path, root))
        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as exc:
            warnings.append(ScanWarning(str(jar_path.relative_to(root)), str(exc)))

    return ModpackScanResult(
        modpack_path=str(root),
        mods_directory=str(mods_dir),
        mods=tuple(mods),
        warnings=tuple(warnings),
    )


# Forge and NeoForge bring tags and recipes of their own, in a JAR that is not in "mods".
_LOADER_JARS = (
    ("neoforge", "libraries/net/neoforged/neoforge/*/neoforge-*-universal.jar"),
    ("forge", "libraries/net/minecraftforge/forge/*/forge-*-universal.jar"),
)


def scan_loader_jar(modpack_root: Path) -> ModInfo | None:
    """The newest installed loader, or None when the server has no Forge or NeoForge."""
    for mod_id, pattern in _LOADER_JARS:
        jars = sorted(
            modpack_root.glob(pattern),
            key=lambda p: [int(n) for n in re.findall(r"\d+", p.parent.name)],
        )
        if jars:
            try:
                found = _scan_jar(jars[-1], modpack_root)
            except (OSError, zipfile.BadZipFile):
                return None
            return dataclasses.replace(
                found, mod_id=mod_id, version=jars[-1].parent.name, loader="platform"
            )
    return None


def _scan_jar(jar_path: Path, modpack_root: Path) -> ModInfo:
    with zipfile.ZipFile(jar_path) as archive:
        names = archive.namelist()
        fabric = _read_fabric_metadata(archive, names)
        forge = _read_forge_metadata(archive, names)

        if fabric is not None:
            mod_id, name, version = fabric
            loader = "fabric"
        elif forge is not None:
            mod_id, name, version = forge
            loader = "neoforge" if "META-INF/neoforge.mods.toml" in names else "forge"
        else:
            mod_id, name, version = None, None, None
            loader = "unknown"

        recipes = tuple(
            sorted(
                (recipe for name in names if (recipe := recipe_from_path(name)) is not None),
                key=lambda recipe: recipe.archive_path,
            )
        )

    return ModInfo(
        jar_path=str(jar_path.relative_to(modpack_root)),
        mod_id=mod_id,
        name=name,
        version=version,
        loader=loader,
        recipes=recipes,
    )


def _read_fabric_metadata(
    archive: zipfile.ZipFile, names: list[str]
) -> tuple[str, str | None, str | None] | None:
    if "fabric.mod.json" not in names:
        return None
    data = json.loads(archive.read("fabric.mod.json").decode("utf-8"))
    mod_id = data.get("id")
    if not isinstance(mod_id, str) or not mod_id:
        return None
    name = data.get("name")
    version = data.get("version")
    return mod_id, name if isinstance(name, str) else None, _clean_version(version)


def _read_forge_metadata(
    archive: zipfile.ZipFile, names: list[str]
) -> tuple[str, str | None, str | None] | None:
    metadata_path = next(
        (path for path in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml") if path in names),
        None,
    )
    if metadata_path is None:
        return None

    content = archive.read(metadata_path).decode("utf-8", errors="replace")
    mod_block = re.search(r"\[\[mods\]\](.*?)(?=\n\s*\[\[|\Z)", content, re.DOTALL)
    if mod_block is None:
        return None
    block = mod_block.group(1)
    mod_id = _toml_string(block, "modId")
    if not mod_id:
        return None
    name = _toml_string(block, "displayName")
    version = _toml_string(block, "version")
    return mod_id, name, _clean_version(version)


def _toml_string(block: str, key: str) -> str | None:
    match = re.search(rf"^\s*{re.escape(key)}\s*=\s*['\"]([^'\"]*)['\"]", block, re.MULTILINE)
    return match.group(1) if match else None


def _clean_version(value: object) -> str | None:
    if not isinstance(value, str) or not value or value.startswith("${"):
        return None
    return value


_RECIPE_DIRS = ("recipe", "recipes")


def recipe_from_path(archive_path: str) -> RecipeFile | None:
    parts = archive_path.split("/")
    if len(parts) < 4 or parts[0] != "data" or parts[2] not in _RECIPE_DIRS:
        return None
    if not archive_path.endswith(".json"):
        return None

    namespace = parts[1]
    recipe_path = "/".join(parts[3:])[:-5]
    if not namespace or not recipe_path:
        return None
    return RecipeFile(
        recipe_id=f"{namespace}:{recipe_path}",
        archive_path=archive_path,
    )
