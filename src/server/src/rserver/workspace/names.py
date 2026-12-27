"""Names that become file paths must stay inside the datapack."""

from __future__ import annotations


def _is_plain(part: str) -> bool:
    return part not in ("", ".", "..") and "\\" not in part and ":" not in part


def is_pack_name(name: str) -> bool:
    return _is_plain(name) and "/" not in name


def is_resource_id(resource_id: str) -> bool:
    namespace, _, path = resource_id.partition(":")
    return is_pack_name(namespace) and all(_is_plain(part) for part in path.split("/"))


def is_folder(folder: str) -> bool:
    return all(_is_plain(part) for part in folder.split("/"))
