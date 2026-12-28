"""Which items or tags fit what is being typed, and whether it exists. No window code here."""

from __future__ import annotations

from dataclasses import dataclass

from rclient.session import Session

SHOWN = 6
_MINIMUM = 2


@dataclass(frozen=True, slots=True)
class Match:
    value: str  # what goes into the field
    label: str


@dataclass(frozen=True, slots=True)
class Advice:
    matches: tuple[Match, ...]
    found: bool | None  # None: it cannot be told
    note: str


def advise(session: Session, key: str, typed: str) -> Advice:
    """``key`` is "item", "tag", "fluid" or "fluidTag"; a leading "#" also means a tag."""
    text = typed.strip().lower()
    hashed = text.startswith("#")
    text = text.removeprefix("#")
    if len(text) < _MINIMUM:
        return Advice((), None, "")
    if hashed or key in ("tag", "fluidTag"):
        return _tags(session, "fluids" if key == "fluidTag" else "items", text, hashed)
    return _items(session, key, text)


def _items(session: Session, key: str, text: str) -> Advice:
    data = session.search_items(text)
    matches = tuple(
        Match(item.item_id, f"{item.item_id}  {item.name}" if item.name else item.item_id)
        for item in data.items[:SHOWN]
    )
    exact = next((item for item in data.items if item.item_id == text), None)
    if exact:
        return Advice((), True, f"Found: {exact.name or exact.item_id}")
    # Fluids have no list of their own, and a namespace without assets cannot be judged.
    namespace, colon, _ = text.partition(":")
    if key == "fluid" or (colon and namespace not in data.namespaces):
        return Advice(matches, None, "Cannot tell whether this exists")
    return Advice(matches, False, "No such item" if colon else "Choose an item or type mod:name")


def _tags(session: Session, folder: str, text: str, hashed: bool) -> Advice:
    data = session.search_tags(text, folder)
    prefix = "#" if hashed else ""
    ids = [tag.tag_id for tag in data.tags]
    if text in ids:
        count = data.tags[ids.index(text)].values
        return Advice((), True, f"Found: tag with {count} direct entries")
    matches = tuple(Match(prefix + tag_id, "#" + tag_id) for tag_id in ids[:SHOWN])
    return Advice(matches, False, "No such tag")
