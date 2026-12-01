"""Command-line entry point for the Workbench server."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter

from rserver.recipes.discovery import discover_recipes, read_recipe_json
from rserver.sources.modpack import ModpackScanError, scan_modpack


def main() -> int:
    parser = argparse.ArgumentParser(description="Minecraft Recipe Workbench server")
    subparsers = parser.add_subparsers(dest="command")

    scan_parser = subparsers.add_parser("scan", help="Scan a modpack's mods directory")
    scan_parser.add_argument("modpack", help="Path to the Minecraft modpack directory")
    scan_parser.add_argument("--json", action="store_true", help="Print the scan result as JSON")

    recipes_parser = subparsers.add_parser("recipes", help="Classify recipes in a modpack")
    recipes_parser.add_argument("modpack", help="Path to the Minecraft modpack directory")
    recipes_parser.add_argument("--status", choices=["parsed", "unsupported", "invalid"])
    recipes_parser.add_argument("--type", dest="recipe_type")
    recipes_parser.add_argument("--limit", type=int, default=0, help="Show N mathing recipes")
    recipes_parser.add_argument("--raw", action="store_true", help="Also print the raw JSON")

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

            if args.limit:
                selected = [
                    r
                    for r in recipes
                    if (args.status is None or r.status == args.status)
                    and (args.recipe_type is None or r.recipe_type == args.recipe_type)
                ][: args.limit]
                for recipe in selected:
                    print(f"\n# {recipe.recipe_id} [{recipe.status}] {recipe.error or ''}".rstrip())
                    if args.raw:
                        raw = read_recipe_json(result.modpack_path, recipe)
                        print(json.dumps(raw, ensure_ascii=False, indent=2))

            return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
