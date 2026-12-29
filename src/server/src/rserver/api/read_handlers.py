"""Read-only requests: parameters in, data out. The handler checks and wraps them."""

from __future__ import annotations

import base64
from collections import Counter
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from protocol.assets import ASSETS_STATUS, AssetsParams
from protocol.check import CHECK_RUN, CheckParams
from protocol.icons import ICONS_GET, IconsData, IconsParams
from protocol.items import ITEMS_SEARCH, ItemSearchData, ItemSearchParams, ItemSummary
from protocol.server_info import (
    DATAPACKS_LIST,
    INFO_GET,
    INTEGRATIONS_LIST,
    INTEGRATIONS_VALIDATE,
    PACK_LIST,
    DatapacksParams,
    InfoParams,
    NoParams,
    PackListParams,
    ValidateParams,
)
from protocol.tags import (
    TAGS_LIST,
    TAGS_SHOW,
    TagEntryData,
    TagFileData,
    TagListData,
    TagListParams,
    TagRow,
    TagShowData,
    TagShowParams,
    TagValue,
)
from protocol.templates import TEMPLATES_GET, TemplateData, TemplateParams
from rserver.api import asset_handlers, check_handlers, server_handlers
from rserver.sources.tags import canonical_folder
from rserver.workspace.project import Project
from rserver.workspace.queries import list_tags, show_tag, similar_tags


class NotFoundError(Exception):
    pass


def _search_items(project: Project, params: ItemSearchParams) -> ItemSearchData:
    catalog = project.catalog(params.lang)
    found = catalog.search(params.query, namespace=params.namespace)
    counts = Counter(item_id.partition(":")[0] for item_id in catalog.items)
    return ItemSearchData(
        total=len(found),
        offset=params.offset,
        limit=params.limit,
        items=[
            ItemSummary(
                item_id=entry.item_id,
                name=entry.name,
                jar_path=entry.jar_path,
                sources=list(entry.sources),
                texture=entry.texture,
            )
            for entry in found[params.offset : params.offset + params.limit]
        ],
        namespaces=dict(counts),
        warnings=[f"{w.path}: {w.message}" for w in catalog.warnings],
    )


def _icons(project: Project, params: IconsParams) -> IconsData:
    found = project.icons.icons(params.item_ids)
    return IconsData(
        icons={item: base64.b64encode(data).decode("ascii") for item, data in found.items()},
        missing=[item for item in params.item_ids if item not in found],
    )


def _template(project: Project, params: TemplateParams) -> TemplateData:
    templates = project.templates
    found = templates.by_type.get(params.recipe_type)
    data = project.icons.texture(found.background.texture) if found else None
    return TemplateData(
        template=found,
        texture=base64.b64encode(data).decode("ascii") if data else None,
        problems=templates.problems,
    )


def _list_tags(project: Project, params: TagListParams) -> TagListData:
    found = list_tags(
        project,
        params.query,
        folder=params.kind,
        namespace=params.namespace,
        only_problems=params.only_problems,
    )
    return TagListData(
        total=len(found),
        offset=params.offset,
        limit=params.limit,
        kind=canonical_folder(params.kind),
        tags=[
            TagRow(tag_id=t.tag_id, files=t.files, values=t.values, problems=t.problems)
            for t in found[params.offset : params.offset + params.limit]
        ],
        kinds=project.tag_index.folders(),
        warnings=list(project.tag_index.warnings),
    )


def _show_tag(project: Project, params: TagShowParams) -> TagShowData:
    tag = show_tag(project, params.tag_id, folder=params.kind)
    if tag is None:
        message = (
            f"Tag {params.tag_id.removeprefix('#')} was not found among the {params.kind} tags"
        )
        hints = similar_tags(project, params.tag_id, folder=params.kind)
        if hints:
            message += f". Did you mean {', '.join(hints)}?"
        raise NotFoundError(message)
    return TagShowData(
        kind=tag.folder,
        tag_id=tag.tag_id,
        values=[TagValue(value=v, sources=list(s)) for v, s in sorted(tag.values.items())],
        files=[
            TagFileData(
                source=file.source,
                replace=file.replace,
                entries=[
                    TagEntryData(value=e.value, is_tag=e.is_tag, required=e.required)
                    for e in file.entries
                ],
            )
            for file in tag.files
        ],
        references=list(tag.references),
        missing=list(tag.missing),
        cycles=list(tag.cycles),
        broken=list(tag.broken),
        discarded=list(tag.discarded),
        warnings=list(project.tag_index.warnings),
    )


ReadHandler = tuple[type[BaseModel], Callable[[Project, Any], BaseModel]]

READ_REQUESTS: dict[str, ReadHandler] = {
    ITEMS_SEARCH: (ItemSearchParams, _search_items),
    TAGS_LIST: (TagListParams, _list_tags),
    TAGS_SHOW: (TagShowParams, _show_tag),
    CHECK_RUN: (CheckParams, check_handlers.run_check),
    ICONS_GET: (IconsParams, _icons),
    TEMPLATES_GET: (TemplateParams, _template),
    ASSETS_STATUS: (AssetsParams, asset_handlers.status),
    INFO_GET: (InfoParams, server_handlers.info),
    DATAPACKS_LIST: (DatapacksParams, server_handlers.datapacks),
    PACK_LIST: (PackListParams, server_handlers.pack_list),
    INTEGRATIONS_LIST: (NoParams, server_handlers.integrations),
    INTEGRATIONS_VALIDATE: (ValidateParams, server_handlers.validate),
}
