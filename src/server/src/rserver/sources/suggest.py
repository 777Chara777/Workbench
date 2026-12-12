"""Suggest the item a mistyped ID probably meant, using the items found in the mod assets."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from rserver.sources.assets import ItemCatalog

SuggestionKind = Literal["typo", "other_mod"]


@dataclass(frozen=True, slots=True)
class Suggestion:
    item_id: str
    kind: SuggestionKind
    distance: int

    def reason(self) -> str:
        if self.kind == "other_mod":
            return "same name in another mod"
        letters = "letter" if self.distance == 1 else "letters"
        return f"{self.distance} {letters} off"

    def describe(self) -> str:
        return f"{self.item_id} ({self.reason()})"


def suggest_items(catalog: ItemCatalog, item_id: str, limit: int = 3) -> list[Suggestion]:
    """Items that ``item_id`` may have been meant to be, most likely first."""
    return suggest_ids(catalog.items, item_id, limit)


def suggest_ids(candidates: Iterable[str], item_id: str, limit: int = 3) -> list[Suggestion]:
    """IDs from ``candidates`` that ``item_id`` may have been meant to be, most likely first.

    Typos in the same mod come first (fewest letters off, then alphabetical), then items with
    the same name in other mods. Names that are too short to guess are left alone.
    """
    namespace, separator, path = item_id.partition(":")
    if not separator or not path:
        return []
    allowed = _allowed_distance(len(path))
    typos: list[Suggestion] = []
    elsewhere: list[Suggestion] = []
    for candidate in candidates:
        candidate_namespace, _, candidate_path = candidate.partition(":")
        if candidate_namespace == namespace:
            distance = _distance(path, candidate_path, allowed)
            if distance:
                typos.append(Suggestion(candidate, "typo", distance))
        elif candidate_path == path:
            elsewhere.append(Suggestion(candidate, "other_mod", 0))
    typos.sort(key=lambda suggestion: (suggestion.distance, suggestion.item_id))
    elsewhere.sort(key=lambda suggestion: suggestion.item_id)
    return (typos + elsewhere)[:limit]


def _allowed_distance(length: int) -> int:
    if length <= 3:
        return 0
    return 1 if length <= 7 else 2


def _distance(a: str, b: str, limit: int) -> int | None:
    """Letters off between two names: substitutions, insertions, deletions and swapped neighbours.

    Returns None when the distance is above ``limit``.
    """
    if limit == 0 or abs(len(a) - len(b)) > limit:
        return None
    before_previous: list[int] = []
    previous = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        current = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                current[j] = min(current[j], before_previous[j - 2] + 1)
        before_previous, previous = previous, current
    distance = previous[len(b)]
    return distance if distance <= limit else None
