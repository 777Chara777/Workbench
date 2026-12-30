"""The shared palette and when the console uses it."""

import io
from typing import get_args

import pytest

from protocol.palette import STATUS_ROLES, STYLES, Role, color_enabled, diff_role, paint
from protocol.recipes import RecipeChange, RecipeStatus
from rclient import theme
from rserver.integrations.check import IssueKind


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True

    def fileno(self) -> int:
        return 1


@pytest.fixture(autouse=True)
def plain_environment(monkeypatch) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("TERM", raising=False)
    monkeypatch.setattr("protocol.palette._terminal_takes_ansi", lambda stream: True)


def test_colors_are_for_terminals_only() -> None:
    assert paint("x", Role.ERROR, _Terminal()) == "\x1b[31mx\x1b[0m"
    assert paint("x", Role.ERROR, io.StringIO()) == "x"


@pytest.mark.parametrize(("name", "value"), [("NO_COLOR", "1"), ("TERM", "dumb")])
def test_the_environment_can_switch_colors_off(monkeypatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)

    assert not color_enabled(_Terminal())


def test_an_empty_no_color_is_not_set(monkeypatch) -> None:
    monkeypatch.setenv("NO_COLOR", "")

    assert color_enabled(_Terminal())


def test_every_status_of_the_program_has_a_role() -> None:
    words = [*get_args(RecipeStatus), *get_args(RecipeChange), *get_args(IssueKind)]

    assert [word for word in words if word not in STATUS_ROLES] == []
    assert set(STYLES) == set(Role)


def test_the_window_uses_the_same_palette() -> None:
    assert theme.status_color("replaced") == STYLES[Role.OVERRIDDEN].rgb
    assert theme.color(diff_role("+ a")) == theme.FIXED and diff_role(" a") is Role.MUTED
