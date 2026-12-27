"""Ask the protocol handler about an item on a real server. Reads only, writes nothing.

Usage: uv run python tools/try_protocol.py <server folder> <item ID or --check>
"""

from __future__ import annotations

import json
import sys
from time import perf_counter
from typing import Any

from protocol.envelope import Request
from rserver.api.handler import ServerState, handle_request


def ask(state: ServerState, kind: str, **params: Any) -> dict[str, Any]:
    started = perf_counter()
    response = handle_request(Request(type=kind, payload=params), state)
    print(f"--- {kind}: {perf_counter() - started:.2f} s")
    if response.error is not None:
        raise SystemExit(f"{response.error.code}: {response.error.message}")
    return response.payload


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    server, item = sys.argv[1:]
    state = ServerState()
    ask(state, "modpack.scan", modpack_path=server)
    if item == "--check":
        report = ask(state, "check.run")
        print(f"recipe types: {len(report['types'])}, undescribed: {len(report['undescribed'])}")
        for name in ("unknown_items", "unusable_tags", "missing_mods"):
            print(f"{name}: {len(report[name])}")
        print(f"guarded: {report['guarded']}, disabled: {report['disabled']}")
        return
    shown: str | None = None
    for role in ("output", "input"):
        found = ask(state, "recipe.find", item=item, role=role, limit=10)
        print(f"{role}: {found['total']} recipes, tags holding the item: {found['tags']}")
        for recipe in found["recipes"]:
            through = " (through a tag)" if any(m["via_tag"] for m in recipe["mentions"]) else ""
            print(f"  {recipe['recipe_id']}  [{recipe['source']}]{through}")
            shown = shown or recipe["recipe_id"]
    if shown:
        view = ask(state, "recipe.show", recipe_id=shown)
        print(json.dumps(view, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
