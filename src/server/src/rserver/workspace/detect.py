"""Guess loader, Minecraft version and world folder of a server directory."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from rserver.sources.modpack import ModpackScanResult


def detect_loader(scan: ModpackScanResult) -> str:
    counts = Counter(mod.loader for mod in scan.mods if mod.loader != "unknown")
    return counts.most_common(1)[0][0] if counts else "vanilla"


def detect_minecraft_version(root: Path) -> str | None:
    try:
        text = (root / "logs" / "latest.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r"Starting minecraft server version (\S+)", text)
    return match.group(1) if match else None


def find_world_name(root: Path) -> str:
    try:
        lines = (root / "server.properties").read_text(encoding="utf-8").splitlines()
    except OSError:
        return "world"
    for line in lines:
        key, separator, value = line.partition("=")
        if separator and key.strip() == "level-name":
            return value.strip() or "world"
    return "world"
