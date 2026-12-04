"""Find the integration that describes a recipe type."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from rserver.integrations.model import Integration, RecipeTypeSpec


class IntegrationRegistry:
    def __init__(self, integrations: Iterable[Integration] = ()) -> None:
        self._integrations: list[Integration] = []
        self._by_type: dict[str, tuple[Integration, RecipeTypeSpec]] = {}
        for integration in integrations:
            self.add(integration)

    def add(self, integration: Integration) -> None:
        for type_id in integration.recipe_types:
            known = self._by_type.get(type_id)
            if known is not None:
                raise ValueError(
                    f"Recipe type {type_id} is described by both {known[0].id} and {integration.id}"
                )
        self._integrations.append(integration)
        for type_id, spec in integration.recipe_types.items():
            self._by_type[type_id] = (integration, spec)

    @property
    def integrations(self) -> tuple[Integration, ...]:
        return tuple(self._integrations)

    def spec_for(self, recipe_type: Any) -> RecipeTypeSpec | None:
        found = self._by_type.get(recipe_type) if isinstance(recipe_type, str) else None
        return found[1] if found else None

    def integration_for(self, recipe_type: Any) -> Integration | None:
        found = self._by_type.get(recipe_type) if isinstance(recipe_type, str) else None
        return found[0] if found else None
