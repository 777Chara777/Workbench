"""A server directory opened for work: its mods, datapacks, descriptions and item catalog.

Everything here is about reading and about holding state. It never prints, so the command line,
the protocol and later the window can all use it.
"""

from __future__ import annotations

import dataclasses
import os
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

from rserver.integrations.loader import RegistryLoad, load_registry, user_integrations_dir
from rserver.integrations.registry import IntegrationRegistry
from rserver.recipes.datapack_state import PackRecipe, classify_pack_recipes, read_pack_json
from rserver.recipes.lookup import find_jar_recipes, iter_jar_recipe_json, read_jar_recipe
from rserver.sources.assets import DEFAULT_LANG, ItemCatalog, ItemEntry, jar_items, scan_assets
from rserver.sources.client_jar import ClientJar, find_client_jar
from rserver.sources.datapack import DatapackInfo, DatapackScanResult, scan_datapacks
from rserver.sources.icons import IconIndex
from rserver.sources.modpack import (
    ModpackScanError,
    ModpackScanResult,
    scan_loader_jar,
    scan_modpack,
)
from rserver.sources.tags import TagIndex, scan_tags
from rserver.sources.vanilla import VanillaJar, find_vanilla, vanilla_item_ids
from rserver.templates.loader import Templates, load_templates
from rserver.versions import PROFILES, VersionProfile
from rserver.workspace.detect import detect_loader, detect_minecraft_version, find_world_name
from rserver.workspace.loader import load_overlay
from rserver.workspace.names import is_pack_name
from rserver.workspace.overlay import Overlay


class ProjectError(Exception):
    """Something the user can fix (a wrong path, an unknown pack ...). The message says what."""


@dataclass(frozen=True, slots=True)
class RecipeFileData:
    """One recipe file as it was read: where it lives and what is in it."""

    recipe_id: str
    source: str  # the JAR path, or "pack <name>"
    data: Any


@dataclass(frozen=True, slots=True)
class RecipeSource:
    """A recipe ID as one particular source defines it (``error`` is set when it was unreadable)."""

    label: str
    data: Any
    error: str | None = None


@dataclass
class PackSession:
    """A datapack opened for changes: what is in it now and where its files go."""

    name: str
    directory: Path
    overlay: Overlay
    existing: DatapackInfo | None  # None: the pack does not exist yet
    problems: list[str]  # files in it that could not be read


