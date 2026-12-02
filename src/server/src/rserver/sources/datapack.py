"""Discover datapacks in a world folder and the recipe files they contain."""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from rserver.sources.modpack import RecipeFile, ScanWarning, recipe_from_path

PackKind = Literal["directory", "zip"]


@dataclass(frozen=True, slots=True)
class DatapackInfo:
    """One datapack found in the world's datapacks folder."""

    name: str
    path: str
    kind: PackKind
    pack_format: int | None
    recipes: tuple[RecipeFile, ...]


@dataclass(frozen=True, slots=True)
class DatapackScanResult:
    datapacks_directory: str
    datapacks: tuple[DatapackInfo, ...]
    warnings: tuple[ScanWarning, ...]


def scan_datapacks(server_root: str | Path, world_name: str) -> DatapackScanResult:
    """List datapacks in ``<server_root>/<world_name>/datapacks``.

    A missing folder is not an error (a new world has none). Whether a pack is
    enabled is stored in the world data, so every pack found here is reported.
    """
    root = Path(server_root).expanduser().resolve()
    directory = root / world_name / "datapacks"
    if not directory.is_dir():
        return DatapackScanResult(str(directory), (), ())

    packs: list[DatapackInfo] = []
    warnings: list[ScanWarning] = []
    for entry in sorted(directory.iterdir(), key=lambda path: path.name.lower()):
        try:
            if entry.is_dir():
                packs.append(_scan_directory_pack(entry, root))
            elif entry.suffix.lower() == ".zip":
                packs.append(_scan_zip_pack(entry, root))
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            warnings.append(ScanWarning(str(entry.relative_to(root)), str(exc)))

    return DatapackScanResult(str(directory), tuple(packs), tuple(warnings))


def _scan_directory_pack(pack: Path, root: Path) -> DatapackInfo:
    recipes: list[RecipeFile] = []
    data_dir = pack / "data"
    if data_dir.is_dir():
        for file in data_dir.rglob("*.json"):
            recipe = recipe_from_path(file.relative_to(pack).as_posix())
            if recipe is not None:
                recipes.append(recipe)

    meta_file = pack / "pack.mcmeta"
    meta_text = meta_file.read_text(encoding="utf-8-sig") if meta_file.is_file() else None
    return DatapackInfo(
        name=pack.name,
        path=str(pack.relative_to(root)),
        kind="directory",
        pack_format=_read_pack_format(meta_text),
        recipes=tuple(sorted(recipes, key=lambda recipe: recipe.archive_path)),
    )


def _scan_zip_pack(pack: Path, root: Path) -> DatapackInfo:
    with zipfile.ZipFile(pack) as archive:
        names = archive.namelist()
        recipes = [r for name in names if (r := recipe_from_path(name)) is not None]
        meta_text = (
            archive.read("pack.mcmeta").decode("utf-8-sig") if "pack.mcmeta" in names else None
        )
    return DatapackInfo(
        name=pack.name,
        path=str(pack.relative_to(root)),
        kind="zip",
        pack_format=_read_pack_format(meta_text),
        recipes=tuple(sorted(recipes, key=lambda recipe: recipe.archive_path)),
    )


def _read_pack_format(text: str | None) -> int | None:
    if text is None:
        return None
    try:
        value = json.loads(text)["pack"]["pack_format"]
    except (ValueError, KeyError, TypeError):
        return None
    return value if isinstance(value, int) else None
