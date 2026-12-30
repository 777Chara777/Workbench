"""Requests about the server directory, its datapacks and the descriptions in use."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from protocol.server_info import (
    DatapackData,
    DatapacksData,
    DatapacksParams,
    FolderData,
    InfoData,
    InfoParams,
    IntegrationData,
    IntegrationsData,
    NoParams,
    PackListData,
    PackListParams,
    PackRecipeData,
    PackRow,
    ValidateData,
    ValidatedFile,
    ValidateParams,
)
from rserver.integrations.loader import IntegrationError, load_builtins, load_integration_file
from rserver.recipes.datapack_state import find_conflicts
from rserver.workspace.project import Project, read_known_items
from rserver.workspace.queries import list_pack


def _folders(project: Project) -> list[FolderData]:
    return [
        FolderData(
            origin=origin,
            path=str(folder),
            files=len(list(folder.glob("*.json"))) if folder.is_dir() else None,
        )
        for origin, folder in project.integration_folders
    ]


def info(project: Project, params: InfoParams) -> InfoData:
    vanilla = project.vanilla
    mods = [mod for mod in project.scan.mods if mod.loader not in ("vanilla", "platform")]
    loaders = Counter(mod.loader for mod in mods if mod.loader != "unknown")
    integrations = project.registry.integrations
    listed, wildcards = read_known_items(project.known_items_file)
    index = project.tag_index if params.full else None
    catalog = project.catalog() if params.full else None
    return InfoData(
        server=str(project.root),
        minecraft_version=project.minecraft_version,
        version_source=project.version_source,
        server_jar=vanilla.mod.jar_path if vanilla else None,
        server_jar_recipes=len(vanilla.mod.recipes) if vanilla else 0,
        mod_count=len(mods),
        loader=loaders.most_common(1)[0][0] if loaders else None,
        recipe_files=sum(len(mod.recipes) for mod in mods),
        world=project.world,
        datapack_count=len(project.datapacks.datapacks),
        integration_count=len(integrations),
        recipe_type_count=sum(len(i.recipe_types) for i in integrations),
        folders=_folders(project),
        known_items_file=str(project.known_items_file),
        known_items=len(listed) + len(wildcards),
        item_tags=len(index.tag_ids("items")) if index else None,
        tag_kinds=len(index.folders()) if index else None,
        items=len(catalog.items) if catalog else None,
        item_namespaces=len(catalog.namespaces) if catalog else None,
    )


def datapacks(project: Project, params: DatapacksParams) -> DatapacksData:
    found = project.datapacks
    classified = project.classify_datapacks() if params.classify else []
    kinds = {(item.pack, item.archive_path): item.kind for item in classified}
    return DatapacksData(
        directory=str(found.datapacks_directory),
        datapacks=[
            DatapackData(
                name=pack.name,
                kind=pack.kind,
                pack_format=pack.pack_format,
                recipes=[
                    PackRecipeData(
                        recipe_id=recipe.recipe_id,
                        kind=kinds.get((pack.name, recipe.archive_path)),
                    )
                    for recipe in pack.recipes
                ],
            )
            for pack in found.datapacks
        ],
        conflicts=find_conflicts(classified),
        warnings=[f"{w.path}: {w.message}" for w in found.warnings],
    )


def pack_list(project: Project, params: PackListParams) -> PackListData:
    listing = list_pack(project, params.pack)
    return PackListData(
        pack=listing.name,
        rows=[PackRow(label=label, id=row_id) for label, row_id in listing.rows],
        problems=list(listing.problems),
    )


def integrations(project: Project, params: NoParams) -> IntegrationsData:
    load = project.integration_load
    rows: list[IntegrationData] = []
    for integration in load.registry.integrations:
        owned = set(load.registry.owned_types(integration))
        rows.append(
            IntegrationData(
                id=integration.id,
                name=integration.name,
                origin=integration.origin,
                source=integration.source,
                recipe_types=sorted(owned),
                replaced_types=sorted(set(integration.recipe_types) - owned),
            )
        )
    return IntegrationsData(
        integrations=rows,
        notes=list(load.notes),
        problems=list(load.problems),
        folders=_folders(project),
    )


def _validate_file(name: str) -> ValidatedFile:
    failed = ValidatedFile(
        path=name,
        ok=False,
        problems=[],
        integration_id=None,
        name=None,
        recipe_types=[],
        replaces={},
    )
    try:
        integration = load_integration_file(Path(name))
    except IntegrationError as exc:
        return failed.model_copy(update={"problems": list(exc.problems)})
    except (OSError, UnicodeDecodeError) as exc:
        return failed.model_copy(update={"problems": [str(exc)]})
    builtin = load_builtins()
    types = sorted(integration.recipe_types)
    replaced = {t: existing.id for t in types if (existing := builtin.integration_for(t))}
    return ValidatedFile(
        path=name,
        ok=True,
        problems=[],
        integration_id=integration.id,
        name=integration.name,
        recipe_types=types,
        replaces=replaced,
    )


def validate(project: Project, params: ValidateParams) -> ValidateData:
    return ValidateData(files=[_validate_file(name) for name in params.files])
