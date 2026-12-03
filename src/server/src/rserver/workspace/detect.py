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


def read_properties(root: Path) -> dict[str, str]:
    """Read ``server.properties``. A missing file gives an empty dict."""
    try:
        text = (root / "server.properties").read_text(encoding="utf-8")
    except OSError:
        return {}
    properties: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "!")):
            continue
        key, separator, value = stripped.partition("=")
        if separator:
            # Java escapes some characters in .properties files, e.g. "a\:b" means "a:b".
            properties[key.strip()] = re.sub(r"\\([:=#! \\])", r"\1", value.strip())
    return properties


def find_world_name(root: Path) -> str:
    return read_properties(root).get("level-name") or "world"
