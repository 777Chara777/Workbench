"""Adding items to a tag and removing them, written as a file in a datapack.

Adding is easy: a file with ``"replace": false`` and the new values joins the tag. Removing an
item that mods or other packs give is only possible with ``"replace": true`` and the complete
list of what should stay, a snapshot of the tag as it is now. Both are checked by loading the tag
again in memory, so that a change which a later datapack would undo is reported.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rserver.recipes.editing import json_diff
from rserver.sources.suggest import suggest_ids, suggest_items
from rserver.sources.tags import ResolvedTag, TagEntry, TagFile, canonical_folder, parse_tag
from rserver.workspace.export import export_overlay
from rserver.workspace.names import is_folder, is_resource_id
from rserver.workspace.overlay import Override, ResourceKey
from rserver.workspace.project import Project, ProjectError, pack_format_warning

_MEMBER = re.compile(r"^#?([a-z0-9_.-]+:)?[a-z0-9_./-]+$")


@dataclass(frozen=True, slots=True)
class MemberWarning:
    member: str
    message: str
    hints: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TagChange:
    tag_id: str
    folder: str
    pack: str
    added: tuple[str, ...]
    removed: tuple[str, ...]
    already_present: tuple[str, ...]  # add: was in the tag already
    not_found: tuple[str, ...]  # remove: was not in the tag
    flattened: tuple[str, ...]  # tags that were replaced by their members to drop one of them
    snapshot: bool  # the file written has "replace": true and the whole list
    not_effective: dict[str, tuple[str, ...]]  # member -> files that undo the change
    warnings: tuple[MemberWarning, ...]
    diff: tuple[str, ...]
    data: dict[str, Any] | None  # the file as written; None: the file was removed
    written: tuple[Path, ...]
    deleted: tuple[Path, ...]
    unchanged: bool
    pack_format_warning: str | None
    problems: tuple[str, ...]


def _tag_id(text: str) -> str:
    tag_id = text.removeprefix("#")
    if not is_resource_id(tag_id):
        raise ProjectError(f"{text!r} is not a tag ID like mod:name")
    return tag_id


def _folder(name: str) -> str:
    if not is_folder(name):
        raise ProjectError(f"{name!r} is not a kind of tag")
    return canonical_folder(name)


def add_to_tag(
    project: Project,
    tag_id: str,
    members: Sequence[str],
    pack_name: str,
    *,
    folder: str = "items",
    dry_run: bool = False,
) -> TagChange:
    """Add items (``mod:item``) or other tags (``#mod:tag``) to a tag, in a datapack."""
    tag_id = _tag_id(tag_id)
    folder = _folder(folder)
    wanted = _normalize(members)
    session = project.open_pack(pack_name)
    profile = project.profile
    index = project.tag_index
    key = ResourceKey("tag", tag_id, folder)
    resolved = index.resolve(folder, tag_id)
    own = session.overlay.entries.get(key)
    original: dict[str, Any] = dict(own.data) if isinstance(own, Override) else {}

    present = set(resolved.values) if resolved else set()
    included = set(resolved.references) if resolved else set()
    added: list[str] = []
    already: list[str] = []
    for member in wanted:
        is_tag = member.startswith("#")
        name = member.removeprefix("#")
        if (name in included) if is_tag else (name in present):
            already.append(member)
        else:
            added.append(member)

    base = _base(pack_format_warning(session, profile), session.problems)
    if not added:
        return _result(
            tag_id, folder, pack_name, base, already_present=tuple(already), unchanged=True
        )

    raw_values = original.get("values")
    values: list[Any] = list(raw_values) if isinstance(raw_values, list) else []
    values.extend(added)
    strict = project.tag_index.strict
    replace, _, _ = parse_tag(original, strict=strict) if original else (False, (), [])
    data: dict[str, Any] = {"replace": replace, "values": values}
    data.update({k: v for k, v in original.items() if k not in data})

    warnings = _member_warnings(project, folder, added)
    after = _simulate(project, folder, tag_id, pack_name, data)
    not_effective: dict[str, tuple[str, ...]] = {}
    later = _later_replacers(after, project, pack_name)
    for member in added:
        name = member.removeprefix("#")
        present_now = after is not None and (
            name in after.references if member.startswith("#") else name in after.values
        )
        if not present_now:
            not_effective[member] = later

    written, deleted = _apply(project, session, key, data, dry_run=dry_run)
    return _result(
        tag_id,
        folder,
        pack_name,
        base,
        added=tuple(added),
        already_present=tuple(already),
        not_effective=not_effective,
        warnings=warnings,
        diff=_diff(pack_name, original, data),
        data=data,
        written=written,
        deleted=deleted,
    )


def remove_from_tag(
    project: Project,
    tag_id: str,
    members: Sequence[str],
    pack_name: str,
    *,
    folder: str = "items",
    dry_run: bool = False,
) -> TagChange:
    """Remove items or included tags from a tag, in a datapack.

    What only this datapack added is simply taken out of its file. What mods or other packs give
    can only be dropped by writing the whole tag again with ``"replace": true``.
    """
    tag_id = _tag_id(tag_id)
    folder = _folder(folder)
    wanted = _normalize(members)
    session = project.open_pack(pack_name)
    profile = project.profile
    index = project.tag_index
    resolved = index.resolve(folder, tag_id)
    if resolved is None:
        hints = [h.item_id for h in suggest_ids(index.tag_ids(folder), tag_id)]
        message = f"Tag #{tag_id} was not found among the {folder} tags"
        raise ProjectError(message + (f". Did you mean {', '.join(hints)}?" if hints else ""))

    key = ResourceKey("tag", tag_id, folder)
    own = session.overlay.entries.get(key)
    original: dict[str, Any] = dict(own.data) if isinstance(own, Override) else {}
    own_label = f"pack {pack_name}"

    items = [m for m in wanted if not m.startswith("#") and m in resolved.values]
    refs = [
        m.removeprefix("#") for m in wanted if m.startswith("#") and m[1:] in resolved.references
    ]
    not_found = tuple(
        m
        for m in wanted
        if (m not in resolved.values if not m.startswith("#") else m[1:] not in resolved.references)
    )
    base = _base(pack_format_warning(session, profile), session.problems)
    if not items and not refs:
        return _result(tag_id, folder, pack_name, base, not_found=not_found, unchanged=True)

    raw_values = original.get("values")
    simple = (
        isinstance(raw_values, list)
        and all(resolved.values[m] == (own_label,) for m in items)
        and all(_only_included_by(resolved, r, own_label) for r in refs)
    )
    flattened: list[str] = []
    data: dict[str, Any] | None
    if simple and isinstance(raw_values, list):
        dropped = {*items, *(f"#{r}" for r in refs)}
        kept = [raw for raw in raw_values if _raw_text(raw) not in dropped]
        replace, _, _ = parse_tag(original, strict=index.strict)
        data = {**original, "values": kept}
        if not kept and not replace:
            data = None  # nothing left: the file itself goes
    else:
        entries: dict[tuple[str, bool], TagEntry] = {}
        for entry in index.merged_entries(folder, tag_id):
            if not entry.is_tag:
                if entry.value not in items:
                    entries.setdefault((entry.value, False), entry)
            elif entry.value in refs:
                continue
            else:
                inner = index.resolve(folder, entry.value)
                if inner is not None and set(items) & set(inner.values):
                    flattened.append(entry.value)
                    for member in inner.values:
                        if member not in items:
                            entries.setdefault((member, False), TagEntry(member, False))
                else:
                    entries.setdefault((entry.value, True), entry)
        data = {"replace": True, "values": [_entry_json(e) for e in entries.values()]}

    after = _simulate(project, folder, tag_id, pack_name, data)
    not_effective: dict[str, tuple[str, ...]] = {}
    for member in items:
        if after is not None and member in after.values:
            not_effective[member] = after.values[member]
    for ref in refs:
        if after is not None and ref in after.references:
            not_effective[f"#{ref}"] = _later_replacers(after, project, pack_name)

    written, deleted = _apply(project, session, key, data, dry_run=dry_run)
    return _result(
        tag_id,
        folder,
        pack_name,
        base,
        removed=tuple(items) + tuple(f"#{r}" for r in refs),
        not_found=not_found,
        flattened=tuple(dict.fromkeys(flattened)),
        snapshot=not simple,
        not_effective=not_effective,
        diff=_diff(pack_name, original, data),
        data=data,
        written=written,
        deleted=deleted,
    )


# --- helpers ----------------------------------------------------------------------------


def _normalize(members: Sequence[str]) -> list[str]:
    wanted: list[str] = []
    for raw in members:
        text = raw.strip()
        if not _MEMBER.match(text):
            raise ProjectError(f"{raw!r} is not a valid item or tag ID (a tag starts with #)")
        prefix = "#" if text.startswith("#") else ""
        name = text.removeprefix("#")
        member = prefix + (name if ":" in name else f"minecraft:{name}")
        if member not in wanted:
            wanted.append(member)
    if not wanted:
        raise ProjectError("Name at least one item or tag")
    return wanted


def _entry_json(entry: TagEntry) -> str | dict[str, Any]:
    text = f"#{entry.value}" if entry.is_tag else entry.value
    return text if entry.required else {"id": text, "required": False}


def _raw_text(raw: Any) -> str | None:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict) and isinstance(raw.get("id"), str):
        return raw["id"]
    return None


