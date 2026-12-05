"""Plan fixes for item IDs that no mod assets define.

A fix is *safe* when it is hard to be wrong: the unknown ID is one letter away from exactly one
item of the same mod, and it is written in a single recipe. Everything else that has exactly one
candidate is an *unsafe* fix, applied only when asked for, like ``ruff --unsafe-fixes``.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from rserver.integrations.check import CheckReport, ItemUse
from rserver.sources.assets import ItemCatalog
from rserver.sources.suggest import suggest_items


@dataclass(frozen=True, slots=True)
class Fix:
    item_id: str
    replacement: str
    safe: bool
    reason: str
    uses: tuple[ItemUse, ...]


@dataclass(frozen=True, slots=True)
class NotFixed:
    item_id: str
    reason: str


@dataclass(frozen=True, slots=True)
class FixPlan:
    fixes: tuple[Fix, ...]
    not_fixed: tuple[NotFixed, ...]


def plan_fixes(report: CheckReport, catalog: ItemCatalog, *, unsafe: bool = False) -> FixPlan:
    """Decide which unknown item IDs can be replaced, and say why the others cannot."""
    uses_by_id: dict[str, list[ItemUse]] = defaultdict(list)
    for use in report.uses:
        uses_by_id[use.item_id].append(use)

    fixes: list[Fix] = []
    not_fixed: list[NotFixed] = []
    for item_id in sorted(uses_by_id):
        uses = tuple(uses_by_id[item_id])
        hints = suggest_items(catalog, item_id, limit=5)
        if not hints:
            not_fixed.append(NotFixed(item_id, "no similar item found"))
        elif any(use.wrapped for use in uses):
            not_fixed.append(NotFixed(item_id, "it is inside a conditional wrapper, use edit"))
        elif len(hints) > 1:
            names = ", ".join(hint.item_id for hint in hints)
            not_fixed.append(NotFixed(item_id, f"several candidates: {names}"))
        else:
            hint = hints[0]
            recipes = len({use.recipe_id for use in uses})
            safe = hint.kind == "typo" and hint.distance == 1 and recipes == 1
            if safe or unsafe:
                fixes.append(Fix(item_id, hint.item_id, safe, hint.reason(), uses))
            else:
                why = f"used in {recipes} recipes" if recipes > 1 else hint.reason()
                message = f"{hint.item_id} is only a guess ({why}), add --unsafe-fixes to use it"
                not_fixed.append(NotFixed(item_id, message))
    return FixPlan(tuple(fixes), tuple(not_fixed))
