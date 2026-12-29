"""Item IDs, names and icons taken from the assets inside mod JARs.

Nothing is extracted: only the list of files in each JAR and its language files are read.

An item counts as known when a mod's assets give evidence for it: a translation
(``item.<namespace>.<id>`` or ``block.<namespace>.<id>``) or an item model
(``assets/<namespace>/models/item/<id>.json``). A texture alone is not evidence, but it is kept
as the icon of an item that is known.

This is a good approximation, not the game's registry. Fluids and tags have no assets, and
vanilla assets are not inside mod JARs, so the ``minecraft`` namespace is never covered.
"""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from rserver.progress import track
from rserver.sources.archives import open_jar
from rserver.sources.modpack import ModpackScanResult, ScanWarning

DEFAULT_LANG = "en_us"

_NAME = r"[a-z0-9_-]+"
_MODEL = re.compile(rf"^assets/({_NAME})/models/item/({_NAME})\.json$")
_TEXTURE = re.compile(rf"^assets/({_NAME})/textures/item/({_NAME})\.png$")
_LANG_FILE = re.compile(rf"^assets/({_NAME})/lang/([a-z0-9_]+)\.json$")
# "item.create.cogwheel" is a name. "item.create.cogwheel.tooltip" is a tooltip, not an item.
_LANG_KEY = re.compile(rf"^(item|block)\.({_NAME})\.({_NAME})$")


@dataclass(frozen=True, slots=True)
class ItemEntry:
    item_id: str
    name: str | None
    jar_path: str
    sources: tuple[str, ...]
    texture: str | None


@dataclass(frozen=True, slots=True)
class ItemCatalog:
    items: dict[str, ItemEntry]
    namespaces: frozenset[str]
    warnings: tuple[ScanWarning, ...]

    def is_unknown(self, item_id: str) -> bool:
        """True only when the namespace is covered by the assets and the item is not in them."""
        namespace, separator, _ = item_id.partition(":")
        if not separator:
            namespace, item_id = "minecraft", f"minecraft:{item_id}"
        return namespace in self.namespaces and item_id not in self.items

    def search(
        self, query: str = "", *, namespace: str | None = None, limit: int = 0
    ) -> list[ItemEntry]:
        """Items whose ID or name contains ``query``, best matches first. ``limit`` 0: all."""
        needle = query.strip().lower()
        ranked: list[tuple[int, str, ItemEntry]] = []
        for entry in self.items.values():
            if namespace is not None and not entry.item_id.startswith(f"{namespace}:"):
                continue
            path = entry.item_id.partition(":")[2]
            name = (entry.name or "").lower()
            if not needle:
                rank = 3
            elif needle in (entry.item_id, path, name):
                rank = 0
            elif path.startswith(needle) or name.startswith(needle):
                rank = 1
            elif needle in entry.item_id or needle in name:
                rank = 2
            else:
                continue
            ranked.append((rank, entry.item_id, entry))
        ranked.sort(key=lambda row: (row[0], row[1]))
        entries = [entry for _, _, entry in ranked]
        return entries[:limit] if limit > 0 else entries


@dataclass
class _Draft:
    jar_path: str
    name: str | None = None
    sources: set[str] = field(default_factory=set)
    texture: str | None = None


def scan_assets(scan: ModpackScanResult, lang: str = DEFAULT_LANG) -> ItemCatalog:
    """Build the catalog from every mod JAR. When an ID is in several JARs, the first one wins."""
    root = Path(scan.modpack_path)
    drafts: dict[str, _Draft] = {}
    textures: dict[str, str] = {}
    warnings: list[ScanWarning] = []
    for mod in track(scan.mods, "Reading item names"):
        try:
            with open_jar(root, mod.jar_path) as archive:
                _read_jar(archive, mod.jar_path, lang, drafts, textures, warnings)
        except (OSError, KeyError, zipfile.BadZipFile):
            continue
    items: dict[str, ItemEntry] = {}
    for item_id, draft in drafts.items():
        items[item_id] = ItemEntry(
            item_id=item_id,
            name=draft.name,
            jar_path=draft.jar_path,
            sources=tuple(sorted(draft.sources)),
            texture=textures.get(item_id),
        )
    namespaces = frozenset(item_id.partition(":")[0] for item_id in items)
    return ItemCatalog(items, namespaces, tuple(warnings))


def jar_items(root: Path, jar_path: str, lang: str) -> dict[str, ItemEntry]:
    """The items of one JAR, for the game client whose assets are not among the mods."""
    drafts: dict[str, _Draft] = {}
    textures: dict[str, str] = {}
    try:
        with open_jar(root, jar_path) as archive:
            _read_jar(archive, jar_path, lang, drafts, textures, [])
    except (OSError, KeyError, zipfile.BadZipFile):
        return {}
    return {
        item_id: ItemEntry(
            item_id, draft.name, jar_path, tuple(sorted(draft.sources)), textures.get(item_id)
        )
        for item_id, draft in drafts.items()
    }


def _read_jar(
    archive: zipfile.ZipFile,
    jar_path: str,
    lang: str,
    drafts: dict[str, _Draft],
    textures: dict[str, str],
    warnings: list[ScanWarning],
) -> None:
    lang_files: dict[tuple[str, str], str] = {}
    for name in archive.namelist():
        if match := _MODEL.match(name):
            _draft(drafts, f"{match[1]}:{match[2]}", jar_path).sources.add("model")
        elif match := _TEXTURE.match(name):
            textures.setdefault(f"{match[1]}:{match[2]}", name)
        elif match := _LANG_FILE.match(name):
            lang_files[(match[1], match[2])] = name

    languages = tuple(dict.fromkeys((lang, DEFAULT_LANG)))
    found: dict[tuple[str, str, str], str] = {}
    for (namespace, language), path in lang_files.items():
        if language not in languages:
            continue
        try:
            translations = json.loads(archive.read(path).decode("utf-8-sig"))
        except (KeyError, OSError, ValueError, RuntimeError) as exc:
            warnings.append(ScanWarning(f"{jar_path}!{path}", f"cannot read language file: {exc}"))
            continue
        if not isinstance(translations, dict):
            continue
        for key, value in translations.items():
            match = _LANG_KEY.match(key) if isinstance(key, str) else None
            if match and match[2] == namespace and isinstance(value, str):
                found[(language, match[1], f"{namespace}:{match[3]}")] = value

    for item_id in {key[2] for key in found}:
        draft = _draft(drafts, item_id, jar_path)
        for kind in ("item", "block"):
            if any((language, kind, item_id) in found for language in languages):
                draft.sources.add(f"lang_{kind}")
        if draft.name is None:
            draft.name = next(
                (
                    found[(language, kind, item_id)]
                    for language in languages
                    for kind in ("item", "block")
                    if (language, kind, item_id) in found
                ),
                None,
            )


def _draft(drafts: dict[str, _Draft], item_id: str, jar_path: str) -> _Draft:
    return drafts.setdefault(item_id, _Draft(jar_path))
