"""Find recipes that mention an item, fluid or tag, working on the raw JSON only.

The input/output label comes from the name of the top-level field a value sits in
(``ingredients`` is an input, ``results`` is an output). That is a heuristic which fits the
common recipe layouts; integrations will replace it with exact rules for each recipe type.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Literal

Role = Literal["input", "output", "other"]

_INPUT_KEYS = frozenset(
    {"ingredient", "ingredients", "input", "inputs", "key", "base", "addition", "template"}
)
# Fields that never name an item: matching them would only produce noise.
_SKIPPED_KEYS = frozenset({"type", "pattern", "group", "category"})


@dataclass(frozen=True, slots=True)
class Mention:
    role: Role
    path: str  # e.g. "results.0.item"
    value: str  # e.g. "minecraft:amethyst_shard"


@dataclass(frozen=True, slots=True)
class SearchHit:
    recipe_id: str
    recipe_type: str | None
    source: str  # the JAR path, or "pack <name>"
    mentions: tuple[Mention, ...]


def role_of(top_key: str) -> Role:
    name = top_key.lower()
    if name.startswith(("result", "output")):
        return "output"
    if name in _INPUT_KEYS:
        return "input"
    return "other"


def unwrap(data: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield the recipe itself, or the recipes inside a ``*:conditional`` wrapper."""
    kind = data.get("type")
    entries = data.get("recipes")
    if isinstance(kind, str) and kind.endswith(":conditional") and isinstance(entries, list):
        for entry in entries:
            inner = entry.get("recipe") if isinstance(entry, dict) else None
            if isinstance(inner, dict):
                yield inner
        return
    yield data


def recipe_type(data: dict[str, Any]) -> str | None:
    """The type of the recipe, looking through a conditional wrapper."""
    for recipe in unwrap(data):
        kind = recipe.get("type")
        if isinstance(kind, str):
            return kind
    return None


def find_mentions(data: dict[str, Any], query: str, *, exact: bool = False) -> list[Mention]:
    needle = query.lower()
    found: list[Mention] = []
    for recipe in unwrap(data):
        for key, value in recipe.items():
            if key in _SKIPPED_KEYS or "conditions" in key.lower():
                continue
            role = role_of(key)
            for path, text in _strings(value, [key]):
                if _matches(text, needle, exact):
                    found.append(Mention(role, ".".join(path), text))
    return found


def search_recipe(
    recipe_id: str,
    source: str,
    data: Any,
    query: str,
    *,
    exact: bool = False,
    role: str = "any",
) -> SearchHit | None:
    """Return a hit when the recipe mentions ``query`` in the wanted role."""
    if not isinstance(data, dict):
        return None
    mentions = find_mentions(data, query, exact=exact)
    if role != "any":
        mentions = [mention for mention in mentions if mention.role == role]
    if not mentions:
        return None
    return SearchHit(recipe_id, recipe_type(data), source, tuple(mentions))


def _matches(text: str, needle: str, exact: bool) -> bool:
    value = text.lower()
    if not exact:
        return needle in value
    if value == needle:
        return True
    # "amethyst_shard" without a namespace means the part after the colon.
    return ":" not in needle and value.partition(":")[2] == needle


def _strings(node: Any, path: list[str]) -> Iterator[tuple[list[str], str]]:
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _strings(value, [*path, str(key)])
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _strings(value, [*path, str(index)])
