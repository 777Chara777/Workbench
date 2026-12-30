"""The window's colours, taken from the palette the console uses."""

from protocol.palette import STYLES, Role, role_of


def color(role: Role) -> tuple[int, int, int]:
    return STYLES[role].rgb


def status_color(status: str) -> tuple[int, int, int]:
    return color(role_of(status))


ERROR = color(Role.ERROR)
WARNING = color(Role.WARNING)
FIXED = color(Role.FIXED)
CLEAN = color(Role.CLEAN)
OVERRIDDEN = color(Role.OVERRIDDEN)
DISABLED = color(Role.DISABLED)
MUTED = color(Role.MUTED)
