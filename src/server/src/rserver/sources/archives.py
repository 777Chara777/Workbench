"""Open JARs, including a JAR that sits inside another one.

A path such as ``server.jar!minecraft-server`` means: open ``server.jar`` and then the Minecraft
server JAR bundled in it (Minecraft 1.18 and newer ship the server that way). Any other text after
``!`` is the path of a JAR inside the archive, as with Fabric API's nested modules.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Generator
from contextlib import ExitStack, contextmanager
from pathlib import Path

BUNDLED_SERVER = "minecraft-server"


def bundled_server_path(archive: zipfile.ZipFile) -> str | None:
    """The path of the server JAR inside a bundler JAR, or None when it is not a bundler."""
    names = archive.namelist()
    if "META-INF/versions.list" in names:
        text = archive.read("META-INF/versions.list").decode("utf-8", errors="replace")
        for line in text.splitlines():
            parts = line.split("\t")
            if len(parts) >= 3 and parts[2].endswith(".jar"):
                path = f"META-INF/versions/{parts[2]}"
                if path in names:
                    return path
    inner = [n for n in names if n.startswith("META-INF/versions/") and n.endswith(".jar")]
    return inner[0] if inner else None


@contextmanager
def open_jar(root: Path, jar_path: str) -> Generator[zipfile.ZipFile, None, None]:
    """Open ``jar_path`` (relative to ``root``, or absolute), following ``!`` into inner JARs."""
    outer, *inner_names = jar_path.split("!")
    with ExitStack() as stack:
        archive = stack.enter_context(zipfile.ZipFile(root / outer))
        for name in inner_names:
            path = bundled_server_path(archive) if name == BUNDLED_SERVER else name
            if path is None:
                raise KeyError(f"{outer} does not contain a bundled Minecraft server")
            archive = stack.enter_context(zipfile.ZipFile(io.BytesIO(archive.read(path))))
        yield archive
