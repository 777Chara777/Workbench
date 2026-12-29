"""Get values in the background, a few at a time, and hand each to whoever waits for it."""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable, Mapping
from typing import Generic, TypeVar

Value = TypeVar("Value")
BATCH = 16


class LazyLoader(Generic[Value]):
    def __init__(self, load: Callable[[list[str]], Mapping[str, Value | None]]) -> None:
        self._load = load  # an empty answer: it failed, the keys may be asked for again
        self.ready: dict[str, Value | None] = {}
        self._waiting: dict[str, list[Callable[[Value], None]]] = {}
        self._queue: deque[str] = deque()
        self._generation = 0
        self._wake = threading.Condition(threading.RLock())
        self._thread: threading.Thread | None = None

    def want(self, key: str, on_ready: Callable[[Value], None]) -> None:
        """Call ``on_ready`` when there is a value: at once, later, or never if there is none."""
        with self._wake:
            if key in self.ready:
                value = self.ready[key]
                if value is not None:
                    on_ready(value)
                return
            if key not in self._waiting:
                self._waiting[key] = []
                self._queue.append(key)
                self._wake.notify()
            self._waiting[key].append(on_ready)

    def step(self) -> bool:
        """Load one batch. False when nothing is waiting."""
        with self._wake:
            batch = [self._queue.popleft() for _ in range(min(BATCH, len(self._queue)))]
            generation = self._generation
        if not batch:
            return False
        values = self._load(batch)
        with self._wake:
            if generation == self._generation:  # not cleared meanwhile
                for key in batch:
                    callbacks = self._waiting.pop(key, [])
                    if key not in values:
                        continue
                    value = self.ready[key] = values[key]
                    if value is not None:
                        for on_ready in callbacks:
                            on_ready(value)
        return True

    def put(self, key: str, value: Value | None) -> None:
        with self._wake:
            self.ready[key] = value

    def clear(self) -> None:
        with self._wake:
            self._generation += 1
            self.ready.clear()
            self._waiting.clear()
            self._queue.clear()

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while True:
            with self._wake:
                while not self._queue:
                    self._wake.wait()
            self.step()
