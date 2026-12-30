"""What each status means and how it looks, for the console and the window alike."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from enum import Enum
from typing import TextIO


class Role(Enum):
    ERROR = "error"  # will not work in the game
    WARNING = "warning"  # may not work, or needs a look
    FIXED = "fixed"  # written, repaired, added
    CLEAN = "clean"  # nothing wrong
    OVERRIDDEN = "overridden"  # a datapack stands in front of the mod
    DISABLED = "disabled"  # switched off on purpose
    MUTED = "muted"  # secondary, or nothing is known about it


@dataclass(frozen=True, slots=True)
class Style:
    rgb: tuple[int, int, int]
    ansi: str  # parameters of the terminal's "select graphic rendition"


STYLES: dict[Role, Style] = {
    Role.ERROR: Style((235, 110, 100), "31"),
    Role.WARNING: Style((240, 170, 60), "33"),
    Role.FIXED: Style((90, 200, 220), "36"),
    Role.CLEAN: Style((130, 210, 130), "32"),
    Role.OVERRIDDEN: Style((190, 150, 240), "35"),
    Role.DISABLED: Style((120, 120, 130), "90"),
    Role.MUTED: Style((150, 150, 160), "2"),
}

# The words the program uses for statuses, kinds of problems and changes.
STATUS_ROLES: dict[str, Role] = {
    "clean": Role.CLEAN,
    "issues": Role.WARNING,
    "undescribed": Role.MUTED,
    "disabled": Role.DISABLED,
    "none": Role.MUTED,
    "added": Role.OVERRIDDEN,
    "replaced": Role.OVERRIDDEN,
    "custom": Role.OVERRIDDEN,
    "invalid": Role.ERROR,
    "unknown_id": Role.ERROR,
    "bad_tag": Role.ERROR,
    "undeclared": Role.WARNING,
}


def role_of(status: str) -> Role:
    return STATUS_ROLES.get(status, Role.MUTED)


def diff_role(line: str) -> Role:
    if line.startswith("+"):
        return Role.FIXED
    return Role.ERROR if line.startswith("-") else Role.MUTED


def _terminal_takes_ansi(stream: TextIO) -> bool:
    if os.name != "nt":
        return True
    # The old Windows console shows the codes as text until it is told otherwise.
    try:
        import ctypes
        import msvcrt

        kernel = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = msvcrt.get_osfhandle(stream.fileno())  # type: ignore[attr-defined]
        mode = ctypes.c_uint32()
        if not kernel.GetConsoleMode(ctypes.c_void_p(handle), ctypes.byref(mode)):
            return "TERM" in os.environ  # a terminal that is not a Windows console
        return bool(kernel.SetConsoleMode(ctypes.c_void_p(handle), mode.value | 0x0004))
    except (OSError, AttributeError, ImportError):
        return False


def color_enabled(stream: TextIO) -> bool:
    """Only for an interactive terminal, and never when NO_COLOR is set (no-color.org)."""
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    isatty = getattr(stream, "isatty", None)
    return bool(isatty and isatty()) and _terminal_takes_ansi(stream)


def paint(text: str, role: Role, stream: TextIO | None = None) -> str:
    """``text`` in the colour of the role, if ``stream`` (stdout by default) shows colours."""
    if not color_enabled(stream or sys.stdout):
        return text
    return f"\x1b[{STYLES[role].ansi}m{text}\x1b[0m"
