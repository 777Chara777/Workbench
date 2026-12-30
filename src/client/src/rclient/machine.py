"""Which ingredient goes into which slot of a template, and cutting pieces out of a texture."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from protocol.templates import Grid, MachineTemplate
from rclient.history import Page
from rclient.inspector import PartSheet

SLOT = 16  # pixels of the texture


@dataclass(frozen=True, slots=True)
class Placed:
    x: int
    y: int
    link: Page  # the first choice; the table below the picture lists all of them
    count: int | None = None


def place(template: MachineTemplate, part: PartSheet) -> list[Placed] | None:
    """None when the recipe does not fit the machine."""
    inputs = template.inputs
    ingredients = [s for s in part.inputs if s.path not in template.fields]
    wanted: list[tuple[int, int, tuple[Page, ...], int | None]] = []
    if isinstance(inputs, Grid):
        if part.grid:
            cells = [
                (r, c, cell.links) for r, row in enumerate(part.grid) for c, cell in enumerate(row)
            ]
        else:
            cells = [(*divmod(i, inputs.columns), s.links) for i, s in enumerate(ingredients)]
        for row, column, links in cells:
            if row >= inputs.rows or column >= inputs.columns:
                return None
            x, y = inputs.x + column * inputs.step, inputs.y + row * inputs.step
            wanted.append((x, y, links, None))
    else:
        if len(ingredients) > len(inputs):
            return None
        wanted += [(p.x, p.y, s.links, s.count) for p, s in zip(inputs, ingredients, strict=False)]
    if len(part.outputs) > len(template.outputs):
        return None
    wanted += [
        (p.x, p.y, s.links, s.count) for p, s in zip(template.outputs, part.outputs, strict=False)
    ]
    for slot in part.inputs:
        if point := template.fields.get(slot.path):
            wanted.append((point.x, point.y, slot.links, slot.count))
    return [Placed(x, y, links[0], count) for x, y, links, count in wanted if links]


def slot_at(slots: Sequence[Placed], x: float, y: float) -> Placed | None:
    """The slot under a point given in pixels of the texture."""
    return next((s for s in slots if s.x <= x < s.x + SLOT and s.y <= y < s.y + SLOT), None)


def cut(
    width: int, data: Sequence[float], u: int, v: int, size: tuple[int, int], scale: int
) -> list[float] | None:
    """RGBA values of a piece of a texture, enlarged by repeating pixels."""
    if width <= 0 or u + size[0] > width or (v + size[1]) * width * 4 > len(data):
        return None
    result: list[float] = []
    for y in range(size[1] * scale):
        start = (v + y // scale) * width + u
        for x in range(size[0] * scale):
            at = (start + x // scale) * 4
            # One index at a time: the buffer of dearpygui does not take slices.
            result.extend(data[at + channel] for channel in range(4))
    return result
