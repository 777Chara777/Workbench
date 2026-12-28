"""The pages visited in the side panel, with back and forward."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Page:
    kind: str  # "recipe", "edit", "item", "tag" or "check"
    target: str
    folder: str = ""  # the kind of a tag: "items", "fluids"


@dataclass
class History:
    pages: list[Page] = field(default_factory=list)
    position: int = -1

    @property
    def current(self) -> Page | None:
        return self.pages[self.position] if self.pages else None

    def visit(self, page: Page) -> None:
        if page == self.current:
            return
        del self.pages[self.position + 1 :]
        self.pages.append(page)
        self.position = len(self.pages) - 1

    def move(self, steps: int) -> bool:
        position = self.position + steps
        if not 0 <= position < len(self.pages):
            return False
        self.position = position
        return True

    def clear(self) -> None:
        self.pages.clear()
        self.position = -1