def _only_included_by(resolved: ResolvedTag, reference: str, source: str) -> bool:
    sources = [
        f.source
        for f in resolved.files
        if any(e.is_tag and e.value == reference for e in f.entries)
    ]
    return sources == [source]


def _layer(project: Project, pack_name: str) -> float:
    """Where a datapack loads: after every mod, among the packs by name (the world decides).

    A pack that does not exist yet sits between its neighbours, so that it does not move them.
    """
    mods = len(project.scan.mods)
    packs = sorted(project.pack_names, key=str.lower)
    if pack_name in packs:
        return mods + 1 + packs.index(pack_name)
    before = sum(1 for name in packs if name.lower() < pack_name.lower())
    return mods + before + 0.5


def _simulate(
    project: Project, folder: str, tag_id: str, pack_name: str, data: dict[str, Any] | None
) -> ResolvedTag | None:
    """The tag as it would be after loading, with this pack's file as ``data``."""
    source = f"pack {pack_name}"
    new_file = None
    if data is not None:
        replace, entries, _ = parse_tag(data)
        new_file = TagFile(folder, tag_id, source, _layer(project, pack_name), replace, entries)
    return project.tag_index.with_file(folder, tag_id, source, new_file).resolve(folder, tag_id)


def _later_replacers(
    after: ResolvedTag | None, project: Project, pack_name: str
) -> tuple[str, ...]:
    if after is None:
        return ()
    layer = _layer(project, pack_name)
    return tuple(f.source for f in after.files if f.replace and f.layer > layer)


