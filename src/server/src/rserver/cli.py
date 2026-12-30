"""Command-line entry point for the Workbench server.

This file only reads the command line and shows results. What the commands do lives in
rserver.workspace (Project, queries and changes), so the same code can serve other front ends.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from protocol.palette import Role, diff_role, paint, role_of
from protocol.wire import DEFAULT_PORT
from rserver.api.handler import ServedFolder
from rserver.api.network import WorkbenchServer
from rserver.integrations.check import CheckReport, Issue
from rserver.integrations.describe import render_recipe
from rserver.integrations.loader import (
    IntegrationError,
    load_builtins,
    load_integration_file,
    load_registry,
    user_integrations_dir,
)
from rserver.recipes.datapack_state import find_conflicts
from rserver.sources.assets import DEFAULT_LANG, ItemCatalog
from rserver.sources.suggest import suggest_items
from rserver.workspace.changes import (
    FixedRecipe,
    SkippedRecipe,
    apply_item_fixes,
    disable_recipes,
    edit_recipe,
    restore_recipes,
)
from rserver.workspace.project import Project, ProjectError, read_known_items
from rserver.workspace.queries import (
    check_project,
    collect_samples,
    list_pack,
    list_tags,
    search_recipes,
    show_tag,
    similar_tags,
)
from rserver.workspace.rcon import RconError, reload_datapacks
from rserver.workspace.tag_changes import add_to_tag, remove_from_tag


class CliError(Exception):
    """A problem with the command line itself, shown without a traceback."""


_VANILLA_JAR: str | None = None


def _open_project(server: str | Path, **options: Any) -> Project:
    """Open a server directory, taking --vanilla-jar into account."""
    return Project.open(server, vanilla_jar=_VANILLA_JAR, **options)


def _warn(message: str) -> None:
    print(f"{paint('Warning:', Role.WARNING, sys.stderr)} {message}", file=sys.stderr)


def _say(text: str, role: Role) -> None:
    print(paint(text, role))


def _print_diff(lines: Iterable[str], indent: str = "") -> None:
    for line in lines:
        _say(f"{indent}{line}", diff_role(line))


def _warn_all(messages: list[str] | tuple[str, ...]) -> None:
    for message in messages:
        _warn(message)


def _reload_or_hint(args: argparse.Namespace, root: Path) -> None:
    """Reload the datapacks on the running server over RCON, or remind the user to."""
    if not args.reload:
        print("Run /reload in the game, or add --reload to do it from here.")
        return
    try:
        settings, reply = reload_datapacks(root, args.rcon_host, args.rcon_port, args.rcon_password)
    except RconError as exc:
        _warn(f"the files were written, but the reload failed: {exc}")
        print("Run /reload in the game yourself.", file=sys.stderr)
        return
    print(
        f"Sent reload to {settings.host}:{settings.port}. The server said: {reply or '(nothing)'}"
    )


def _describe_issue(issue: Issue) -> str:
    return f"{issue.path}: {issue.message}" + (f" ({issue.detail})" if issue.detail else "")


def _split_edit(item: str) -> tuple[str, str]:
    path, separator, value = item.partition("=")
    if not separator or not path.strip():
        raise CliError(f"Use --set path=value, got {item!r}")
    return path.strip(), value


# --- reading ---------------------------------------------------------------------------------


def _warn_integrations(project: Project) -> None:
    """Say which description files were skipped, so a broken file is not silently ignored."""
    for problem in project.integration_load.problems:
        _warn(problem)


def _cmd_integrations(args: argparse.Namespace) -> int:
    if args.integrations_command == "validate":
        return _validate_integrations(args.files)
    if args.server:
        project = _open_project(args.server)
        load, folders = project.integration_load, project.integration_folders
    else:
        folders = [("user folder", user_integrations_dir())]
        load = load_registry(folders)
    registry = load.registry
    for origin in ("built-in", "user folder", "server folder"):
        group = [i for i in registry.integrations if i.origin == origin]
        if not group:
            continue
        print(f"{origin}:")
        for integration in group:
            owned = registry.owned_types(integration)
            replaced = len(integration.recipe_types) - len(owned)
            extra = f", {replaced} replaced by a later file" if replaced else ""
            where = f"  [{integration.source}]" if origin != "built-in" else ""
            print(f"  {integration.id:<26} {len(owned)} recipe types{extra}{where}")
    if load.notes:
        print("\nDescriptions that replaced another one:")
        for note in load.notes:
            print(f"  {note}")
    if load.problems:
        print("\nFiles that could not be used:")
        for problem in load.problems:
            print(f"  {problem}")
    print("\nFolders for your own descriptions (*.json):")
    for origin, folder in folders:
        count = len(list(folder.glob("*.json"))) if folder.is_dir() else None
        state = "missing" if count is None else f"{count} files"
        print(f"  {origin}: {folder}  ({state})")
    return 0


def _validate_integrations(files: list[str]) -> int:
    """Check description files against the format, the way Workbench would load them."""
    builtin = load_builtins()
    failed = 0
    for name in files:
        path = Path(name)
        try:
            integration = load_integration_file(path)
        except IntegrationError as exc:
            failed += 1
            print(f"{paint('FAILED', Role.ERROR)}  {path}")
            for problem in exc.problems:
                print(f"    {problem}")
            continue
        except (OSError, UnicodeDecodeError) as exc:
            failed += 1
            print(f"{paint('FAILED', Role.ERROR)}  {path}\n    {exc}")
            continue
        types = sorted(integration.recipe_types)
        ok = paint("OK", Role.CLEAN)
        described = f"{integration.id} ({integration.name}), {len(types)} recipe types"
        print(f"{ok}      {path}: {described}")
        for type_id in types:
            existing = builtin.integration_for(type_id)
            note = f"  (replaces the built-in description of {existing.id})" if existing else ""
            print(f"    {type_id}{note}")
    return 1 if failed else 0


def _cmd_tags(args: argparse.Namespace) -> int:
    project = _open_project(
        args.server, world=args.world, mc_version=getattr(args, "mc_version", None)
    )
    index = project.tag_index
    for warning in index.warnings[:5]:
        _warn(warning)
    if len(index.warnings) > 5:
        _warn(f"... and {len(index.warnings) - 5} more unreadable tag files")
    if args.tags_command == "list":
        return _tags_list(args, project)
    if args.tags_command == "show":
        return _tags_show(args, project)
    return _tags_edit(args, project)


def _tags_edit(args: argparse.Namespace, project: Project) -> int:
    adding = args.tags_command == "add"
    edit = add_to_tag if adding else remove_from_tag
    change = edit(
        project, args.tag, args.members, args.pack, folder=args.kind, dry_run=args.dry_run
    )
    _warn_all(change.problems)
    if change.pack_format_warning:
        _warn(change.pack_format_warning)
    print(f"Tag #{change.tag_id} ({change.folder}), pack {change.pack}")
    if change.added:
        _say(f"  adding: {', '.join(change.added)}", Role.FIXED)
    if change.removed:
        _say(f"  removing: {', '.join(change.removed)}", Role.ERROR)
    if change.already_present:
        print(f"  already in the tag: {', '.join(change.already_present)}")
    if change.not_found:
        print(f"  not in the tag: {', '.join(change.not_found)}")
    for flat in change.flattened:
        print(f"  #{flat} is replaced by its members, so that only the chosen ones are dropped")
    if change.snapshot:
        print(
            '  Note: this writes the whole tag again with "replace": true, because mods or other '
            "packs give these items. Items that mods add to the tag later will not be in it."
        )
    for warning in change.warnings:
        hint = f". Did you mean {', '.join(warning.hints)}?" if warning.hints else ""
        _warn(f"{warning.member}: {warning.message}{hint}")
    for member, sources in change.not_effective.items():
        where = ", ".join(sources)
        if adding:
            _warn(f"{member} would not be in the tag: {where or 'a later file'} replaces it")
        else:
            _warn(f"{member} is still in the tag: {where or 'a later file'} adds it again")
    if change.unchanged:
        print("Nothing to change.")
        return 0
    _print_diff(change.diff)
    if args.dry_run:
        _say("Dry run: nothing was written.", Role.MUTED)
        return 0
    for file in change.written:
        _say(f"  wrote {file}", Role.FIXED)
    for file in change.deleted:
        _say(f"  deleted {file}", Role.FIXED)
    _reload_or_hint(args, project.root)
    return 0


def _tags_list(args: argparse.Namespace, project: Project) -> int:
    summaries = list_tags(
        project,
        args.query,
        folder=args.kind,
        namespace=args.namespace,
        only_problems=args.problems,
    )
    shown = summaries if args.limit <= 0 else summaries[: args.limit]
    for tag in shown:
        problems = (
            f"  ({tag.problems} problem{'s' if tag.problems != 1 else ''})" if tag.problems else ""
        )
        problems = paint(problems, Role.ERROR) if problems else ""
        print(f"{tag.tag_id:<48} {tag.files} file(s)  {tag.values} values{problems}")
    suffix = f" (showing {len(shown)})" if len(shown) < len(summaries) else ""
    print(f"Tags found: {len(summaries)}{suffix}")
    if not summaries:
        print(f"Kinds of tags found: {', '.join(project.tag_index.folders()) or 'none'}")
    return 0


def _tags_show(args: argparse.Namespace, project: Project) -> int:
    tag = show_tag(project, args.tag, folder=args.kind)
    if tag is None:
        message = f"Tag {args.tag.removeprefix('#')} was not found among the {args.kind} tags"
        hints = similar_tags(project, args.tag, folder=args.kind)
        if hints:
            message += f". Did you mean {', '.join(hints)}?"
        raise CliError(message)
    print(f"#{tag.tag_id}  ({tag.folder})")
    print(f"Defined in {len(tag.files)} file(s), in load order:")
    for number, file in enumerate(tag.files, start=1):
        note = "  [replace: drops what the files before it gave]" if file.replace else ""
        print(f"  {number}. {file.source}{note}")
    if any(file.replace and file.source.startswith("pack ") for file in tag.files):
        print(
            "  Note: the order of datapacks is kept in the world, not in their files; "
            "alphabetical order is assumed."
        )
    if tag.discarded:
        print(f"Dropped by a later replace: {', '.join(tag.discarded)}")
    if tag.references:
        print("Includes tags: " + ", ".join(f"#{reference}" for reference in tag.references))
    problem = paint("Problem:", Role.ERROR)
    for reference in tag.missing:
        print(f"{problem} the required tag #{reference} is not defined by any scanned source")
    for reference in tag.cycles:
        print(f"{problem} #{reference} leads back to this tag")
    for reference in tag.broken:
        print(f"{problem} the required tag #{reference} cannot load, it has a problem of its own")
    members = sorted(tag.values.items())
    shown = members if args.limit <= 0 else members[: args.limit]
    print(f"\nValues ({len(members)}):")
    for member, sources in shown:
        if args.sources or len(sources) == 1:
            where = ", ".join(sources)
        else:
            where = f"{sources[0]} (+{len(sources) - 1} more)"
        print(f"  {member:<46} {where}")
    if len(shown) < len(members):
        print(f"  ... and {len(members) - len(shown)} more (see --limit)")
    return 0


def _cmd_info(args: argparse.Namespace) -> int:
    """What was found in a server directory, and where it was looked for."""
    project = _open_project(args.server, world=args.world, mc_version=args.mc_version)
    print(f"Server:       {project.root}")
    version = project.minecraft_version
    print(f"Minecraft:    {version or 'unknown'} (from {project.version_source})")
    vanilla = project.vanilla
    if vanilla is None:
        print(
            "Server jar:   not found. Recipes, tags and items of the game itself are missing.\n"
            "              Point to it with --vanilla-jar (before the command)\n"
            "              or with the environment variable WORKBENCH_VANILLA_JAR."
        )
    else:
        count = len(vanilla.mod.recipes)
        print(f"Server jar:   {vanilla.mod.jar_path} ({count} recipe files)")
    try:
        mods = [mod for mod in project.scan.mods if mod.loader not in ("vanilla", "platform")]
    except ProjectError as exc:
        print(f"Mods:         {exc}")
    else:
        loaders = Counter(mod.loader for mod in mods if mod.loader != "unknown")
        loader = f", mostly {loaders.most_common(1)[0][0]}" if loaders else ""
        recipes = sum(len(mod.recipes) for mod in mods)
        print(f"Mods:         {len(mods)} JARs{loader}, {recipes} recipe files")
    packs = project.datapacks.datapacks
    print(f"World:        {project.world}, {len(packs)} datapacks")
    registry = project.registry
    types = sum(len(i.recipe_types) for i in registry.integrations)
    print(f"Descriptions: {len(registry.integrations)} integrations, {types} recipe types")
    for origin, folder in project.integration_folders:
        print(f"              {origin}: {folder}  ({'found' if folder.is_dir() else 'missing'})")
    listed, wildcards = read_known_items(project.known_items_file)
    if listed or wildcards:
        entries = len(listed) + len(wildcards)
        print(f"Known items:  {project.known_items_file} ({entries} entries)")
    if args.full:
        index = project.tag_index
        catalog = project.catalog()
        print(
            f"Tags:         {len(index.tag_ids('items'))} item tags, {len(index.folders())} kinds"
        )
        namespaces = len(catalog.namespaces)
        print(f"Items:        {len(catalog.items)} known, from {namespaces} namespaces")
    return 0


def _cmd_scan(args: argparse.Namespace) -> int:
    result = Project(args.modpack).scan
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
        _warn(f"{warning.path}: {warning.message}")
    return 0


def _cmd_samples(args: argparse.Namespace) -> int:
    samples = collect_samples(Project(args.modpack), args.per_type)
    for sample in samples:
        safe_type = sample.recipe_type.replace(":", "__")
        safe_id = sample.recipe_id.replace(":", "__").replace("/", "__")
        target = Path(args.out) / safe_type / f"{safe_id}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(sample.data, ensure_ascii=False, indent=2) + "\n"
        target.write_text(text, encoding="utf-8")
    print(f"Saved {len(samples)} samples to {args.out}")
    return 0


def _cmd_datapacks(args: argparse.Namespace) -> int:
    project = _open_project(args.server, world=args.world)
    found = project.datapacks
    items = project.classify_datapacks() if args.classify else []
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
        print(f"{paint('Conflict:', Role.WARNING)} {recipe_id} is in {', '.join(names)}")
    for warning in found.warnings:
        _warn(f"{warning.path}: {warning.message}")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    project = _open_project(args.server, world=args.world)
    listing = list_pack(project, args.pack)
    _warn_all(listing.problems)
    counts = Counter(label for label, _ in listing.rows)
    print(f"Datapack {args.pack}: {counts['disabled']} disabled, {counts['custom']} custom")
    for label, recipe_id in listing.rows:
        print(f"  {paint(f'{label:8}', role_of(label))}  {recipe_id}")
    return 0


def _cmd_find(args: argparse.Namespace) -> int:
    project = _open_project(args.server, world=args.world)
    _warn_integrations(project)
    hits = search_recipes(
        project,
        args.query,
        exact=args.exact,
        role=args.role,
        recipe_type=args.recipe_type,
        namespace=args.namespace,
    )
    shown = hits if args.limit <= 0 else hits[: args.limit]
    for hit in shown:
        role = Role.OVERRIDDEN if hit.source.startswith("pack ") else Role.MUTED
        source = paint(hit.source, role)
        print(f"{hit.recipe_id}  [{hit.recipe_type or '?'}]  {source}")
        for mention in hit.mentions[:3]:
            print(f"    {mention.role:6}  {mention.path} = {mention.value}")
        if len(hit.mentions) > 3:
            print(f"    ... and {len(hit.mentions) - 3} more")
    suffix = f" (showing {len(shown)})" if len(shown) < len(hits) else ""
    print(f"Recipes found: {len(hits)}{suffix}")
    if shown:
        print("Change one with: server edit <server> <recipe id> --set PATH=VALUE")
    return 0


def _cmd_show(args: argparse.Namespace) -> int:
    project = _open_project(args.server, world=args.world)
    _warn_integrations(project)
    sources = project.read_recipe(args.recipe_id)
    _warn_all([source.error for source in sources if source.error])
    readable = [source for source in sources if source.error is None]
    if not readable:
        raise CliError(f"Recipe {args.recipe_id} was not found in the mods or datapacks")
    for source in readable:
        print(f"== {args.recipe_id}  [{source.label}]")
        if isinstance(source.data, dict):
            print("\n".join(render_recipe(source.data, project.registry)))
        else:
            print("The file is not a JSON object.")
        print()
    return 0


def _cmd_items(args: argparse.Namespace) -> int:
    catalog = _open_project(args.server).catalog(args.lang)
    for warning in catalog.warnings:
        _warn(f"{warning.path}: {warning.message}")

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


def _print_unknown_ids(report: CheckReport, catalog: ItemCatalog, top: int) -> None:
    """List each item ID no mod assets define, with the items it may have been meant to be."""
    rows = sorted(report.unknown_ids.items(), key=lambda row: (-len(row[1]), row[0]))
    print("\nItem IDs that no mod assets define (typos?):")
    for item_id, recipes in rows[:top]:
        shown = ", ".join(recipes[:3]) + (
            f" and {len(recipes) - 3} more" if len(recipes) > 3 else ""
        )
        noun = "recipe" if len(recipes) == 1 else "recipes"
        print(f"  {paint(item_id, Role.ERROR)}  ({len(recipes)} {noun}: {shown})")
        hints = suggest_items(catalog, item_id)
        if hints:
            print(f"      did you mean {', '.join(hint.describe() for hint in hints)}?")
        else:
            print("      no similar item found")
    if len(rows) > top:
        print(f"  ... and {len(rows) - top} more (see --top)")


def _print_bad_tags(project: Project, report: CheckReport, top: int) -> None:
    rows = sorted(report.bad_tags.items(), key=lambda row: (-len(row[1]), row[0].tag_id))
    print("\nTags that recipes need but cannot use:")
    for tag, recipes in rows[:top]:
        shown = ", ".join(recipes[:3]) + (
            f" and {len(recipes) - 3} more" if len(recipes) > 3 else ""
        )
        noun = "recipe" if len(recipes) == 1 else "recipes"
        kind = "" if tag.folder == "items" else f" [{tag.folder}]"
        name = paint(f"#{tag.tag_id}", Role.ERROR)
        print(f"  {name}{kind}: {tag.reason}  ({len(recipes)} {noun}: {shown})")
        if not project.tag_index.has(tag.folder, tag.tag_id):
            hints = similar_tags(project, tag.tag_id, folder=tag.folder)
            if hints:
                print(f"      did you mean {', '.join(hints)}?")
    if len(rows) > top:
        print(f"  ... and {len(rows) - top} more (see --top)")


def _print_absent(report: CheckReport) -> None:
    print("\nRecipes that make items of mods which were not found:")
    for namespace, recipes in sorted(report.absent.items()):
        ids = [recipe_id for recipe_id, _ in recipes]
        shown = ", ".join(ids[:3]) + (f" and {len(ids) - 3} more" if len(ids) > 3 else "")
        sources = ", ".join(sorted({source for _, source in recipes}))
        noun = "recipe" if len(ids) == 1 else "recipes"
        print(f"  {paint(namespace, Role.WARNING)}: {len(ids)} {noun} from {sources}")
        print(f"      {shown}")


def _cmd_check(args: argparse.Namespace) -> int:
    project = _open_project(args.server, world=args.world, mc_version=args.mc_version)
    _warn_integrations(project)
    if args.fix and args.no_assets:
        raise CliError("--fix needs the item catalog, so it cannot be combined with --no-assets")
    if (args.unsafe_fixes or args.dry_run) and not args.fix:
        raise CliError("--unsafe-fixes and --dry-run only make sense together with --fix")

    outcome = check_project(
        project,
        only_type=args.recipe_type,
        use_assets=not args.no_assets,
        skip_namespaces=tuple(args.skip_namespace),
    )
    report, catalog = outcome.report, outcome.catalog
    _warn_all(outcome.warnings)
    if catalog:
        print(
            f"Item IDs are checked against the assets of {len(catalog.namespaces)} namespaces "
            f"({len(catalog.items)} items)."
        )
    for type_id, stats in sorted(report.described.items()):
        role = Role.CLEAN if stats.clean == stats.total else Role.WARNING
        clean = paint(f"{stats.clean} without problems", role)
        print(f"{type_id}: {stats.total} recipes, {clean}")
        ranked = sorted(stats.groups.items(), key=lambda item: -item[1].count)
        for (kind, path, message), group in ranked:
            examples = ", ".join(
                f"{recipe_id}" + (f" ({detail})" if detail else "")
                for recipe_id, detail in group.examples
            )
            label = paint(f"{kind:10}", role_of(kind))
            print(f"    {label} {path}: {message}  x{group.count}  e.g. {examples}")
    if not report.described:
        print("No recipes of the described types were found.")
    if report.undescribed and not args.recipe_type:
        print("\nNot described by any integration (most common):")
        for type_id, count in report.undescribed.most_common(args.top):
            print(f"  {count:5}  {type_id}")
    if catalog is not None and report.unknown_ids:
        _print_unknown_ids(report, catalog, args.top)
    if report.absent:
        _print_absent(report)
    if report.bad_tags:
        _print_bad_tags(project, report, args.top)
    if report.guarded:
        print(f"\nRecipes with load conditions, tag problems not reported: {report.guarded}")
    if args.fix and catalog is not None:
        _fix_item_ids(args, project, report, catalog)
    if report.disabled:
        print(f"\nDisabled recipes (empty or fabric:false), not checked: {report.disabled}")
    if report.unreadable:
        print(f"\n{report.unreadable} files are not JSON objects")
    return 0


def _fix_item_ids(
    args: argparse.Namespace, project: Project, report: CheckReport, catalog: ItemCatalog
) -> None:
    outcome = apply_item_fixes(
        project,
        report,
        catalog,
        unsafe=args.unsafe_fixes,
        dry_run=args.dry_run,
        pack_name=args.pack,
    )
    plan = outcome.plan
    print("\nAutomatic fixes:")
    if not plan.fixes and not plan.not_fixed:
        print("  nothing to fix")
        return
    for fix in plan.fixes:
        label = "" if fix.safe else ", unsafe"
        replacement = paint(fix.replacement, Role.FIXED if fix.safe else Role.WARNING)
        print(f"  {fix.item_id} -> {replacement}  ({fix.reason}{label})")
    for skipped in plan.not_fixed:
        print(f"  {paint('not fixed:', Role.WARNING)} {skipped.item_id}: {skipped.reason}")
    if not plan.fixes:
        return

    print()
    for item in outcome.items:
        if isinstance(item, SkippedRecipe):
            print(f"  {paint('skipped', Role.WARNING)} {item.recipe_id}: {item.reason}")
        elif isinstance(item, FixedRecipe):
            print(f"  {item.recipe_id}  [{item.source} -> {item.target}]")
            for path, old, new in item.changes:
                print(f"      {path}: {old} -> {new}")
            if item.diff:
                _print_diff(item.diff, "      ")
    if outcome.dry_run:
        _say("Dry run: nothing was written.", Role.MUTED)
        return
    for file in outcome.written:
        _say(f"  wrote {file}", Role.FIXED)
    if outcome.written:
        _reload_or_hint(args, project.root)


# --- changing --------------------------------------------------------------------------------


def _cmd_disable(args: argparse.Namespace) -> int:
    project = _open_project(args.server, world=args.world, mc_version=args.mc_version)
    result = disable_recipes(
        project, args.pack, args.recipe_ids, force=args.force, loader=args.loader
    )
    _warn_all(result.problems)
    if result.pack_format_warning:
        _warn(result.pack_format_warning)
    for recipe_id in result.already_disabled:
        _say(f"Skip: {recipe_id} is already disabled in {args.pack}", Role.DISABLED)
    for recipe_id in result.kept_custom:
        skip = paint("Skip:", Role.WARNING, sys.stderr)
        print(
            f"{skip} {recipe_id} has a custom recipe in {args.pack} "
            "(use --force to replace it with a disabled one)",
            file=sys.stderr,
        )
    for recipe_id in result.not_found:
        _warn(f"{recipe_id} was not found in the scanned mods")
    if not result.changed:
        print("Nothing to change.")
        return 0
    print(f"Loader: {result.loader}, Minecraft: {result.profile.name}")
    for file in result.written:
        _say(f"  wrote {file}", Role.FIXED)
    _reload_or_hint(args, project.root)
    return 0


def _cmd_restore(args: argparse.Namespace) -> int:
    project = _open_project(args.server, world=args.world, mc_version=args.mc_version)
    result = restore_recipes(project, args.pack, args.recipe_ids)
    _warn_all(result.problems)
    if result.pack_format_warning:
        _warn(result.pack_format_warning)
    for recipe_id in result.not_in_pack:
        skip = paint("Skip:", Role.WARNING, sys.stderr)
        print(f"{skip} {recipe_id} is not in {args.pack}", file=sys.stderr)
    if not result.changed:
        print("Nothing to change.")
        return 0
    for file in result.deleted:
        _say(f"  deleted {file}", Role.FIXED)
    _reload_or_hint(args, project.root)
    return 0


def _cmd_edit(args: argparse.Namespace) -> int:
    project = _open_project(args.server, world=args.world, mc_version=args.mc_version)
    _warn_integrations(project)
    edits = [_split_edit(item) for item in args.edits]
    result = edit_recipe(
        project,
        args.recipe_id,
        edits,
        args.pack,
        allow_new=args.add,
        check=not args.no_check,
        dry_run=args.dry_run,
        loader=args.loader,
    )
    _warn_all(result.problems)
    if result.pack_format_warning:
        _warn(result.pack_format_warning)
    if result.jar_warning:
        print(f"{paint('Warning:', Role.WARNING)} {result.jar_warning}")
    for note in result.notes:
        print(f"Note: {note}")
    for item_warning in result.item_warnings:
        _warn(_describe_issue(item_warning.issue))
        if item_warning.hints:
            hints = ", ".join(hint.describe() for hint in item_warning.hints)
            print(f"  Did you mean {hints}?", file=sys.stderr)
    if result.unchanged:
        print("No changes: the values are already the same.")
        return 0
    _print_diff(result.diff)
    if result.other_packs:
        _warn(
            f"{args.recipe_id} is also defined in {', '.join(result.other_packs)}. "
            "Which pack wins depends on the pack order in the world."
        )
    if args.dry_run:
        _say("Dry run: nothing was written.", Role.MUTED)
        return 0
    for file in result.written:
        _say(f"  wrote {file}", Role.FIXED)
    _reload_or_hint(args, project.root)
    return 0


# --- the command line ------------------------------------------------------------------------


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


def _cmd_serve(args: argparse.Namespace) -> int:
    token = args.token or os.environ.get("WORKBENCH_TOKEN")
    if not Path(args.server, "mods").is_dir():
        raise CliError(f"No 'mods' folder in {args.server}")
    served = ServedFolder(
        str(Path(args.server).resolve()), args.world, args.mc_version, _VANILLA_JAR
    )
    try:
        server = WorkbenchServer(served, args.host, args.port, token)
    except (ValueError, OSError) as exc:
        raise CliError(f"Cannot listen on {args.host}:{args.port}: {exc}") from exc
    with server:
        protected = "token required" if token else "no token"
        print(f"Serving {served.path} on {args.host}:{args.port} ({protected}). Ctrl+C stops.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Stopped.")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Minecraft Recipe Workbench server")
    parser.add_argument(
        "--vanilla-jar",
        help="The Minecraft server JAR, if it is not found by itself (goes before the command)",
    )
    subparsers = parser.add_subparsers(dest="command")

    serve = subparsers.add_parser("serve", help="Answer protocol requests over the network")
    serve.add_argument("server", help="Path to the server directory")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    serve.add_argument(
        "--token", help="Required from clients (or set WORKBENCH_TOKEN); needed beyond localhost"
    )
    serve.add_argument("--world", help="World folder (default: server.properties)")
    serve.add_argument("--mc-version", help="Overrides version detection")

    scan = subparsers.add_parser("scan", help="Scan a modpack's mods directory")
    scan.add_argument("modpack", help="Path to the Minecraft modpack directory")
    scan.add_argument("--json", action="store_true", help="Print the scan result as JSON")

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

    info = subparsers.add_parser("info", help="Show what was found in a server directory")
    info.add_argument("server", help="Path to the server directory")
    info.add_argument("--world", help="World folder (default: server.properties)")
    info.add_argument("--mc-version", help="Overrides version detection")
    info.add_argument("--full", action="store_true", help="Also count tags and items (slower)")

    integrations = subparsers.add_parser(
        "integrations", help="Show the loaded descriptions or validate description files"
    )
    integration_commands = integrations.add_subparsers(dest="integrations_command", required=True)
    integrations_list = integration_commands.add_parser(
        "list", help="Show which descriptions are loaded and where they come from"
    )
    integrations_list.add_argument("server", nargs="?", help="Server directory, to include its own")
    integrations_validate = integration_commands.add_parser(
        "validate", help="Check description files against the format"
    )
    integrations_validate.add_argument("files", nargs="+", help="Description files (*.json)")

    tags = subparsers.add_parser("tags", help="Look into tags: what they contain and where from")
    tag_commands = tags.add_subparsers(dest="tags_command", required=True)
    tags_list = tag_commands.add_parser("list", help="List tags, merged from all their files")
    tags_list.add_argument("server", help="Path to the server directory")
    tags_list.add_argument("query", nargs="?", help="Part of a tag ID, e.g. ingots")
    tags_list.add_argument("--namespace", help="Only tags of this namespace, e.g. c")
    tags_list.add_argument("--limit", type=int, default=40, help="Show at most N tags (0 = all)")
    tags_list.add_argument("--problems", action="store_true", help="Only tags that cannot load")
    tags_show = tag_commands.add_parser("show", help="Show what one tag contains and where from")
    tags_show.add_argument("server", help="Path to the server directory")
    tags_show.add_argument("tag", help="Tag ID, e.g. c:ingots/iron (a leading # is fine)")
    tags_show.add_argument("--sources", action="store_true", help="Name every source of a value")
    tags_show.add_argument("--limit", type=int, default=100, help="Show at most N values (0 = all)")
    for verb, text in (
        ("add", "Add items or #tags to a tag"),
        ("remove", "Take items out of a tag"),
    ):
        tags_edit = tag_commands.add_parser(verb, help=text)
        tags_edit.add_argument("server", help="Path to the server directory")
        tags_edit.add_argument("tag", help="Tag ID, e.g. c:ingots/iron")
        tags_edit.add_argument("members", nargs="+", help="Items (mod:item) or tags (#mod:tag)")
        tags_edit.add_argument("--kind", default="items", help="items, blocks, fluids ...")
        tags_edit.add_argument("--world", help="World folder (default: server.properties)")
        tags_edit.add_argument("--pack", default="workbench", help="Datapack that gets the change")
        tags_edit.add_argument("--mc-version", help="Overrides version detection")
        tags_edit.add_argument("--dry-run", action="store_true", help="Show the change only")
        _add_reload_options(tags_edit)
    for tag_parser in (tags_list, tags_show):
        tag_parser.add_argument("--kind", default="items", help="items, blocks, fluids ...")
        tag_parser.add_argument("--world", help="World folder (default: server.properties)")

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
    "serve": _cmd_serve,
    "scan": _cmd_scan,
    "info": _cmd_info,
    "tags": _cmd_tags,
    "integrations": _cmd_integrations,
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
    global _VANILLA_JAR
    _VANILLA_JAR = args.vanilla_jar
    try:
        return handler(args)
    except (CliError, ProjectError) as exc:
        print(f"{paint('Error:', Role.ERROR, sys.stderr)} {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
