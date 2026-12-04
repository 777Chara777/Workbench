"""The data model of an integration: how Workbench reads the recipes of one mod."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

FORMAT_VERSION = 1

ID_KEYS = ("item", "tag", "fluid", "fluidTag")

ChanceMode = Literal["probability", "weight"]

ROLES_BY_KIND: dict[str, tuple[str, ...]] = {
    "stacks": ("input", "output"),
    "stack": ("input", "output", "intermediate"),
    "item_id": ("input", "output"),
    "keyed_stacks": ("input",),
    "integer": ("parameter",),
    "number": ("parameter",),
    "boolean": ("parameter",),
    "string": ("parameter",),
    "enum": ("parameter",),
    "pattern": ("layout",),
    "steps": ("steps",),
}
KINDS = frozenset(ROLES_BY_KIND)
STACK_KINDS = frozenset({"stacks", "stack", "keyed_stacks"})


@dataclass(frozen=True, slots=True)
class FieldSpec:
    path: str
    kind: str
    role: str
    label: str
    required: bool = False
    accepts: tuple[str, ...] = ()
    chance: ChanceMode | None = None
    minimum: float | None = None
    maximum: float | None = None
    values: tuple[str, ...] = ()
    key_field: str | None = None
    step_types: tuple[str, ...] = ()
    notes: str = ""


@dataclass(frozen=True, slots=True)
class RecipeTypeSpec:
    type_id: str
    label: str
    fields: tuple[FieldSpec, ...]
    notes: str = ""

    def field(self, path: str) -> FieldSpec | None:
        return next((spec for spec in self.fields if spec.path == path), None)


@dataclass(frozen=True, slots=True)
class Integration:
    id: str
    name: str
    mod_ids: tuple[str, ...]
    minecraft: tuple[str, ...]
    recipe_types: dict[str, RecipeTypeSpec]
