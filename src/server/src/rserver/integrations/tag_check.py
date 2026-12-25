"""Whether a tag that a recipe needs can be used in the game."""

from __future__ import annotations

from dataclasses import dataclass

from rserver.sources.tags import TagIndex

TAG_KEYS = {"tag": "items", "fluidTag": "fluids"}


@dataclass(frozen=True, slots=True)
class TagChecker:
    index: TagIndex

    def problem(self, folder: str, tag_id: str) -> str | None:
        """What is wrong with the tag, or None when it can be used (or cannot be judged)."""
        tag_id = tag_id if ":" in tag_id else f"minecraft:{tag_id}"
        resolved = self.index.resolve(folder, tag_id)
        if resolved is None:
            if tag_id.startswith("minecraft:") and not self.index.vanilla_scanned:
                return None
            return "no mod or datapack defines this tag"
        if resolved.missing or resolved.cycles or resolved.broken:
            return "this tag cannot load"
        if not resolved.values and not self._hides_game_tags(folder, tag_id, set()):
            return "this tag is empty"
        return None

    def _hides_game_tags(self, folder: str, tag_id: str, seen: set[str]) -> bool:
        """True when members may come from tags of a game that was not read."""
        if self.index.vanilla_scanned or tag_id in seen:
            return False
        seen.add(tag_id)
        resolved = self.index.resolve(folder, tag_id)
        if resolved is None:
            return tag_id.startswith("minecraft:")
        return any(self._hides_game_tags(folder, ref, seen) for ref in resolved.references)