def _member_warnings(
    project: Project, folder: str, members: list[str]
) -> tuple[MemberWarning, ...]:
    warnings: list[MemberWarning] = []
    index = project.tag_index
    for member in members:
        if member.startswith("#"):
            name = member[1:]
            if not index.has(folder, name) and not name.startswith("minecraft:"):
                hints = tuple(h.item_id for h in suggest_ids(index.tag_ids(folder), name))
                warnings.append(MemberWarning(member, "no scanned source defines this tag", hints))
        elif folder == "items":
            catalog = project.catalog()
            if catalog.is_unknown(member):
                hints = tuple(h.describe() for h in suggest_items(catalog, member))
                message = "no mod assets define this item (a typo?)"
                warnings.append(MemberWarning(member, message, hints))
    return tuple(warnings)


def _diff(pack_name: str, before: dict[str, Any], after: dict[str, Any] | None) -> tuple[str, ...]:
    return tuple(json_diff(before, after or {}, f"{pack_name} (now)", f"{pack_name} (new)"))


def _apply(
    project: Project,
    session: Any,
    key: ResourceKey,
    data: dict[str, Any] | None,
    *,
    dry_run: bool,
) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    if dry_run:
        return (), ()
    session.overlay.set(key, Override(data) if data is not None else None)
    result = export_overlay(session.overlay, session.directory, project.profile, "empty_object")
    project.refresh()
    return result.written, result.deleted


@dataclass(frozen=True, slots=True)
class _Base:
    pack_format_warning: str | None
    problems: tuple[str, ...]


def _base(warning: str | None, problems: list[str]) -> _Base:
    return _Base(warning, tuple(problems))


def _result(
    tag_id: str,
    folder: str,
    pack: str,
    base: _Base,
    *,
    added: tuple[str, ...] = (),
    removed: tuple[str, ...] = (),
    already_present: tuple[str, ...] = (),
    not_found: tuple[str, ...] = (),
    flattened: tuple[str, ...] = (),
    snapshot: bool = False,
    not_effective: dict[str, tuple[str, ...]] | None = None,
    warnings: tuple[MemberWarning, ...] = (),
    diff: tuple[str, ...] = (),
    data: dict[str, Any] | None = None,
    written: tuple[Path, ...] = (),
    deleted: tuple[Path, ...] = (),
    unchanged: bool = False,
) -> TagChange:
    return TagChange(
        tag_id,
        folder,
        pack,
        added,
        removed,
        already_present,
        not_found,
        flattened,
        snapshot,
        not_effective or {},
        warnings,
        diff,
        data,
        written,
        deleted,
        unchanged,
        base.pack_format_warning,
        base.problems,
    )
