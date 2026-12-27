"""Tags: named groups of items (or blocks, fluids ...) that recipes and other data refer to.

One tag ID can be defined by many files, in mods and in datapacks. Minecraft merges them in load
order, and a file that says ``"replace": true`` throws away what the files before it gave.
"""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rserver.progress import track
from rserver.sources.archives import open_jar
from rserver.sources.datapack import DatapackInfo
from rserver.sources.modpack import ModInfo

# 1.21 writes these folders in the singular; both spellings mean the same kind of tag.
_FOLDER_NAMES = {
    "item": "items",
    "block": "blocks",
    "fluid": "fluids",
    "entity_type": "entity_types",
    "game_event": "game_events",
}
_MAX_NESTING = 3  # a JAR inside a JAR inside a JAR


def canonical_folder(name: str) -> str:
    return _FOLDER_NAMES.get(name, name)


@dataclass(frozen=True, slots=True)
class TagEntry:
    value: str  # "minecraft:stone", or the ID of another tag when ``is_tag``
    is_tag: bool  # written as "#c:ingots"
    required: bool = True  # a missing required tag breaks the whole tag


@dataclass(frozen=True, slots=True)
class TagFile:
    folder: str  # "items", "blocks" ...
    tag_id: str  # "c:ingots/iron"
    source: str  # the JAR path, "<jar>!<inner jar>" or "pack <name>"
    layer: float  # load order: mods first, then datapacks
    replace: bool
    entries: tuple[TagEntry, ...]


@dataclass(frozen=True, slots=True)
class ResolvedTag:
    """A tag after all its files were merged."""

    folder: str
    tag_id: str
    values: dict[str, tuple[str, ...]]  # member -> where it comes from
    files: tuple[TagFile, ...]  # every file that defines the tag, in load order
    references: tuple[str, ...]  # tags this one includes
    missing: tuple[str, ...]  # required references that no scanned source defines
    cycles: tuple[str, ...]  # references that lead back to this tag
    broken: tuple[str, ...]  # required references to tags that cannot load themselves
    discarded: tuple[str, ...]  # sources whose entries a later "replace" threw away


def tag_location(archive_path: str) -> tuple[str, str, str] | None:
    """Split ``data/<ns>/tags/<folder>/<path>.json`` into (namespace, folder, tag path)."""
    parts = archive_path.split("/")
    if (
        len(parts) < 5
        or parts[0] != "data"
        or parts[2] != "tags"
        or not archive_path.endswith(".json")
    ):
        return None
    folder, rest = parts[3], parts[4:]
    if folder == "worldgen" and len(rest) > 1:  # worldgen/biome, worldgen/structure ...
        folder, rest = f"worldgen/{rest[0]}", rest[1:]
    path = "/".join(rest)[: -len(".json")]
    if not parts[1] or not path:
        return None
    return parts[1], canonical_folder(folder), path


def parse_tag(data: Any, *, strict: bool = False) -> tuple[bool, tuple[TagEntry, ...], list[str]]:
    """Read a tag file. Returns ``replace``, the entries, and what was wrong with the file."""
    if not isinstance(data, dict):
        return False, (), ["a tag file must be an object"]
    problems: list[str] = []
    replace, problem = _read_flag(data, "replace", "replace", False, strict)
    if problem:
        problems.append(problem)
    values = data.get("values")
    if not isinstance(values, list):
        problems.append("values must be a list")
        return replace, (), problems
    entries: list[TagEntry] = []
    for index, raw in enumerate(values):
        entry, problem = _parse_entry(raw, f"values[{index}]", strict)
        if entry is not None:
            entries.append(entry)
        if problem:
            problems.append(problem)
    return replace, tuple(entries), problems


def _read_flag(
    data: dict[str, Any], key: str, name: str, default: bool, strict: bool
) -> tuple[bool, str | None]:
    """Read an optional ``true`` or ``false`` the way the game does.

    Before 1.20.5 the game's serialization library ignores an optional field it cannot read and
    uses the default, so the text "true" counts as absent (numbers are accepted). Only a
    difference from what the author appears to have meant is reported. Newer versions are
    strict: there the value is still read as meant, with a warning, so that the file can be
    found and fixed.
    """
    value = data.get(key, default)
    if isinstance(value, bool):
        return value, None
    if not strict and isinstance(value, int | float):
        return int(value) % 256 != 0, None
    meant: bool | None = None
    shown = repr(value)
    if isinstance(value, str) and value.lower() in ("true", "false"):
        meant, shown = value.lower() == "true", f"the text {value!r}"
    elif isinstance(value, int | float):
        meant, shown = value != 0, f"the number {value!r}"
    wrong = f"{name} is {shown}, not true or false"
    if strict:
        return default if meant is None else meant, f"{wrong}: the game may refuse the file"
    if meant == default:
        return default, None
    return default, f"{wrong}: the game ignores it and uses {str(default).lower()}"


