"""Report how far a long operation is, without passing a callback through every layer."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sized
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TypeVar

Report = Callable[[str, int, "int | None"], None]
_Item = TypeVar("_Item")

_report: ContextVar[Report | None] = ContextVar("progress", default=None)


@contextmanager
def reporting(report: Report | None) -> Iterator[None]:
    token = _report.set(report)
    try:
        yield
    finally:
        _report.reset(token)


def track(items: Iterable[_Item], message: str, every: int = 1) -> Iterator[_Item]:
    """Yield the items, reporting every ``every``-th one and the last one of a sized input."""
    total = len(items) if isinstance(items, Sized) else None
    for number, item in enumerate(items, 1):
        report = _report.get()
        if report is not None and (number % every == 0 or number == total or number == 1):
            report(message, number, total)
        yield item
