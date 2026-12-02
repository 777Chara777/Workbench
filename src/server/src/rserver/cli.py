"""Command-line entry point for the Workbench server."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from rserver.recipes.discovery import discover_recipes, read_recipe_json
from rserver.sources.datapack import scan_datapacks
from rserver.sources.modpack import ModpackScanError, scan_modpack
from rserver.versions import PROFILES
from rserver.workspace.detect import detect_loader, detect_minecraft_version, find_world_name
from rserver.workspace.export import disable_style_for, export_overlay
from rserver.workspace.overlay import Disabled, Overlay, ResourceKey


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
    recipes_parser.add_argument("--limit", type=int, default=0, help="Show N matching recipes")
    recipes_parser.add_argument("--raw", action="store_true", help="Also print the raw JSON")

    samples_parser = subparsers.add_parser("samples", help="Save a few real recipes per type")
    samples_parser.add_argument("modpack", help="Path to the Minecraft modpack directory")
    samples_parser.add_argument("out", help="Folder to write the sample JSON files to")
    samples_parser.add_argument("--per-type", type=int, default=2)

    datapacks_parser = subparsers.add_parser("datapacks", help="List datapacks and recipe files")
    datapacks_parser.add_argument("server", help="Path to the server directory")
    datapacks_parser.add_argument("--world", help="World folder (default: server.properties)")
    datapacks_parser.add_argument("--recipes", action="store_true", help="List every recipe file")

    disable_parser = subparsers.add_parser("disable", help="Disable recipes via a datapack")
    disable_parser.add_argument("modpack", help="Path to the server / modpack directory")
    disable_parser.add_argument("recipe_ids", nargs="+", help="e.g. create:crushing/amethyst_block")
    disable_parser.add_argument("--pack", default="workbench", help="Datapack folder name")
    disable_parser.add_argument("--mc-version", help="Overrides version detection")
    disable_parser.add_argument("--loader", help="Overrides loader detection")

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

        case "samples":
            result = scan_modpack(args.modpack)
            taken: Counter[str] = Counter()
            for recipe in discover_recipes(result):
                kind = recipe.recipe_type or "no_type"
                if taken[kind] >= args.per_type:
                    continue
                taken[kind] += 1
                raw = read_recipe_json(result.modpack_path, recipe)
                safe_type = kind.replace(":", "__")
                safe_id = recipe.recipe_id.replace(":", "__").replace("/", "__")
                target = Path(args.out) / safe_type / f"{safe_id}.json"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
            print(f"Saved {sum(taken.values())} samples to {args.out}")
            return 0

        case "disable":
            root = Path(args.modpack)
            try:
                result = scan_modpack(root)
            except ModpackScanError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 2

            version = args.mc_version or detect_minecraft_version(root)
            profile = PROFILES.get(version or "")
            if profile is None:
                known_versions = ", ".join(PROFILES)
                print(
                    f"Unknown Minecraft version {version!r}. Use --mc-version: {known_versions}",
                    file=sys.stderr,
                )
                return 2

            loader = args.loader or detect_loader(result)
            known_ids = {recipe.recipe_id for mod in result.mods for recipe in mod.recipes}
            overlay = Overlay()
            for recipe_id in args.recipe_ids:
                if recipe_id not in known_ids:
                    print(
                        f"Warning: {recipe_id} was not found in the scanned mods", file=sys.stderr
                    )
                overlay.set(ResourceKey("recipe", recipe_id), Disabled())

            pack_dir = root / find_world_name(root) / "datapacks" / args.pack
            files = export_overlay(overlay, pack_dir, profile, disable_style_for(loader))
            print(f"Loader: {loader}, Minecraft: {profile.name}")
            for file in files:
                print(f"  wrote {file}")
            print('Run /reload in the game (and /datapack enable "file/<pack>" if needed).')
            return 0

        case "datapacks":
            root = Path(args.server)
            if not root.is_dir():
                print(f"Error: not a directory: {root}", file=sys.stderr)
                return 2
            found = scan_datapacks(root, args.world or find_world_name(root))
            print(f"Datapacks folder: {found.datapacks_directory}")
            if not found.datapacks:
                print("  (no datapacks found)")
            for pack in found.datapacks:
                pack_format = pack.pack_format if pack.pack_format is not None else "?"
                print(
                    f"  {pack.name} [{pack.kind}, pack_format {pack_format}] "
                    f"— {len(pack.recipes)} recipe files"
                )
                if args.recipes:
                    for recipe in pack.recipes:
                        print(f"      {recipe.recipe_id}")
            for warning in found.warnings:
                print(f"Warning: {warning.path}: {warning.message}", file=sys.stderr)
            return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
