"""Edit raw recipe JSON without losing anything that is not edited."""

from __future__ import annotations

import copy
import difflib
import json
from typing import Any


class EditError(ValueError):
    """Raised when an edit cannot be applied."""


def parse_path(text: str) -> list[str]:
    """Split ``results.0.count`` into ``["results", "0", "count"]``."""
    tokens = [part for part in text.split(".") if part]
    if not tokens:
        raise EditError("Empty field path")
    return tokens


def parse_value(text: str) -> Any:
    """Read ``5``, ``0.75``, ``true`` or ``["a"]`` as JSON. Anything else stays a string."""
    try:
        return json.loads(text)
    except ValueError:
        return text


def apply_edits(
    original: dict[str, Any], edits: list[tuple[str, str]]
) -> tuple[dict[str, Any], list[str]]:
    """Return a patched deep copy of ``original`` and the paths that did not exist before.

    The original is never modified. Every field that is not mentioned stays as it was,
    including fields this program knows nothing about.
    """
    patched = copy.deepcopy(original)
    created: list[str] = []
    for path_text, value_text in edits:
        if not _set_path(patched, parse_path(path_text), parse_value(value_text)):
            created.append(path_text)
    return patched, created


def json_diff(
    before: dict[str, Any], after: dict[str, Any], before_name: str, after_name: str
) -> list[str]:
    """A unified diff of two recipes, shown with the same indentation as the files."""
    return list(
        difflib.unified_diff(_dump(before), _dump(after), before_name, after_name, lineterm="", n=2)
    )


def _dump(data: dict[str, Any]) -> list[str]:
    return json.dumps(data, ensure_ascii=False, indent=2).splitlines()


def _set_path(root: dict[str, Any], path: list[str], value: Any) -> bool:
    """Set a value in place. Returns False when a new key was created."""
    node: Any = root
    walked: list[str] = []
    for token in path[:-1]:
        node = _step(node, token, walked)
        walked.append(token)
    last = path[-1]
    if isinstance(node, list):
        node[_index(node, last, walked)] = value
        return True
    if isinstance(node, dict):
        existed = last in node
        node[last] = value
        return existed
    raise EditError(f"Cannot set {last!r}: {_where(walked)} is a plain value")


def _step(node: Any, token: str, walked: list[str]) -> Any:
    if isinstance(node, dict):
        if token not in node:
            raise EditError(f"No field {token!r} in {_where(walked)}")
        return node[token]
    if isinstance(node, list):
        return node[_index(node, token, walked)]
    raise EditError(f"Cannot go into {token!r}: {_where(walked)} is a plain value")


def _index(items: list[Any], token: str, walked: list[str]) -> int:
    try:
        index = int(token)
    except ValueError:
        raise EditError(f"{_where(walked)} is a list, use a number instead of {token!r}") from None
    if not 0 <= index < len(items):
        raise EditError(f"Index {index} is out of range in {_where(walked)} ({len(items)} items)")
    return index


def _where(walked: list[str]) -> str:
    return ".".join(walked) if walked else "the recipe"