def _parse_entry(raw: Any, where: str, strict: bool) -> tuple[TagEntry | None, str | None]:
    required = True
    problem: str | None = None
    if isinstance(raw, dict):
        required, problem = _read_flag(raw, "required", f"{where}.required", True, strict)
        raw = raw.get("id")
    if not isinstance(raw, str) or not raw or any(ch.isspace() for ch in raw):
        return None, f"{where} is not a valid entry"
    if raw.startswith("#"):
        if len(raw) == 1:
            return None, f"{where} is not a valid entry"
        return TagEntry(raw[1:], True, required), problem
    return TagEntry(raw, False, required), problem


class TagIndex:
    """Every tag file found in the mods and the datapacks, and the tags they add up to."""

    def __init__(self) -> None:
        self._files: dict[tuple[str, str], list[TagFile]] = {}
        self._resolved: dict[tuple[str, str], ResolvedTag] = {}
        self.warnings: list[str] = []  # files that could not be read
        self.vanilla_scanned = False  # False: tags of the game are assumed to exist
        self.strict = False

    def add(self, file: TagFile) -> None:
        self._files.setdefault((file.folder, file.tag_id), []).append(file)
        self._resolved.clear()

    def folders(self) -> list[str]:
        return sorted({folder for folder, _ in self._files})

    def tag_ids(self, folder: str) -> list[str]:
        return sorted(tag_id for f, tag_id in self._files if f == folder)

    def files(self, folder: str, tag_id: str) -> list[TagFile]:
        return list(self._files.get((folder, tag_id), []))

    def has(self, folder: str, tag_id: str) -> bool:
        return (folder, tag_id) in self._files

    def resolve(self, folder: str, tag_id: str) -> ResolvedTag | None:
        """The tag with all its files merged, or None when no file defines it."""
        return self._resolve(folder, tag_id, ())

    def merged_entries(self, folder: str, tag_id: str) -> list[TagEntry]:
        """What the files of a tag add up to before references are followed.

        This is the list a single file with ``"replace": true`` would have to contain to give
        the same tag.
        """
        entries: dict[tuple[str, bool], TagEntry] = {}
        for file in self._files.get((folder, tag_id), []):
            if file.replace:
                entries.clear()
            for entry in file.entries:
                entries.setdefault((entry.value, entry.is_tag), entry)
        return list(entries.values())

    def with_file(
        self, folder: str, tag_id: str, source: str, new_file: TagFile | None
    ) -> TagIndex:
        """A copy of the index in which the file of ``source`` is ``new_file`` (or is gone).

        It answers "what would this tag be if I wrote this file?" without writing anything.
        """
        copy = TagIndex()
        copy.vanilla_scanned = self.vanilla_scanned
        copy.strict = self.strict
        copy._files = {key: list(files) for key, files in self._files.items()}
        key = (folder, tag_id)
        kept = [f for f in copy._files.get(key, []) if f.source != source]
        files = sorted([*kept, new_file] if new_file else kept, key=lambda f: f.layer)
        if files:
            copy._files[key] = files
        else:
            copy._files.pop(key, None)
        return copy

    def _resolve(
        self, folder: str, tag_id: str, stack: tuple[tuple[str, str], ...]
    ) -> ResolvedTag | None:
        key = (folder, tag_id)
        files = self._files.get(key)
        if not files:
            return None
        if key in self._resolved:
            return self._resolved[key]

        values: dict[str, list[str]] = {}
        references: list[str] = []
        missing: list[str] = []
        cycles: list[str] = []
        broken: list[str] = []
        discarded: list[str] = []
        contributed: list[str] = []
        for file in files:
            if file.replace:
                discarded.extend(contributed)
                contributed.clear()
                values.clear()
            contributed.append(file.source)
            for entry in file.entries:
                if not entry.is_tag:
                    values.setdefault(entry.value, []).append(file.source)
                    continue
                if entry.value not in references:
                    references.append(entry.value)
                if (folder, entry.value) == key or (folder, entry.value) in stack:
                    cycles.append(entry.value)
                    continue
                inner = self._resolve(folder, entry.value, (*stack, key))
                if inner is None:
                    # Tags of the game live in the server jar: assumed to exist unless it was read.
                    assumed = entry.value.startswith("minecraft:") and not self.vanilla_scanned
                    if entry.required and not assumed:
                        missing.append(entry.value)
                    continue
                if entry.required and (inner.missing or inner.cycles or inner.broken):
                    broken.append(entry.value)
                for member in inner.values:
                    values.setdefault(member, []).append(f"{file.source} via #{entry.value}")
        resolved = ResolvedTag(
            folder,
            tag_id,
            {member: tuple(dict.fromkeys(sources)) for member, sources in values.items()},
            tuple(files),
            tuple(references),
            tuple(dict.fromkeys(missing)),
            tuple(dict.fromkeys(cycles)),
            tuple(dict.fromkeys(broken)),
            tuple(dict.fromkeys(discarded)),
        )
        self._resolved[key] = resolved
        return resolved