class Project:
    def __init__(
        self,
        root: str | Path,
        *,
        world: str | None = None,
        mc_version: str | None = None,
        registry: IntegrationRegistry | None = None,
        vanilla_jar: str | Path | None = None,
    ) -> None:
        self.root = Path(root)
        self._world = world
        self._mc_version = mc_version
        self._registry = registry
        self._vanilla_jar = vanilla_jar or os.environ.get("WORKBENCH_VANILLA_JAR") or None
        self._catalogs: dict[str, ItemCatalog] = {}

    @classmethod
    def open(cls, root: str | Path, **options: Any) -> Project:
        """Open a server directory. A path that is not a directory is an error."""
        if not Path(root).is_dir():
            raise ProjectError(f"Not a directory: {root}")
        return cls(root, **options)

    # --- what is on disk ---------------------------------------------------------------

    @property
    def world(self) -> str:
        return self._world or find_world_name(self.root)

    @cached_property
    def vanilla(self) -> VanillaJar | None:
        """The Minecraft server JAR, when it can be found (see ``WORKBENCH_VANILLA_JAR``)."""
        return find_vanilla(self.root, self._vanilla_jar)

    @cached_property
    def scan(self) -> ModpackScanResult:
        """The mods, with the game itself in front of them when its server JAR was found."""
        try:
            scanned = scan_modpack(self.root)
        except ModpackScanError as exc:
            raise ProjectError(str(exc)) from exc
        game = self.vanilla.mod if self.vanilla else None
        loader = scan_loader_jar(self.root)
        if game and loader:
            # Where the loader has its own version of a recipe of the game, that one is used.
            replaced = {recipe.recipe_id for recipe in loader.recipes}
            kept = tuple(r for r in game.recipes if r.recipe_id not in replaced)
            game = dataclasses.replace(game, recipes=kept)
        first = [mod for mod in (game, loader) if mod]
        return dataclasses.replace(scanned, mods=(*first, *scanned.mods))

    @cached_property
    def datapacks(self) -> DatapackScanResult:
        return scan_datapacks(self.root, self.world)

    @cached_property
    def base_ids(self) -> set[str]:
        """Recipe IDs found in the mod JARs."""
        return {recipe.recipe_id for mod in self.scan.mods for recipe in mod.recipes}

    @property
    def integration_folders(self) -> list[tuple[str, Path]]:
        """Where descriptions of your own are read from, the most specific place last."""
        return [
            ("user folder", user_integrations_dir()),
            ("server folder", self.root / "workbench" / "integrations"),
        ]

    @cached_property
    def integration_load(self) -> RegistryLoad:
        if self._registry is not None:
            return RegistryLoad(self._registry)
        return load_registry(self.integration_folders, self.minecraft_version)

    @property
    def registry(self) -> IntegrationRegistry:
        return self.integration_load.registry

    @cached_property
    def tag_index(self) -> TagIndex:
        """Every tag of the mods and the datapacks. Reading them all takes a moment, once."""
        profile = PROFILES.get(self.minecraft_version or "")
        strict = profile is not None and profile.strict_tags
        return scan_tags(self.root, self.scan.mods, self.datapacks.datapacks, strict=strict)

    @property
    def known_items_file(self) -> Path:
        """Items you say exist although no assets show it (``workbench/known_items.txt``)."""
        return self.root / "workbench" / "known_items.txt"

    @cached_property
    def icons(self) -> IconIndex:
        client = self.client_jar
        return IconIndex(self.scan, str(client.path) if client else None)

    @cached_property
    def templates(self) -> Templates:
        # Next to the folders of integrations: ".../integrations" -> ".../templates".
        return load_templates([f.parent / "templates" for _, f in self.integration_folders])

    @cached_property
    def client_jar(self) -> ClientJar | None:
        return find_client_jar(self.root, self.minecraft_version)

    def forget_assets(self) -> None:
        """Another client JAR: names and pictures have to be read again."""
        self.__dict__.pop("client_jar", None)
        self.__dict__.pop("icons", None)
        self._catalogs.clear()

    def catalog(self, lang: str = DEFAULT_LANG) -> ItemCatalog:
        """The items that exist: from assets, from the game's own data and from your list."""
        if lang not in self._catalogs:
            self._catalogs[lang] = self._extend_catalog(scan_assets(self.scan, lang), lang)
        return self._catalogs[lang]

    def _extend_catalog(self, catalog: ItemCatalog, lang: str) -> ItemCatalog:
        items = dict(catalog.items)
        namespaces = set(catalog.namespaces)
        if self.vanilla is not None:
            source = self.vanilla.mod.jar_path
            for item_id in vanilla_item_ids(self.root, self.vanilla):
                if item_id not in items:
                    items[item_id] = ItemEntry(item_id, None, source, ("vanilla_data",), None)
                namespaces.add(item_id.partition(":")[0])
        if self.client_jar is not None:
            client = jar_items(self.root, str(self.client_jar.path), lang)
            for item_id, entry in client.items():
                if not item_id.startswith("minecraft:"):
                    continue
                if item_id in items:
                    items[item_id] = dataclasses.replace(items[item_id], name=entry.name)
                elif "model" in entry.sources:
                    items[item_id] = entry
                    namespaces.add("minecraft")
        if self.vanilla is None and self.client_jar is None:
            # Mods carry a few assets for "minecraft"; that is not the list of its items.
            namespaces.discard("minecraft")
        listed, wildcards = read_known_items(self.known_items_file)
        for item_id in listed:
            if item_id not in items:
                path = str(self.known_items_file)
                items[item_id] = ItemEntry(item_id, None, path, ("known_items",), None)
        namespaces -= wildcards
        return dataclasses.replace(catalog, items=items, namespaces=frozenset(namespaces))

    def refresh(self) -> None:
        """Forget what was read from the datapacks. Call it after files were written."""
        for name in ("datapacks", "pack_recipe_ids", "tag_index"):
            self.__dict__.pop(name, None)

    # --- version and loader --------------------------------------------------------------

    @property
    def minecraft_version(self) -> str | None:
        if self._mc_version:
            return self._mc_version
        logged = detect_minecraft_version(self.root)
        if logged:
            return logged
        return self.vanilla.version if self.vanilla else None

    @property
    def version_source(self) -> str:
        """Where ``minecraft_version`` comes from, for a person who wonders."""
        if self._mc_version:
            return "given"
        if detect_minecraft_version(self.root):
            return "logs/latest.log"
        return "the server jar" if self.vanilla and self.vanilla.version else "unknown"

    @property
    def profile(self) -> VersionProfile:
        version = self.minecraft_version
        profile = PROFILES.get(version or "")
        if profile is None:
            known = ", ".join(PROFILES)
            raise ProjectError(f"Unknown Minecraft version {version!r}. Use --mc-version ({known})")
        return profile

    @property
    def loader(self) -> str:
        return detect_loader(self.scan)

    # --- datapacks -------------------------------------------------------------------------

    @property
    def pack_names(self) -> list[str]:
        return [pack.name for pack in self.datapacks.datapacks]

    def find_pack(self, name: str) -> DatapackInfo | None:
        return next((pack for pack in self.datapacks.datapacks if pack.name == name), None)

    @cached_property
    def pack_recipe_ids(self) -> dict[str, list[str]]:
        """For every recipe ID, the datapacks that define it."""
        found: dict[str, list[str]] = {}
        for pack in self.datapacks.datapacks:
            for recipe in pack.recipes:
                found.setdefault(recipe.recipe_id, []).append(pack.name)
        return found

    def open_pack(self, name: str, *, must_exist: bool = False) -> PackSession:
        """Open a datapack for changes. A pack that does not exist yet starts empty."""
        if not is_pack_name(name):
            raise ProjectError(f"{name!r} is not a datapack folder name")
        existing = self.find_pack(name)
        overlay = Overlay()
        problems: list[str] = []
        if existing is not None:
            if existing.kind != "directory":
                raise ProjectError(
                    f"Datapack {name!r} is a zip file; Workbench only edits folders."
                )
            overlay, problems = load_overlay(self.root, existing)
        elif must_exist:
            available = ", ".join(self.pack_names) or "none"
            raise ProjectError(f"Datapack {name!r} was not found. Available: {available}")
        directory = self.root / self.world / "datapacks" / name
        return PackSession(name, directory, overlay, existing, problems)

    def classify_datapacks(self) -> list[PackRecipe]:
        """What every recipe file in the datapacks does to the recipes below it."""
        return classify_pack_recipes(
            self.root, self.datapacks, self.base_ids, vanilla_known=self.vanilla is not None
        )

    # --- recipes ---------------------------------------------------------------------------

    def iter_recipes(
        self,
        namespace: str | None = None,
        *,
        packs: bool = True,
        include_shadowed: bool = True,
    ) -> Iterator[RecipeFileData]:
        """Every recipe file of the mods and, unless ``packs`` is False, of the datapacks.

        A recipe of a mod is *shadowed* when a datapack defines the same ID: the game loads the
        datapack's version, so the mod's copy never takes effect. ``include_shadowed=False``
        leaves those copies out.
        """

        def wanted(recipe_id: str) -> bool:
            return namespace is None or recipe_id.partition(":")[0] == namespace

        def wanted_in_jar(recipe_id: str) -> bool:
            return wanted(recipe_id) and (include_shadowed or recipe_id not in self.pack_recipe_ids)

        for mod, recipe, data in iter_jar_recipe_json(self.scan, wanted_in_jar):
            yield RecipeFileData(recipe.recipe_id, mod.jar_path, data)
        for pack in self.datapacks.datapacks if packs else ():
            for recipe in pack.recipes:
                if not wanted(recipe.recipe_id):
                    continue
                try:
                    data = read_pack_json(self.root, pack, recipe.archive_path)
                except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                    continue
                yield RecipeFileData(recipe.recipe_id, f"pack {pack.name}", data)

    def read_recipe(self, recipe_id: str) -> list[RecipeSource]:
        """A recipe ID as the mods and the datapacks each define it."""
        sources: list[RecipeSource] = []
        for mod, recipe_file in find_jar_recipes(self.scan, recipe_id):
            try:
                data = read_jar_recipe(self.scan.modpack_path, mod, recipe_file)
            except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
                error = f"could not read {recipe_file.archive_path}: {exc}"
                sources.append(RecipeSource(mod.jar_path, None, error))
            else:
                sources.append(RecipeSource(mod.jar_path, data))
        for pack in self.datapacks.datapacks:
            for recipe_file in pack.recipes:
                if recipe_file.recipe_id != recipe_id:
                    continue
                label = f"pack {pack.name}"
                try:
                    data = read_pack_json(self.root, pack, recipe_file.archive_path)
                except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
                    sources.append(
                        RecipeSource(label, None, f"could not read it from {pack.name}: {exc}")
                    )
                else:
                    sources.append(RecipeSource(label, data))
        return sources


def pack_format_warning(session: PackSession, profile: VersionProfile) -> str | None:
    """A warning when the datapack was made for another Minecraft version than the server's."""
    existing = session.existing
    if existing is not None and existing.pack_format not in (None, profile.pack_format):
        return (
            f"{existing.name} has pack_format {existing.pack_format}, "
            f"Minecraft {profile.name} expects {profile.pack_format}"
        )
    return None


def read_known_items(path: Path) -> tuple[list[str], set[str]]:
    """Read item IDs, one per line. ``mod:*`` is a whole namespace; ``#`` starts a note."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return [], set()
    items: list[str] = []
    wildcards: set[str] = set()
    for line in text.splitlines():
        entry = line.partition("#")[0].strip()
        if not entry:
            continue
        if entry.endswith(":*"):
            wildcards.add(entry[:-2])
        else:
            items.append(entry if ":" in entry else f"minecraft:{entry}")
    return items, wildcards
