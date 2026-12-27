"""What the recipe list shows: the filters and the page. No window code here."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from protocol.recipes import RecipeListData

ANY = "any"
PAGE_SIZE = 100
STATUSES = ("clean", "issues", "undescribed", "disabled")
CHANGES = ("none", "added", "replaced", "disabled")


@dataclass
class Browser:
    query: str = ""
    status: str = ANY
    namespace: str = ANY
    recipe_type: str = ANY
    change: str = ANY
    offset: int = 0
    total: int = 0

    def set_filter(self, name: str, value: str) -> None:
        setattr(self, name, value)
        self.offset = 0

    def reset(self) -> None:
        self.query = ""
        self.status = self.namespace = self.recipe_type = self.change = ANY
        self.offset = self.total = 0

    def params(self) -> dict[str, Any]:
        chosen = {
            "status": self.status,
            "namespace": self.namespace,
            "recipe_type": self.recipe_type,
            "change": self.change,
        }
        params: dict[str, Any] = {k: v for k, v in chosen.items() if v != ANY}
        if self.query.strip():
            params["query"] = self.query.strip()
        return {**params, "offset": self.offset, "limit": PAGE_SIZE}

    def turn(self, pages: int) -> bool:
        """Move by whole pages. False when there is no such page."""
        offset = self.offset + pages * PAGE_SIZE
        if not 0 <= offset < self.total:
            return False
        self.offset = offset
        return True

    def received(self, data: RecipeListData) -> str:
        self.total = data.total
        if not data.recipes:
            return "No recipes match"
        return f"{data.offset + 1}-{data.offset + len(data.recipes)} of {data.total}"


def options(counts: dict[str, int]) -> list[str]:
    return [ANY, *sorted(counts)]