@dataclass(frozen=True, slots=True)
class PackTagFile:
    folder: str
    tag_id: str
    archive_path: str  # the path inside the pack


def pack_tag_files(root: Path, pack: DatapackInfo) -> list[PackTagFile]:
    """The tag files of one datapack (a folder or a zip), without reading them."""
    location = root / pack.path
    if pack.kind == "directory":
        data_dir = location / "data"
        names = (
            [f.relative_to(location).as_posix() for f in sorted(data_dir.rglob("*.json"))]
            if data_dir.is_dir()
            else []
        )
    else:
        with zipfile.ZipFile(location) as archive:
            names = archive.namelist()
    found: list[PackTagFile] = []
    for name in names:
        located = tag_location(name)
        if located is not None:
            namespace, folder, path = located
            found.append(PackTagFile(folder, f"{namespace}:{path}", name))
    return found


def scan_tags(
    root: Path,
    mods: Iterable[ModInfo],
    packs: Iterable[DatapackInfo],
    *,
    strict: bool = False,
) -> TagIndex:
    """Read the tag files of every mod JAR (and the JARs inside them) and every datapack."""
    index = TagIndex()
    index.strict = strict
    mods = list(mods)
    index.vanilla_scanned = any(mod.loader == "vanilla" for mod in mods)
    layer = 0
    for mod in track(mods, "Reading tags"):
        layer += 1
        try:
            with open_jar(root, mod.jar_path) as archive:
                _scan_archive(archive, mod.jar_path, index, layer, 0)
        except (OSError, KeyError, zipfile.BadZipFile) as exc:
            index.warnings.append(f"{mod.jar_path}: {exc}")
    for pack in packs:
        layer += 1
        label = f"pack {pack.name}"
        location = root / pack.path
        try:
            if pack.kind == "directory":
                _scan_directory(location, label, index, layer)
            else:
                with zipfile.ZipFile(location) as archive:
                    _scan_archive(archive, label, index, layer, _MAX_NESTING)
        except (OSError, zipfile.BadZipFile) as exc:
            index.warnings.append(f"{label}: {exc}")
    return index


def _scan_archive(
    archive: zipfile.ZipFile, label: str, index: TagIndex, layer: int, depth: int
) -> None:
    for name in archive.namelist():
        if tag_location(name) is not None:
            _add_file(index, label, name, layer, lambda n=name: archive.read(n))
        elif depth < _MAX_NESTING and name.startswith("META-INF/jars/") and name.endswith(".jar"):
            inner_label = f"{label}!{name.rsplit('/', 1)[-1]}"
            try:
                with zipfile.ZipFile(io.BytesIO(archive.read(name))) as inner:
                    _scan_archive(inner, inner_label, index, layer, depth + 1)
            except (OSError, zipfile.BadZipFile) as exc:
                index.warnings.append(f"{inner_label}: {exc}")


def _scan_directory(pack_dir: Path, label: str, index: TagIndex, layer: int) -> None:
    data_dir = pack_dir / "data"
    if not data_dir.is_dir():
        return
    for file in sorted(data_dir.rglob("*.json")):
        relative = file.relative_to(pack_dir).as_posix()
        if tag_location(relative) is not None:
            _add_file(index, label, relative, layer, file.read_bytes)


def _add_file(index: TagIndex, label: str, name: str, layer: int, read: Any) -> None:
    located = tag_location(name)
    if located is None:
        return
    namespace, folder, path = located
    try:
        data = json.loads(read().decode("utf-8-sig"))
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        index.warnings.append(f"{label}: {name}: {exc}")
        return
    replace, entries, problems = parse_tag(data, strict=index.strict)
    index.warnings.extend(f"{label}: {name}: {problem}" for problem in problems)
    index.add(TagFile(folder, f"{namespace}:{path}", label, layer, replace, entries))
