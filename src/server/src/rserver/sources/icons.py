"""Flat icons of items, read from the mod JARs.

The item's model says which texture is its picture. A block has no flat picture of its own, so
one of its faces stands for it. Nothing is rendered in 3D, and the game's own textures are not
in a server: ``minecraft`` items have an icon only when a client JAR is given.
"""

from __future__ import annotations

import json
import re
import zipfile
from collections.abc import Iterable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

from rserver.progress import track
from rserver.sources.archives import open_jar
from rserver.sources.modpack import ModpackScanResult

_ASSET = re.compile(r"^assets/([a-z0-9_.-]+)/(models|textures)/([a-z0-9_./-]+)\.(json|png)$")
_FACES = ("layer0", "all", "front", "side", "top", "end", "cross", "texture", "particle")
_DEPTH = 8
_SIZE_LIMIT = 256 * 1024


class IconIndex:
    """Where every model and texture is. The files themselves are read on request."""

    def __init__(self, scan: ModpackScanResult, client_jar: str | None = None) -> None:
        self.root = Path(scan.modpack_path)
        self.models: dict[str, tuple[str, str]] = {}  # "mod:item/x" -> (jar, file)
        self.textures: dict[str, tuple[str, str]] = {}
        self._open: tuple[ExitStack, dict[str, zipfile.ZipFile]] | None = None
        jars = [mod.jar_path for mod in scan.mods]
        if client_jar:
            jars.append(client_jar)  # last, so a mod can replace a texture of the game
        for jar_path in track(jars, "Indexing textures"):
            try:
                with open_jar(self.root, jar_path) as archive:
                    self._add(archive.namelist(), jar_path)
            except (OSError, KeyError, zipfile.BadZipFile):
                continue

    def _add(self, names: list[str], jar_path: str) -> None:
        for name in names:
            match = _ASSET.match(name)
            if match and (match[2] == "models") == (match[4] == "json"):
                found = self.models if match[2] == "models" else self.textures
                found.setdefault(f"{match[1]}:{match[3]}", (jar_path, name))

    def _read(self, where: tuple[str, str]) -> bytes | None:
        jar_path, name = where
        try:
            with self._archive(jar_path) as archive:
                if archive.getinfo(name).file_size > _SIZE_LIMIT:
                    return None
                return archive.read(name)
        except (OSError, KeyError, RuntimeError, zipfile.BadZipFile):
            return None

    @contextmanager
    def _archive(self, jar_path: str) -> Iterator[zipfile.ZipFile]:
        """A JAR, kept open while a batch of icons is read: opening one costs far more."""
        if self._open is None:
            with open_jar(self.root, jar_path) as archive:
                yield archive
            return
        stack, archives = self._open
        if jar_path not in archives:
            archives[jar_path] = stack.enter_context(open_jar(self.root, jar_path))
        yield archives[jar_path]

    def _model_textures(self, model_id: str) -> dict[str, str]:
        """The texture variables of a model, with those of its parents."""
        merged: dict[str, str] = {}
        for _ in range(_DEPTH):
            where = self.models.get(model_id)
            data = self._read(where) if where else None
            if data is None:
                break
            try:
                model: Any = json.loads(data.decode("utf-8-sig"))
            except ValueError:
                break
            if not isinstance(model, dict):
                break
            textures = model.get("textures")
            if isinstance(textures, dict):
                for key, value in textures.items():
                    if isinstance(value, str):
                        merged.setdefault(key, value)  # a child overrides its parent
            parent = model.get("parent")
            if not isinstance(parent, str):
                break
            model_id = _full_id(parent)
        return merged

    def texture_of(self, item_id: str) -> str | None:
        namespace, _, path = item_id.partition(":")
        textures = self._model_textures(f"{namespace}:item/{path}")
        for key in (*_FACES, *textures):
            value = textures.get(key)
            for _ in range(_DEPTH):  # "#side" points at another variable
                if value is None or not value.startswith("#"):
                    break
                value = textures.get(value[1:])
            if value and _full_id(value) in self.textures:
                return _full_id(value)
        for folder in ("item", "block"):
            if f"{namespace}:{folder}/{path}" in self.textures:
                return f"{namespace}:{folder}/{path}"
        return None

    def texture(self, texture_id: str) -> bytes | None:
        where = self.textures.get(texture_id)
        return self._read(where) if where else None

    def icons(self, item_ids: Iterable[str]) -> dict[str, bytes]:
        """PNG data of the items that have an icon."""
        found: dict[str, bytes] = {}
        with ExitStack() as stack:
            self._open = (stack, {})
            try:
                for item_id in item_ids:
                    texture = self.texture_of(item_id)
                    data = self._read(self.textures[texture]) if texture else None
                    if data is not None:
                        found[item_id] = data
            finally:
                self._open = None
        return found


def _full_id(reference: str) -> str:
    return reference if ":" in reference else f"minecraft:{reference}"
