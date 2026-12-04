"""Show a recipe the way an integration understands it."""

from __future__ import annotations

import json
from typing import Any

from rserver.integrations.check import is_condition_key
from rserver.integrations.model import ID_KEYS, FieldSpec
from rserver.integrations.registry import IntegrationRegistry
from rserver.recipes.search import unwrap


def render_recipe(data: dict[str, Any], registry: IntegrationRegistry) -> list[str]:
    """Lines describing the recipe. A conditional wrapper is shown with its inner recipes."""
    inner = list(unwrap(data))
    if len(inner) == 1 and inner[0] is data:
        return _render_one(data, registry, "")
    lines = [f"Conditional wrapper ({data.get('type')}) with {len(inner)} recipe(s):"]
    for index, recipe in enumerate(inner, start=1):
        lines.append(f"  Recipe {index}:")
        lines.extend(_render_one(recipe, registry, "    "))
    return lines


def _render_one(recipe: dict[str, Any], registry: IntegrationRegistry, indent: str) -> list[str]:
    kind = recipe.get("type")
    spec = registry.spec_for(kind)
    integration = registry.integration_for(kind)
    lines = [f"{indent}Type: {kind}"]
    for key, value in recipe.items():
        if is_condition_key(key):
            lines.append(f"{indent}Condition {key}: {json.dumps(value, ensure_ascii=False)}")
    if spec is None or integration is None:
        lines.append(f"{indent}No integration describes this type. Raw JSON:")
        raw = json.dumps(recipe, ensure_ascii=False, indent=2)
        lines.extend(f"{indent}  {line}" for line in raw.splitlines())
        return lines

    lines[0] = f"{indent}Type: {kind} ({integration.name}: {spec.label})"
    for field_spec in spec.fields:
        if field_spec.path in recipe:
            lines.extend(_render_field(field_spec, recipe[field_spec.path], registry, indent))
    declared = {field_spec.path for field_spec in spec.fields}
    extra = [k for k in recipe if k != "type" and not is_condition_key(k) and k not in declared]
    if extra:
        lines.append(f"{indent}Not described (kept as is): {', '.join(extra)}")
    return lines


def _render_field(
    spec: FieldSpec, value: Any, registry: IntegrationRegistry, indent: str
) -> list[str]:
    head = f"{indent}{spec.label}"
    match spec.kind:
        case "stacks" if isinstance(value, list):
            return [f"{head} [{spec.role}]:", *(f"{indent}  {_stack(v, spec)}" for v in value)]
        case "stack":
            return [f"{head} [{spec.role}]: {_stack(value, spec)}"]
        case "item_id":
            return [f"{head} [{spec.role}]: item {value}"]
        case "keyed_stacks" if isinstance(value, dict):
            return [
                f"{head} [{spec.role}]:",
                *(f"{indent}  {k} = {_stack(v, spec)}" for k, v in value.items()),
            ]
        case "pattern" if isinstance(value, list):
            return [f"{head}:", *(f"{indent}  |{row}|" for row in value)]
        case "steps" if isinstance(value, list):
            lines = [f"{head}:"]
            for number, step in enumerate(value, start=1):
                lines.append(f"{indent}  Step {number}:")
                if isinstance(step, dict):
                    lines.extend(_render_one(step, registry, f"{indent}    "))
            return lines
        case _:
            return [f"{head}: {json.dumps(value, ensure_ascii=False)}"]


def _stack(entry: Any, spec: FieldSpec) -> str:
    if isinstance(entry, list):
        return "one of: " + " | ".join(_stack(alternative, spec) for alternative in entry)
    if not isinstance(entry, dict):
        return json.dumps(entry, ensure_ascii=False)
    custom = next(
        (key for key in ("fabric:type", "forge:type", "neoforge:type") if key in entry), None
    )
    if custom is not None:
        return f"custom ingredient {entry[custom]} (kept as is)"
    id_key = next((key for key in ID_KEYS if key in entry), None)
    parts = [f"{id_key} {entry[id_key]}" if id_key else "?"]
    if "count" in entry:
        parts.append(f"x{entry['count']}")
    if "amount" in entry:
        parts.append(f"amount {entry['amount']}")
    if "chance" in entry:
        parts.append(f"{spec.chance or 'chance'} {entry['chance']}")
    extra = {k: v for k, v in entry.items() if k not in (*ID_KEYS, "count", "amount", "chance")}
    if extra:
        parts.append(json.dumps(extra, ensure_ascii=False))
    return "  ".join(parts)
