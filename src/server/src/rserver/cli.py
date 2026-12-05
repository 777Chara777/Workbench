"""Command-line entry point for the Workbench server."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import zipfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rserver.integrations.check import CheckReport, Issue, check_recipe, check_recipes
from rserver.integrations.describe import render_recipe
from rserver.integrations.fixes import plan_fixes
from rserver.integrations.loader import load_builtins
from rserver.integrations.model import RecipeTypeSpec
from rserver.integrations.registry import IntegrationRegistry
from rserver.recipes.datapack_state import (
    PackRecipe,
    classify_pack_recipes,
    find_conflicts,
    read_pack_json,
)
from rserver.recipes.discovery import discover_recipes, read_recipe_json
from rserver.recipes.editing import EditError, apply_edits, json_diff, parse_path
from rserver.recipes.lookup import find_jar_recipes, iter_jar_recipe_json, read_jar_recipe
from rserver.recipes.search import SearchHit, search_recipe
from rserver.sources.assets import DEFAULT_LANG, ItemCatalog, scan_assets
from rserver.sources.datapack import DatapackInfo, scan_datapacks
from rserver.sources.modpack import ModpackScanError, ModpackScanResult, scan_modpack
from rserver.sources.suggest import suggest_items
from rserver.versions import PROFILES, VersionProfile
from rserver.workspace.detect import detect_loader, detect_minecraft_version, find_world_name
from rserver.workspace.export import disable_style_for, export_overlay
from rserver.workspace.loader import load_overlay
from rserver.workspace.overlay import Disabled, Overlay, Override, ResourceKey
from rserver.workspace.rcon import RconClient, RconError, resolve_rcon


class CliError(Exception):
    """A problem to show to the user without a traceback."""


@dataclass
class _PackContext:
    root: Path
    pack_dir: Path
    overlay: Overlay
    existing: DatapackInfo | None
    available: list[str]


def _scan(root: Path) -> ModpackScanResult:
    try:
        return scan_modpack(root)
    except ModpackScanError as exc:
        raise CliError(str(exc)) from exc


def _open_pack(args: argparse.Namespace) -> _PackContext:
    """Find the datapack named in --pack and load what is already in it."""
    root = Path(args.server)
    if not root.is_dir():
        raise CliError(f"Not a directory: {root}")
    world = args.world or find_world_name(root)
    found = scan_datapacks(root, world)
    existing = next((pack for pack in found.datapacks if pack.name == args.pack), None)
    overlay = Overlay()
    if existing is not None:
        if existing.kind != "directory":
            raise CliError(f"Datapack {args.pack!r} is a zip file; Workbench only edits folders.")
        overlay, problems = load_overlay(root, existing)
        for problem in problems:
            print(f"Warning: {problem}", file=sys.stderr)
    pack_dir = root / world / "datapacks" / args.pack
    available = [pack.name for pack in found.datapacks]
    return _PackContext(root, pack_dir, overlay, existing, available)


def _require_existing(ctx: _PackContext, name: str) -> DatapackInfo:
    if ctx.existing is None:
        available = ", ".join(ctx.available) or "none"
        raise CliError(f"Datapack {name!r} was not found. Available: {available}")
    return ctx.existing


def _profile_for(args: argparse.Namespace, root: Path) -> VersionProfile:
    version = args.mc_version or detect_minecraft_version(root)
    profile = PROFILES.get(version or "")
    if profile is None:
        known = ", ".join(PROFILES)
        raise CliError(f"Unknown Minecraft version {version!r}. Use --mc-version ({known})")
    return profile


def _warn_pack_format(existing: DatapackInfo | None, profile: VersionProfile) -> None:
    if existing is not None and existing.pack_format not in (None, profile.pack_format):
        print(
            f"Warning: {existing.name} has pack_format {existing.pack_format}, "
            f"Minecraft {profile.name} expects {profile.pack_format}",
            file=sys.stderr,
        )


def _cmd_scan(args: argparse.Namespace) -> int:
    result = _scan(Path(args.modpack))
    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return 0
    print(f"Modpack: {result.modpack_path}")
    print(f"Mods found: {len(result.mods)}")
    print(f"Recipe files found: {result.recipe_count}")
    for mod in result.mods:
        identity = mod.mod_id or "unknown mod"
        version = f" {mod.version}" if mod.version else ""
        print(f"  {identity}{version} [{mod.loader}] — {len(mod.recipes)} recipes ({mod.jar_path})")
    for warning in result.warnings:
        print(f"Warning: {warning.path}: {warning.message}", file=sys.stderr)
    return 0


def _cmd_recipes(args: argparse.Namespace) -> int:
    result = _scan(Path(args.modpack))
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


def _cmd_samples(args: argparse.Namespace) -> int:
    result = _scan(Path(args.modpack))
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
        target.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {sum(taken.values())} samples to {args.out}")
    return 0


def _cmd_datapacks(args: argparse.Namespace) -> int:
    root = Path(args.server)
    if not root.is_dir():
        raise CliError(f"Not a directory: {root}")
    found = scan_datapacks(root, args.world or find_world_name(root))

    items: list[PackRecipe] = []
    if args.classify:
        scan = _scan(root)
        base_ids = {recipe.recipe_id for mod in scan.mods for recipe in mod.recipes}
        items = classify_pack_recipes(root, found, base_ids)
    kind_by_file = {(item.pack, item.archive_path): item.kind for item in items}

    print(f"Datapacks folder: {found.datapacks_directory}")
    if not found.datapacks:
        print("  (no datapacks found)")
    for pack in found.datapacks:
        pack_format = pack.pack_format if pack.pack_format is not None else "?"
        print(
            f"  {pack.name} [{pack.kind}, pack_format {pack_format}] "
            f"— {len(pack.recipes)} recipe files"
        )
        if args.classify:
            counts = Counter(item.kind for item in items if item.pack == pack.name)
            if counts:
                print("      " + ", ".join(f"{kind}: {n}" for kind, n in sorted(counts.items())))
        if args.recipes:
            for recipe in pack.recipes:
                kind = kind_by_file.get((pack.name, recipe.archive_path))
                print(f"      {recipe.recipe_id}" + (f"  [{kind}]" if kind else ""))
    for recipe_id, names in find_conflicts(items).items():
        print(f"Conflict: {recipe_id} is in {', '.join(names)}")
    for warning in found.warnings:
        print(f"Warning: {warning.path}: {warning.message}", file=sys.stderr)
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    ctx = _open_pack(args)
    _require_existing(ctx, args.pack)
    rows = sorted(
        (
            ("disabled" if isinstance(entry, Disabled) else "custom", key.id)
            for key, entry in ctx.overlay.entries.items()
        ),
        key=lambda row: row[1],
    )
    counts = Counter(label for label, _ in rows)
    print(f"Datapack {args.pack}: {counts['disabled']} disabled, {counts['custom']} custom")
    for label, recipe_id in rows:
        print(f"  {label:8}  {recipe_id}")
    return 0


def _cmd_disable(args: argparse.Namespace) -> int:
    ctx = _open_pack(args)
    profile = _profile_for(args, ctx.root)
    _warn_pack_format(ctx.existing, profile)
    scan = _scan(ctx.root)
    loader = args.loader or detect_loader(scan)
    base_ids = {recipe.recipe_id for mod in scan.mods for recipe in mod.recipes}

    changed = 0
    for recipe_id in args.recipe_ids:
        key = ResourceKey("recipe", recipe_id)
        current = ctx.overlay.entries.get(key)
        if isinstance(current, Disabled):
            print(f"Skip: {recipe_id} is already disabled in {args.pack}")
            continue
        if isinstance(current, Override) and not args.force:
            print(
                f"Skip: {recipe_id} has a custom recipe in {args.pack} "
                "(use --force to replace it with a disabled one)",
                file=sys.stderr,
            )
            continue
        if recipe_id not in base_ids and not recipe_id.startswith("minecraft:"):
            print(f"Warning: {recipe_id} was not found in the scanned mods", file=sys.stderr)
        ctx.overlay.set(key, Disabled())
        changed += 1

    if not changed:
        print("Nothing to change.")
        return 0
    result = export_overlay(ctx.overlay, ctx.pack_dir, profile, disable_style_for(loader))
    print(f"Loader: {loader}, Minecraft: {profile.name}")
    for file in result.written:
        print(f"  wrote {file}")
    _reload_or_hint(args, ctx.root)
    return 0


def _cmd_restore(args: argparse.Namespace) -> int:
    ctx = _open_pack(args)
    _require_existing(ctx, args.pack)
    profile = _profile_for(args, ctx.root)
    _warn_pack_format(ctx.existing, profile)

    changed = 0
    for recipe_id in args.recipe_ids:
        key = ResourceKey("recipe", recipe_id)
        if key not in ctx.overlay.entries:
            print(f"Skip: {recipe_id} is not in {args.pack}", file=sys.stderr)
            continue
        ctx.overlay.set(key, None)
        changed += 1

    if not changed:
        print("Nothing to change.")
        return 0
    result = export_overlay(ctx.overlay, ctx.pack_dir, profile, "empty_object")
    for file in result.deleted:
        print(f"  deleted {file}")
    _reload_or_hint(args, ctx.root)
    return 0


def _split_edit(item: str) -> tuple[str, str]:
    path, separator, value = item.partition("=")
    if not separator or not path.strip():
        raise CliError(f"Use --set path=value, got {item!r}")
    return path.strip(), value


def _cmd_edit(args: argparse.Namespace) -> int:
    ctx = _open_pack(args)
    profile = _profile_for(args, ctx.root)
    _warn_pack_format(ctx.existing, profile)
    scan = _scan(ctx.root)
    edits = [_split_edit(item) for item in args.edits]
    key = ResourceKey("recipe", args.recipe_id)
    current = ctx.overlay.entries.get(key)

    if isinstance(current, Override):
        original = current.data
        source = f"{args.pack} (datapack)"
    else:
        matches = find_jar_recipes(scan, args.recipe_id)
        if not matches:
            raise CliError(
                f"Recipe {args.recipe_id} was not found in the scanned mods. "
                "Vanilla recipes are not scanned yet."
            )
        mod, recipe_file = matches[0]
        if len(matches) > 1:
            jars = ", ".join(m.jar_path for m, _ in matches)
            print(f"Warning: {args.recipe_id} exists in several JARs ({jars}); using the first")
        try:
            loaded = read_jar_recipe(scan.modpack_path, mod, recipe_file)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            raise CliError(f"Could not read {recipe_file.archive_path}: {exc}") from exc
        if not isinstance(loaded, dict):
            raise CliError(f"{args.recipe_id} is not a JSON object")
        original = loaded
        source = mod.jar_path
        if isinstance(current, Disabled):
            print(
                f"Note: {args.recipe_id} is disabled in {args.pack}; it will become a custom recipe"
            )

    try:
        patched, created = apply_edits(original, edits)
    except EditError as exc:
        raise CliError(str(exc)) from exc
    registry = load_builtins()
    spec = registry.spec_for(original.get("type"))
    if spec is None:
        # Nothing describes this recipe type, so new fields cannot be checked: ask for --add.
        if created and not args.add:
            raise CliError(
                f"{', '.join(created)} does not exist in the recipe. "
                "Check the spelling, or add --add to create the field."
            )
    elif not args.no_check:
        _check_edit(args, scan, registry, spec, original, patched, edits)

    diff = json_diff(original, patched, source, f"{args.pack} (new)")
    if not diff:
        print("No changes: the values are already the same.")
        return 0
    print("\n".join(diff))

    found = scan_datapacks(ctx.root, args.world or find_world_name(ctx.root))
    others = [
        pack.name
        for pack in found.datapacks
        if pack.name != args.pack and any(r.recipe_id == args.recipe_id for r in pack.recipes)
    ]
    if others:
        print(
            f"Warning: {args.recipe_id} is also defined in {', '.join(others)}. "
            "Which pack wins depends on the pack order in the world.",
            file=sys.stderr,
        )
    if args.dry_run:
        print("Dry run: nothing was written.")
        return 0

    ctx.overlay.set(key, Override(patched))
    loader = args.loader or detect_loader(scan)
    result = export_overlay(ctx.overlay, ctx.pack_dir, profile, disable_style_for(loader))
    for file in result.written:
        print(f"  wrote {file}")
    _reload_or_hint(args, ctx.root)
    return 0


def _print_unknown_ids(report: CheckReport, catalog: ItemCatalog, top: int) -> None:
    """List each item ID no mod assets define, with the items it may have been meant to be."""
    rows = sorted(report.unknown_ids.items(), key=lambda row: (-len(row[1]), row[0]))
    print("\nItem IDs that no mod assets define (typos?):")
    for item_id, recipes in rows[:top]:
        shown = ", ".join(recipes[:3]) + (
            f" and {len(recipes) - 3} more" if len(recipes) > 3 else ""
        )
        noun = "recipe" if len(recipes) == 1 else "recipes"
        print(f"  {item_id}  ({len(recipes)} {noun}: {shown})")
        hints = suggest_items(catalog, item_id)
        if hints:
            print(f"      did you mean {', '.join(hint.describe() for hint in hints)}?")
        else:
            print("      no similar item found")
    if len(rows) > top:
        print(f"  ... and {len(rows) - top} more (see --top)")


def _fix_item_ids(
    args: argparse.Namespace,
    root: Path,
    scan: ModpackScanResult,
    report: CheckReport,
    catalog: ItemCatalog,
) -> None:
    """Replace unknown item IDs by the item they were meant to be.

    A recipe that lives in a datapack is fixed where it is. A recipe from a mod is overridden in
    the datapack named by --pack, because the mod itself is never changed.
    """
    plan = plan_fixes(report, catalog, unsafe=args.unsafe_fixes)
    print("\nAutomatic fixes:")
    if not plan.fixes and not plan.not_fixed:
        print("  nothing to fix")
        return
    for fix in plan.fixes:
        label = "" if fix.safe else ", unsafe"
        print(f"  {fix.item_id} -> {fix.replacement}  ({fix.reason}{label})")
    for skipped in plan.not_fixed:
        print(f"  not fixed: {skipped.item_id}: {skipped.reason}")
    if not plan.fixes:
        return

    world = args.world or find_world_name(root)
    packs = {pack.name: pack for pack in scan_datapacks(root, world).datapacks}
    defined_in: dict[str, list[str]] = {}
    for pack in packs.values():
        for recipe in pack.recipes:
            defined_in.setdefault(recipe.recipe_id, []).append(pack.name)

    places: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    for fix in plan.fixes:
        for use in fix.uses:
            places.setdefault((use.recipe_id, use.source), []).append(
                (use.path, fix.item_id, fix.replacement)
            )

    targets: dict[str, tuple[Path, Overlay]] = {}
    changed: set[str] = set()
    print()
    for (recipe_id, source), changes in sorted(places.items()):
        key = ResourceKey("recipe", recipe_id)
        if source.startswith("pack "):
            target_name = source.removeprefix("pack ")
        else:
            elsewhere = defined_in.get(recipe_id)
            if elsewhere:
                print(f"  skipped {recipe_id}: a datapack ({', '.join(elsewhere)}) overrides it")
                continue
            target_name = args.pack
        if target_name not in targets:
            pack = packs.get(target_name)
            if pack is not None and pack.kind != "directory":
                print(f"  skipped {recipe_id}: {target_name} is a zip file")
                continue
            overlay = load_overlay(root, pack)[0] if pack else Overlay()
            targets[target_name] = (root / world / "datapacks" / target_name, overlay)
        overlay = targets[target_name][1]

        original = _recipe_json_for_fix(scan, source, key, overlay)
        if original is None:
            print(f"  skipped {recipe_id}: could not read it from {source}")
            continue
        try:
            patched, _ = apply_edits(original, [(path, new) for path, _, new in changes])
        except EditError as exc:
            print(f"  skipped {recipe_id}: {exc}")
            continue
        print(f"  {recipe_id}  [{source} -> {target_name}]")
        for path, old, new in changes:
            print(f"      {path}: {old} -> {new}")
        if args.dry_run:
            print(
                "\n".join(
                    f"      {line}" for line in json_diff(original, patched, source, target_name)
                )
            )
        else:
            overlay.set(key, Override(patched))
            changed.add(target_name)

    if args.dry_run:
        print("Dry run: nothing was written.")
        return
    if not changed:
        return
    profile = _profile_for(args, root)
    style = disable_style_for(detect_loader(scan))
    for name in sorted(changed):
        pack_dir, overlay = targets[name]
        for file in export_overlay(overlay, pack_dir, profile, style).written:
            print(f"  wrote {file}")
    _reload_or_hint(args, root)


def _recipe_json_for_fix(
    scan: ModpackScanResult, source: str, key: ResourceKey, overlay: Overlay
) -> dict[str, Any] | None:
    """The recipe as it is now: from its datapack, or from the JAR named in ``source``."""
    if source.startswith("pack "):
        current = overlay.entries.get(key)
        return current.data if isinstance(current, Override) else None
    for mod, recipe_file in find_jar_recipes(scan, key.id):
        if mod.jar_path == source:
            try:
                data = read_jar_recipe(scan.modpack_path, mod, recipe_file)
            except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                return None
            return data if isinstance(data, dict) else None
    return None


def _describe_issue(issue: Issue) -> str:
    return f"{issue.path}: {issue.message}" + (f" ({issue.detail})" if issue.detail else "")


def _check_edit(
    args: argparse.Namespace,
    scan: ModpackScanResult,
    registry: IntegrationRegistry,
    spec: RecipeTypeSpec,
    original: dict[str, Any],
    patched: dict[str, Any],
    edits: list[tuple[str, str]],
) -> None:
    """Refuse a change that makes the recipe break its description.

    Only problems the change introduces count: a recipe that was already odd can still be
    edited. An item ID that no mod assets define is a warning, because that check is a guess.
    """
    touches_items = any(parse_path(path)[-1] in ("item", "result") for path, _ in edits)
    catalog = scan_assets(scan) if touches_items else None
    known = {(i.kind, i.path, i.message) for i in check_recipe(spec, original, registry, catalog)}
    introduced = [
        issue
        for issue in check_recipe(spec, patched, registry, catalog)
        if (issue.kind, issue.path, issue.message) not in known
    ]
    for issue in introduced:
        if issue.kind == "unknown_id":
            print(f"Warning: {_describe_issue(issue)}", file=sys.stderr)
            if catalog is not None:
                hints = suggest_items(catalog, issue.detail)
                if hints:
                    print(
                        f"  Did you mean {', '.join(hint.describe() for hint in hints)}?",
                        file=sys.stderr,
                    )
    blocking = [
        issue
        for issue in introduced
        if issue.kind == "invalid" or (issue.kind == "undeclared" and not args.add)
    ]
    if blocking:
        lines = "\n".join(f"  {_describe_issue(issue)}" for issue in blocking)
        raise CliError(
            f"This change breaks the description of {spec.type_id}:\n{lines}\n"
            "Use --add for fields the integration does not describe, "
            "or --no-check to skip this check."
        )


def _reload_or_hint(args: argparse.Namespace, root: Path) -> None:
    """Reload the datapacks on the running server over RCON, or remind the user to."""
    if not args.reload:
        print("Run /reload in the game, or add --reload to do it from here.")
        return
    try:
        settings = resolve_rcon(root, args.rcon_host, args.rcon_port, args.rcon_password)
        with RconClient(settings.host, settings.port, settings.password) as rcon:
            reply = rcon.command("reload")
    except RconError as exc:
        print(f"Warning: the files were written, but the reload failed: {exc}", file=sys.stderr)
        print("Run /reload in the game yourself.", file=sys.stderr)
        return
    print(
        f"Sent reload to {settings.host}:{settings.port}. The server said: {reply or '(nothing)'}"
    )


def _cmd_find(args: argparse.Namespace) -> int:
    root = Path(args.server)
    if not root.is_dir():
        raise CliError(f"Not a directory: {root}")
    scan = _scan(root)
    registry = load_builtins()

    def wanted(recipe_id: str) -> bool:
        return args.namespace is None or recipe_id.partition(":")[0] == args.namespace

    hits: list[SearchHit] = []
    for mod, recipe, data in iter_jar_recipe_json(scan):
        if wanted(recipe.recipe_id):
            hit = search_recipe(
                recipe.recipe_id,
                mod.jar_path,
                data,
                args.query,
                exact=args.exact,
                role=args.role,
                integrations=registry,
            )
            if hit is not None:
                hits.append(hit)
    for pack in scan_datapacks(root, args.world or find_world_name(root)).datapacks:
        for recipe in pack.recipes:
            if not wanted(recipe.recipe_id):
                continue
            try:
                data = read_pack_json(root, pack, recipe.archive_path)
            except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                continue
            hit = search_recipe(
                recipe.recipe_id,
                f"pack {pack.name}",
                data,
                args.query,
                exact=args.exact,
                role=args.role,
                integrations=registry,
            )
            if hit is not None:
                hits.append(hit)

    if args.recipe_type:
        hits = [hit for hit in hits if hit.recipe_type == args.recipe_type]
    hits.sort(key=lambda hit: (hit.recipe_id, hit.source))
    shown = hits if args.limit <= 0 else hits[: args.limit]
    for hit in shown:
        print(f"{hit.recipe_id}  [{hit.recipe_type or '?'}]  {hit.source}")
        for mention in hit.mentions[:3]:
            print(f"    {mention.role:6}  {mention.path} = {mention.value}")
        if len(hit.mentions) > 3:
            print(f"    ... and {len(hit.mentions) - 3} more")
    suffix = f" (showing {len(shown)})" if len(shown) < len(hits) else ""
    print(f"Recipes found: {len(hits)}{suffix}")
    if shown:
        print("Change one with: server edit <server> <recipe id> --set PATH=VALUE")
    return 0


def _recipe_sources(root: Path, scan: ModpackScanResult, args: argparse.Namespace):
    """Every (recipe ID, source label, JSON) in the mods and in the datapacks."""
    for mod, recipe, data in iter_jar_recipe_json(scan):
        yield recipe.recipe_id, mod.jar_path, data
    for pack in scan_datapacks(root, args.world or find_world_name(root)).datapacks:
        for recipe in pack.recipes:
            try:
                data = read_pack_json(root, pack, recipe.archive_path)
            except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                continue
            yield recipe.recipe_id, f"pack {pack.name}", data


def _cmd_show(args: argparse.Namespace) -> int:
    root = Path(args.server)
    if not root.is_dir():
        raise CliError(f"Not a directory: {root}")
    scan = _scan(root)
    registry = load_builtins()
    sources: list[tuple[str, object]] = []
    for mod, recipe_file in find_jar_recipes(scan, args.recipe_id):
        try:
            sources.append((mod.jar_path, read_jar_recipe(scan.modpack_path, mod, recipe_file)))
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            print(f"Warning: could not read {recipe_file.archive_path}: {exc}", file=sys.stderr)
    for pack in scan_datapacks(root, args.world or find_world_name(root)).datapacks:
        for recipe_file in pack.recipes:
            if recipe_file.recipe_id == args.recipe_id:
                try:
                    sources.append(
                        (f"pack {pack.name}", read_pack_json(root, pack, recipe_file.archive_path))
                    )
                except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
                    print(f"Warning: could not read it from {pack.name}: {exc}", file=sys.stderr)
    if not sources:
        raise CliError(f"Recipe {args.recipe_id} was not found in the mods or datapacks")
    for label, data in sources:
        print(f"== {args.recipe_id}  [{label}]")
        if isinstance(data, dict):
            print("\n".join(render_recipe(data, registry)))
        else:
            print("The file is not a JSON object.")
        print()
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    root = Path(args.server)
    if not root.is_dir():
        raise CliError(f"Not a directory: {root}")
    if args.fix and args.no_assets:
        raise CliError("--fix needs the item catalog, so it cannot be combined with --no-assets")
    if (args.unsafe_fixes or args.dry_run) and not args.fix:
        raise CliError("--unsafe-fixes and --dry-run only make sense together with --fix")
    scan = _scan(root)
    registry = load_builtins()
    version = args.mc_version or detect_minecraft_version(root)
    for integration in registry.integrations:
        if integration.minecraft and version not in integration.minecraft:
            checked = ", ".join(integration.minecraft)
            print(
                f"Warning: {integration.name} was checked against Minecraft {checked}, "
                f"this server runs {version or 'an unknown version'}",
                file=sys.stderr,
            )

    catalog = None if args.no_assets else scan_assets(scan)
    if catalog and args.skip_namespace:
        # For namespaces whose items have no assets (custom mods, KubeJS) the check is blind.
        skipped = frozenset(args.skip_namespace)
        catalog = dataclasses.replace(catalog, namespaces=catalog.namespaces - skipped)
    for warning in catalog.warnings if catalog else ():
        print(f"Warning: {warning.path}: {warning.message}", file=sys.stderr)
    if catalog:
        print(
            f"Item IDs are checked against the assets of {len(catalog.namespaces)} namespaces "
            f"({len(catalog.items)} items)."
        )
    report = check_recipes(_recipe_sources(root, scan, args), registry, args.recipe_type, catalog)
    for type_id, stats in sorted(report.described.items()):
        print(f"{type_id}: {stats.total} recipes, {stats.clean} without problems")
        ranked = sorted(stats.groups.items(), key=lambda item: -item[1].count)
        for (kind, path, message), group in ranked:
            examples = ", ".join(
                f"{recipe_id}" + (f" ({detail})" if detail else "")
                for recipe_id, detail in group.examples
            )
            print(f"    {kind:10} {path}: {message}  x{group.count}  e.g. {examples}")
    if not report.described:
        print("No recipes of the described types were found.")
    if report.undescribed and not args.recipe_type:
        print("\nNot described by any integration (most common):")
        for type_id, count in report.undescribed.most_common(args.top):
            print(f"  {count:5}  {type_id}")
    if catalog is not None and report.unknown_ids:
        _print_unknown_ids(report, catalog, args.top)
    if args.fix and catalog is not None:
        _fix_item_ids(args, root, scan, report, catalog)
    if report.disabled:
        print(f"\nDisabled recipes (empty or fabric:false), not checked: {report.disabled}")
    if report.unreadable:
        print(f"\n{report.unreadable} files are not JSON objects")
    return 0


def _cmd_items(args: argparse.Namespace) -> int:
    root = Path(args.server)
    if not root.is_dir():
        raise CliError(f"Not a directory: {root}")
    catalog = scan_assets(_scan(root), args.lang)
    for warning in catalog.warnings:
        print(f"Warning: {warning.path}: {warning.message}", file=sys.stderr)

    if not args.query and not args.namespace:
        counts = Counter(item_id.partition(":")[0] for item_id in catalog.items)
        print(f"Items: {len(catalog.items)} in {len(counts)} namespaces")
        for namespace, count in counts.most_common(args.top):
            print(f"  {count:5}  {namespace}")
        return 0

    found = catalog.search(args.query or "", namespace=args.namespace)
    shown = found if args.limit <= 0 else found[: args.limit]
    for entry in shown:
        evidence = "+".join(source.removeprefix("lang_") for source in entry.sources)
        print(f"{entry.item_id}  {entry.name or '-'}  [{evidence}]  {entry.jar_path}")
    suffix = f" (showing {len(shown)})" if len(shown) < len(found) else ""
    print(f"Items found: {len(found)}{suffix}")
    return 0


def _add_reload_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--reload", action="store_true", help="Send /reload to the server (RCON)")
    parser.add_argument("--rcon-host", help="RCON host (default: 127.0.0.1)")
    parser.add_argument("--rcon-port", type=int, help="RCON port (default: server.properties)")
    parser.add_argument(
        "--rcon-password",
        help="RCON password (default: server.properties or WORKBENCH_RCON_PASSWORD)",
    )


def _add_pack_options(
    parser: argparse.ArgumentParser, *, default_pack: str | None, with_version: bool = True
) -> None:
    parser.add_argument("server", help="Path to the server directory")
    parser.add_argument(
        "--pack",
        default=default_pack,
        required=default_pack is None,
        help="Datapack folder name",
    )
    parser.add_argument("--world", help="World folder (default: level-name from server.properties)")
    if with_version:
        parser.add_argument("--mc-version", help="Overrides version detection")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Minecraft Recipe Workbench server")
    subparsers = parser.add_subparsers(dest="command")

    scan = subparsers.add_parser("scan", help="Scan a modpack's mods directory")
    scan.add_argument("modpack", help="Path to the Minecraft modpack directory")
    scan.add_argument("--json", action="store_true", help="Print the scan result as JSON")

    recipes = subparsers.add_parser("recipes", help="Classify recipes in a modpack")
    recipes.add_argument("modpack", help="Path to the Minecraft modpack directory")
    recipes.add_argument("--status", choices=["parsed", "unsupported", "invalid"])
    recipes.add_argument("--type", dest="recipe_type")
    recipes.add_argument("--limit", type=int, default=0, help="Show N matching recipes")
    recipes.add_argument("--raw", action="store_true", help="Also print the raw JSON")

    samples = subparsers.add_parser("samples", help="Save a few real recipes per type")
    samples.add_argument("modpack", help="Path to the Minecraft modpack directory")
    samples.add_argument("out", help="Folder to write the sample JSON files to")
    samples.add_argument("--per-type", type=int, default=2)

    datapacks = subparsers.add_parser("datapacks", help="List datapacks and recipe files")
    datapacks.add_argument("server", help="Path to the server directory")
    datapacks.add_argument("--world", help="World folder (default: server.properties)")
    datapacks.add_argument("--recipes", action="store_true", help="List every recipe file")
    datapacks.add_argument("--classify", action="store_true", help="Classify recipe files")

    find = subparsers.add_parser("find", help="Find recipes that use or make an item")
    find.add_argument("server", help="Path to the server directory")
    find.add_argument("query", help="Item, fluid or tag, e.g. amethyst or minecraft:amethyst_shard")
    find.add_argument("--role", choices=["any", "input", "output"], default="any")
    find.add_argument("--exact", action="store_true", help="Match the whole ID, not a part of it")
    find.add_argument("--type", dest="recipe_type", help="Only this recipe type")
    find.add_argument("--namespace", help="Only recipes whose ID starts with this namespace")
    find.add_argument("--limit", type=int, default=30, help="Show at most N recipes (0 = all)")
    find.add_argument("--world", help="World folder (default: server.properties)")

    items = subparsers.add_parser("items", help="Look up item IDs and names from the mod assets")
    items.add_argument("server", help="Path to the server directory")
    items.add_argument("query", nargs="?", help="Part of an ID or of a display name")
    items.add_argument("--lang", default=DEFAULT_LANG, help="Language of the names, e.g. ru_ru")
    items.add_argument("--namespace", help="Only items of this namespace, e.g. create")
    items.add_argument("--limit", type=int, default=20, help="Show at most N items (0 = all)")
    items.add_argument("--top", type=int, default=15, help="Namespaces to list without a query")

    show = subparsers.add_parser("show", help="Show a recipe as its integration understands it")
    show.add_argument("server", help="Path to the server directory")
    show.add_argument("recipe_id", help="e.g. create:crushing/amethyst_block")
    show.add_argument("--world", help="World folder (default: server.properties)")

    check = subparsers.add_parser("check", help="Check recipes against the integrations")
    check.add_argument("server", help="Path to the server directory")
    check.add_argument("--type", dest="recipe_type", help="Only this recipe type")
    check.add_argument(
        "--top",
        type=int,
        default=15,
        help="How many rows to list in each list (undescribed types, unknown IDs)",
    )
    check.add_argument("--world", help="World folder (default: server.properties)")
    check.add_argument("--mc-version", help="Overrides version detection")
    check.add_argument("--no-assets", action="store_true", help="Do not check item IDs")
    check.add_argument(
        "--fix", action="store_true", help="Replace unknown item IDs by the right one"
    )
    check.add_argument(
        "--unsafe-fixes",
        action="store_true",
        help="With --fix: also use guesses, not only sure fixes",
    )
    check.add_argument("--dry-run", action="store_true", help="With --fix: show the changes only")
    check.add_argument(
        "--pack",
        default="workbench",
        help="With --fix: datapack that receives fixes of mod recipes",
    )
    _add_reload_options(check)
    check.add_argument(
        "--skip-namespace",
        action="append",
        default=[],
        metavar="NAMESPACE",
        help="Do not report unknown item IDs of this namespace (repeatable)",
    )

    listing = subparsers.add_parser("list", help="Show what a datapack disables or replaces")
    _add_pack_options(listing, default_pack=None, with_version=False)

    disable = subparsers.add_parser("disable", help="Disable recipes via a datapack")
    _add_pack_options(disable, default_pack="workbench")
    disable.add_argument("recipe_ids", nargs="+", help="e.g. create:crushing/amethyst_block")
    disable.add_argument("--loader", help="Overrides loader detection")
    disable.add_argument("--force", action="store_true", help="Replace a custom recipe")
    _add_reload_options(disable)

    edit = subparsers.add_parser("edit", help="Change fields of a recipe, keeping all others")
    _add_pack_options(edit, default_pack="workbench")
    edit.add_argument("recipe_id", help="e.g. create:crushing/amethyst_block")
    edit.add_argument(
        "--set",
        dest="edits",
        action="append",
        required=True,
        metavar="PATH=VALUE",
        help="e.g. processingTime=200 or results.0.count=4 (repeat for several fields)",
    )
    edit.add_argument("--dry-run", action="store_true", help="Show the change, write nothing")
    edit.add_argument(
        "--add", action="store_true", help="Allow fields the integration does not describe"
    )
    edit.add_argument(
        "--no-check", action="store_true", help="Do not check the change against the integration"
    )
    edit.add_argument("--loader", help="Overrides loader detection")
    _add_reload_options(edit)

    restore = subparsers.add_parser("restore", help="Bring recipes back by removing their files")
    _add_pack_options(restore, default_pack="workbench")
    restore.add_argument("recipe_ids", nargs="+", help="e.g. create:crushing/amethyst_block")
    _add_reload_options(restore)
    return parser


_COMMANDS = {
    "scan": _cmd_scan,
    "recipes": _cmd_recipes,
    "samples": _cmd_samples,
    "datapacks": _cmd_datapacks,
    "find": _cmd_find,
    "items": _cmd_items,
    "show": _cmd_show,
    "check": _cmd_check,
    "list": _cmd_list,
    "disable": _cmd_disable,
    "edit": _cmd_edit,
    "restore": _cmd_restore,
}


def main() -> int:
    parser = _build_parser()
    args = parser.parse_args()
    handler = _COMMANDS.get(args.command)
    if handler is None:
        parser.print_help()
        return 0
    try:
        return handler(args)
    except CliError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
