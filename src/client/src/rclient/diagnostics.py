"""What the check page says. No window code here."""

from __future__ import annotations

from protocol.changes import FixData
from protocol.check import CheckData

DIFF_LIMIT = 400


def summary(report: CheckData) -> list[str]:
    total = sum(t.total for t in report.types)
    clean = sum(t.clean for t in report.types)
    lines = [f"Described recipes: {total}, without problems: {clean}"]
    if report.known_items is None:
        lines.append("Item IDs were not checked.")
    if report.guarded:
        lines.append(f"With load conditions, tag problems not reported: {report.guarded}")
    if report.disabled:
        lines.append(f"Disabled, not checked: {report.disabled}")
    if report.unreadable:
        lines.append(f"Unreadable files: {report.unreadable}")
    return lines


def about_fix(data: FixData) -> tuple[list[str], list[str], bool]:
    """Lines and diff for the confirmation, and whether there is anything to write."""
    fixes = data.fixes
    lines = [
        f"{f.item_id} -> {f.replacement}  ({f.reason}{'' if f.safe else ', unsafe'})"
        for f in fixes.fixes
    ]
    lines += [f"Not fixed: {n.item_id} ({n.reason})" for n in fixes.not_fixed]
    lines += [f"Skipped: {s.recipe_id} ({s.reason})" for s in fixes.skipped]
    if not fixes.recipes:
        return ["Nothing to fix.", *lines], [], False
    targets = ", ".join(sorted({r.target for r in fixes.recipes}))
    head = f"Change {len(fixes.recipes)} recipes in: {targets}"
    diff = [line for recipe in fixes.recipes for line in recipe.diff]
    if len(diff) > DIFF_LIMIT:
        diff = [*diff[:DIFF_LIMIT], f"... {len(diff) - DIFF_LIMIT} more lines"]
    return [head, *lines[:12]], diff, True
