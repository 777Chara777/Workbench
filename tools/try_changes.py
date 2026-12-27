"""Disable one recipe through the protocol, wait, then restore it. Writes and reloads.

Usage: uv run python tools/try_changes.py <server folder> <recipe ID>
The game server must be running with RCON on.
"""

from __future__ import annotations

import sys
from typing import Any

from protocol.envelope import Request
from rserver.api.handler import ServerState, handle_request


def ask(state: ServerState, kind: str, **params: Any) -> dict[str, Any]:
    response = handle_request(Request(type=kind, payload=params), state)
    if response.error is not None:
        raise SystemExit(f"{response.error.code}: {response.error.message}")
    return response.payload


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    server, recipe_id = sys.argv[1:]
    state = ServerState()
    ask(state, "modpack.scan", modpack_path=server)
    result = ask(state, "recipes.disable", recipe_ids=[recipe_id], reload=True)
    print(f"disabled: {result['changed']}, reload: {result['reload']}")
    if not result["changed"]:
        print(f"Nothing changed: {result}")
        return
    try:
        input("Check in the game that the recipe is gone, then press Enter to restore it. ")
    finally:
        result = ask(state, "recipes.restore", recipe_ids=[recipe_id], reload=True)
        print(f"restored: {result['changed']}, reload: {result['reload']}")


if __name__ == "__main__":
    main()
