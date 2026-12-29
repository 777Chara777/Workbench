"""Typed requests over either transport."""

from __future__ import annotations

import threading
from typing import Any

from protocol.assets import ASSETS_DOWNLOAD, ASSETS_STATUS, ASSETS_USE, AssetsData
from protocol.changes import (
    CHECK_FIX,
    RECIPES_DISABLE,
    RECIPES_EDIT,
    RECIPES_RESTORE,
    SERVER_RELOAD,
    TAGS_ADD,
    TAGS_REMOVE,
    DisableData,
    EditData,
    FixData,
    ReloadData,
    RestoreData,
    TagEditData,
)
from protocol.check import CHECK_RUN, CheckData
from protocol.envelope import Request
from protocol.icons import ICONS_GET, IconsData
from protocol.items import ITEMS_SEARCH, ItemSearchData
from protocol.modpack import MODPACK_SCAN, ModpackScanData
from protocol.recipes import (
    RECIPE_FIND,
    RECIPE_LIST,
    RECIPE_SHOW,
    RecipeFindData,
    RecipeListData,
    RecipeShowData,
)
from protocol.tags import TAGS_LIST, TAGS_SHOW, TagListData, TagShowData
from protocol.templates import TEMPLATES_GET, TemplateData
from rclient.transport import OnProgress, Transport


class SessionError(Exception):
    """The server refused a request; the message can be shown as it is."""


class Session:
    def __init__(self, transport: Transport) -> None:
        self._transport = transport
        self._lock = threading.Lock()  # icons are asked for from a second thread

    def _ask(
        self, kind: str, payload: dict[str, Any], on_progress: OnProgress | None
    ) -> dict[str, Any]:
        with self._lock:
            response = self._transport.send(Request(type=kind, payload=payload), on_progress)
        if response.error is not None:
            raise SessionError(response.error.message)
        return response.payload

    def open(self, path: str, on_progress: OnProgress | None = None) -> ModpackScanData:
        payload = {"modpack_path": path}
        return ModpackScanData.model_validate(self._ask(MODPACK_SCAN, payload, on_progress))

    def recipes(
        self, filters: dict[str, Any], on_progress: OnProgress | None = None
    ) -> RecipeListData:
        return RecipeListData.model_validate(self._ask(RECIPE_LIST, filters, on_progress))

    def show(self, recipe_id: str) -> RecipeShowData:
        payload = {"recipe_id": recipe_id}
        return RecipeShowData.model_validate(self._ask(RECIPE_SHOW, payload, None))

    def find(self, item: str, role: str) -> RecipeFindData:
        payload = {"item": item, "role": role, "limit": 100}
        return RecipeFindData.model_validate(self._ask(RECIPE_FIND, payload, None))

    def tag(self, tag_id: str, folder: str) -> TagShowData:
        payload = {"tag_id": tag_id, "kind": folder}
        return TagShowData.model_validate(self._ask(TAGS_SHOW, payload, None))

    def disable(
        self,
        recipe_id: str,
        pack: str,
        *,
        dry_run: bool = False,
        force: bool = False,
        reload: bool = False,
    ) -> DisableData:
        payload = {
            "recipe_ids": [recipe_id],
            "pack": pack,
            "dry_run": dry_run,
            "force": force,
            "reload": reload,
        }
        return DisableData.model_validate(self._ask(RECIPES_DISABLE, payload, None))

    def restore(
        self, recipe_id: str, pack: str, *, dry_run: bool = False, reload: bool = False
    ) -> RestoreData:
        payload = {"recipe_ids": [recipe_id], "pack": pack, "dry_run": dry_run, "reload": reload}
        return RestoreData.model_validate(self._ask(RECIPES_RESTORE, payload, None))

    def edit(
        self,
        recipe_id: str,
        edits: list[dict[str, str]],
        pack: str,
        *,
        dry_run: bool = False,
        reload: bool = False,
    ) -> EditData:
        payload = {
            "recipe_id": recipe_id,
            "edits": edits,
            "pack": pack,
            "dry_run": dry_run,
            "reload": reload,
        }
        return EditData.model_validate(self._ask(RECIPES_EDIT, payload, None))

    def change_tag(
        self,
        tag_id: str,
        folder: str,
        member: str,
        pack: str,
        *,
        adding: bool,
        dry_run: bool = False,
        reload: bool = False,
    ) -> TagEditData:
        payload = {
            "tag_id": tag_id,
            "kind": folder,
            "members": [member],
            "pack": pack,
            "dry_run": dry_run,
            "reload": reload,
        }
        kind = TAGS_ADD if adding else TAGS_REMOVE
        return TagEditData.model_validate(self._ask(kind, payload, None))

    def check(self, on_progress: OnProgress | None = None) -> CheckData:
        return CheckData.model_validate(self._ask(CHECK_RUN, {}, on_progress))

    def fix(
        self, pack: str, *, unsafe: bool = False, dry_run: bool = False, reload: bool = False
    ) -> FixData:
        payload = {"pack": pack, "unsafe_fixes": unsafe, "dry_run": dry_run, "reload": reload}
        return FixData.model_validate(self._ask(CHECK_FIX, payload, None))

    def reload_game(self) -> ReloadData:
        return ReloadData.model_validate(self._ask(SERVER_RELOAD, {}, None))

    def search_items(self, query: str) -> ItemSearchData:
        payload = {"query": query, "limit": 50}
        return ItemSearchData.model_validate(self._ask(ITEMS_SEARCH, payload, None))

    def search_tags(self, query: str, folder: str) -> TagListData:
        payload = {"query": query, "kind": folder, "limit": 500}
        return TagListData.model_validate(self._ask(TAGS_LIST, payload, None))

    def icons(self, item_ids: list[str]) -> IconsData:
        payload = {"item_ids": item_ids}
        return IconsData.model_validate(self._ask(ICONS_GET, payload, None))

    def assets(self) -> AssetsData:
        return AssetsData.model_validate(self._ask(ASSETS_STATUS, {}, None))

    def use_client_jar(self, path: str) -> AssetsData:
        return AssetsData.model_validate(self._ask(ASSETS_USE, {"path": path}, None))

    def download_client(self, on_progress: OnProgress | None = None) -> AssetsData:
        return AssetsData.model_validate(self._ask(ASSETS_DOWNLOAD, {}, on_progress))

    def template(self, recipe_type: str) -> TemplateData:
        payload = {"recipe_type": recipe_type}
        return TemplateData.model_validate(self._ask(TEMPLATES_GET, payload, None))
