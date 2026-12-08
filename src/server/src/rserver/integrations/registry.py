"""Find the integration that describes a recipe type."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from rserver.integrations.model import Integration, RecipeTypeSpec


@dataclass(frozen=True, slots=True)
class Replaced:
    """A recipe type whose description was taken over by a later integration."""

    type_id: str
    previous: Integration


class IntegrationRegistry:
    def __init__(self, integrations: Iterable[Integration] = ()) -> None:
        self._integrations: list[Integration] = []
        self._by_type: dict[str, tuple[Integration, RecipeTypeSpec]] = {}
        for integration in integrations:
            self.add(integration)

    def add(self, integration: Integration, *, replace: bool = False) -> list[Replaced]:
        """Add an integration. A type that is already described is an error, unless ``replace``.

        With ``replace`` the new description wins, and what it took over is returned.
        """
        replaced: list[Replaced] = []
        for type_id in integration.recipe_types:
            known = self._by_type.get(type_id)
            if known is None:
                continue
            if not replace:
                raise ValueError(
                    f"Recipe type {type_id} is described by both {known[0].id} and {integration.id}"
                )
            replaced.append(Replaced(type_id, known[0]))
        self._integrations.append(integration)
        for type_id, spec in integration.recipe_types.items():
            self._by_type[type_id] = (integration, spec)
        return replaced

    def owned_types(self, integration: Integration) -> list[str]:
        """The recipe types this integration describes now (later ones may have replaced some)."""
        return sorted(t for t, (owner, _) in self._by_type.items() if owner is integration)

    @property
    def integrations(self) -> tuple[Integration, ...]:
        return tuple(self._integrations)

    def spec_for(self, recipe_type: Any) -> RecipeTypeSpec | None:
        found = self._by_type.get(recipe_type) if isinstance(recipe_type, str) else None
        return found[1] if found else None

    def integration_for(self, recipe_type: Any) -> Integration | None:
        found = self._by_type.get(recipe_type) if isinstance(recipe_type, str) else None
        return found[0] if found else None
