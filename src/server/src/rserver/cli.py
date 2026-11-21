"""Command-line entry point for the Workbench server."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter

from rserver.recipes.discovery import discover_recipes
from rserver.sources.modpack import ModpackScanError, scan_modpack


def main() -> int:
    parser = argparse.ArgumentParser(description="Minecraft Recipe Workbench server")
    subparsers = parser.add_subparsers(dest="command")

    scan_parser = subparsers.add_parser("scan", help="Scan a modpack's mods directory")
    scan_parser.add_argument("modpack", help="Path to the Minecraft modpack directory")
    scan_parser.add_argument("--json", action="store_true", help="Print the scan result as JSON")

    recipes_parser = subparsers.add_parser("recipes", help="Classify recipes in a modpack")
    recipes_parser.add_argument("modpack", help="Path to the Minecraft modpack directory")

    args = parser.parse_args()
    match args.command:
        case "scan":
            try:
                result = scan_modpack(args.modpack)
            except ModpackScanError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 2

            if args.json:
                print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
            else:
                print(f"Modpack: {result.modpack_path}")
                print(f"Mods found: {len(result.mods)}")
                print(f"Recipe files found: {result.recipe_count}")
                for mod in result.mods:
                    identity = mod.mod_id or "unknown mod"
                    version = f" {mod.version}" if mod.version else ""
                    print(
                        f"  {identity}{version} [{mod.loader}] — "
                        f"{len(mod.recipes)} recipes ({mod.jar_path})"
                    )
                for warning in result.warnings:
                    print(f"Warning: {warning.path}: {warning.message}", file=sys.stderr)
            return 0

        case "recipes":
            try:
                result = scan_modpack(args.modpack)
            except ModpackScanError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 2
            recipes = discover_recipes(result)
            statuses = Counter(recipe.status for recipe in recipes)
            print(f"Recipes: {len(recipes)}")
            for status in ("parsed", "unsupported", "invalid"):
                print(f"  {status}: {statuses[status]}")
            types = Counter(r.recipe_type or "<no type>" for r in recipes if r.status != "parsed")
            print("Most common types not parsed:")
            for recipe_type, count in types.most_common(15):
                print(f"  {count:5}  {recipe_type}")
            return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
