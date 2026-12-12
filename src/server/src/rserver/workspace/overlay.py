"""Pending changes, kept as an overlay on top of the original resources."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(frozen=True, slots=True)
class ResourceKey:
    kind: Literal["recipe", "tag"]
    id: str
    folder: str = ""


@dataclass(frozen=True, slots=True)
class Override:
    """Add or replace a resource: this JSON is written to the output pack as is."""

    data: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Disabled:
    """Hide a resource. How that is written depends on the export profile."""


OverlayEntry = Override | Disabled


@dataclass(frozen=True, slots=True)
class Change:
    key: ResourceKey
    before: OverlayEntry | None
    after: OverlayEntry | None


@dataclass
class Overlay:
    entries: dict[ResourceKey, OverlayEntry] = field(default_factory=dict)
    history: list[Change] = field(default_factory=list)

    def set(self, key: ResourceKey, after: OverlayEntry | None) -> Change:
        change = Change(key, self.entries.get(key), after)
        self._write(key, after)
        self.history.append(change)
        return change

    def undo(self) -> Change | None:
        if not self.history:
            return None
        change = self.history.pop()
        self._write(change.key, change.before)
        return change

    def _write(self, key: ResourceKey, entry: OverlayEntry | None) -> None:
        if entry is None:
            self.entries.pop(key, None)
        else:
            self.entries[key] = entry
