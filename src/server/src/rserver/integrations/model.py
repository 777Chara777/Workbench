"""The data model of an integration: how Workbench reads the recipes of one mod."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

FORMAT_VERSION = 1

# Keys that name what a stack is made of. A stack has exactly one of them.
ID_KEYS = ("item", "tag", "fluid", "fluidTag", "id")

ChanceMode = Literal["probability", "weight"]

# Which roles each kind of field may have. A kind with a single role needs no "role" key.
ROLES_BY_KIND: dict[str, tuple[str, ...]] = {
    "stacks": ("input", "output"),  # a list of items / fluids
    "stack": ("input", "output", "intermediate"),  # one item / fluid
    "item_id": ("input", "output"),  # an item given as a plain ID string
    "keyed_stacks": ("input",),  # symbol -> item, as in "key" of a shaped recipe
    "integer": ("parameter",),
    "number": ("parameter",),
    "boolean": ("parameter",),
    "string": ("parameter",),
    "object": ("parameter",),  # a JSON object that is not looked into
    "enum": ("parameter",),
    "pattern": ("layout",),  # rows of symbols, as in "pattern"
    "steps": ("steps",),  # nested recipes, as in "sequence"
}
KINDS = frozenset(ROLES_BY_KIND)
STACK_KINDS = frozenset({"stacks", "stack", "keyed_stacks"})


@dataclass(frozen=True, slots=True)
class FieldSpec:
    path: str  # the top-level key in the recipe JSON
    kind: str
    role: str
    label: str
    required: bool = False
    accepts: tuple[str, ...] = ()  # allowed ID_KEYS for stack kinds
    chance: ChanceMode | None = None  # meaning of "chance" in stacks, None: not allowed
    minimum: float | None = None  # value bound, or entry count for lists
    maximum: float | None = None
    values: tuple[str, ...] = ()  # allowed values of an enum
    key_field: str | None = None  # for a pattern: the field holding its symbols
    step_types: tuple[str, ...] = ()  # for steps: allowed recipe types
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
    minecraft: tuple[str, ...]  # versions the description was checked against
    recipe_types: dict[str, RecipeTypeSpec]
    origin: str = ""  # "built-in", "user folder" or "server folder"
    source: str = ""  # the file it was read from
