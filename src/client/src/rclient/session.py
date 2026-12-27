"""Typed requests over either transport."""

from __future__ import annotations

from typing import Any

from protocol.envelope import Request
from protocol.modpack import MODPACK_SCAN, ModpackScanData
from protocol.recipes import (
    RECIPE_LIST,
    RECIPE_SHOW,
    RecipeListData,
    RecipeShowData,
)
from rclient.transport import OnProgress, Transport


class SessionError(Exception):
    """The server refused a request; the message can be shown as it is."""


class Session:
    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    def _ask(
        self, kind: str, payload: dict[str, Any], on_progress: OnProgress | None
    ) -> dict[str, Any]:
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
