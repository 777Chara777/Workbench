"""Tags: reading them from mods and datapacks, merging them, looking into them."""

import io
import json
import zipfile
from typing import Any

from rserver.cli import main
from rserver.sources.tags import (
    TagEntry,
    TagFile,
    TagIndex,
    parse_tag,
    tag_location,
)
from rserver.workspace.project import Project
from rserver.workspace.queries import list_tags, show_tag, similar_tags


def _tag(values: list[Any], **extra: Any) -> dict[str, Any]:
    return {"values": values, **extra}


# --- reading single files ---


def test_a_tag_path_is_split_and_the_folder_name_is_normalised() -> None:
    assert tag_location("data/c/tags/items/ingots/iron.json") == ("c", "items", "ingots/iron")
    assert tag_location("data/c/tags/item/ingots/iron.json") == ("c", "items", "ingots/iron")
    assert tag_location("data/x/tags/worldgen/biome/cold.json") == ("x", "worldgen/biome", "cold")
    assert tag_location("data/c/recipes/iron.json") is None
    assert tag_location("data/c/tags/items.json") is None


def test_entries_can_be_ids_tags_or_objects() -> None:
    replace, entries, problems = parse_tag(
        {
            "replace": True,
            "values": [
                "minecraft:stone",
                "#c:stones",
                {"id": "a:b", "required": False},
                {"id": "#c:maybe", "required": False},
            ],
        }
    )

    assert replace and problems == []
    assert entries == (
        TagEntry("minecraft:stone", False),
        TagEntry("c:stones", True),
        TagEntry("a:b", False, required=False),
        TagEntry("c:maybe", True, required=False),
    )


def test_bad_tag_files_are_described_not_fatal() -> None:
    assert parse_tag([])[2] == ["a tag file must be an object"]
    assert parse_tag({"values": "x"})[2] == ["values must be a list"]
    replace, entries, problems = parse_tag(
        {"replace": "yes", "values": ["ok:fine", 5, "has space"]}
    )
    assert not replace and entries == (TagEntry("ok:fine", False),)
    assert problems == [
        "replace is 'yes', not true or false: the game ignores it and uses false",
        "values[1] is not a valid entry",
        "values[2] is not a valid entry",
    ]


# --- merging ---


def _file(
    tag_id: str, source: str, values: list[str], *, replace: bool = False, layer: int = 1
) -> TagFile:
    entries = tuple(
        TagEntry(v[1:], True) if v.startswith("#") else TagEntry(v, False) for v in values
    )
    return TagFile("items", tag_id, source, layer, replace, entries)


def test_files_of_one_tag_are_merged_and_each_value_knows_its_sources() -> None:
    index = TagIndex()
    index.add(_file("c:ingots", "mods/a.jar", ["a:one", "shared:x"]))
    index.add(_file("c:ingots", "mods/b.jar", ["b:two", "shared:x"]))

    tag = index.resolve("items", "c:ingots")

    assert tag is not None
    assert tag.values == {
        "a:one": ("mods/a.jar",),
        "shared:x": ("mods/a.jar", "mods/b.jar"),
        "b:two": ("mods/b.jar",),
    }
    assert [f.source for f in tag.files] == ["mods/a.jar", "mods/b.jar"]


def test_replace_throws_away_what_the_earlier_files_gave() -> None:
    index = TagIndex()
    index.add(_file("c:ingots", "mods/a.jar", ["a:one"]))
    index.add(_file("c:ingots", "pack x", ["x:only"], replace=True, layer=2))
    index.add(_file("c:ingots", "pack y", ["y:more"], layer=3))

    tag = index.resolve("items", "c:ingots")

    assert tag is not None
    assert set(tag.values) == {"x:only", "y:more"}
    assert tag.discarded == ("mods/a.jar",)


def test_a_tag_that_includes_another_is_resolved() -> None:
    index = TagIndex()
    index.add(_file("c:all", "mods/a.jar", ["#c:ingots", "a:direct"]))
    index.add(_file("c:ingots", "mods/b.jar", ["b:ingot", "#c:nuggets"]))
    index.add(_file("c:nuggets", "mods/b.jar", ["b:nugget"]))

    tag = index.resolve("items", "c:all")

    assert tag is not None
    assert tag.values == {
        "a:direct": ("mods/a.jar",),
        "b:ingot": ("mods/a.jar via #c:ingots",),
        "b:nugget": ("mods/a.jar via #c:ingots",),
    }
    assert tag.references == ("c:ingots",)


def test_a_required_reference_to_nothing_is_a_problem_but_vanilla_is_assumed() -> None:
    index = TagIndex()
    index.add(
        TagFile(
            "items",
            "c:x",
            "mods/a.jar",
            1,
            False,
            (
                TagEntry("c:gone", True),
                TagEntry("c:optional_gone", True, required=False),
                TagEntry("minecraft:planks", True),
                TagEntry("a:item", False),
            ),
        )
    )

    tag = index.resolve("items", "c:x")

    assert tag is not None
    assert tag.missing == ("c:gone",)
    assert set(tag.values) == {"a:item"}


def test_a_tag_that_includes_itself_is_reported_not_followed() -> None:
    index = TagIndex()
    index.add(_file("c:a", "mods/a.jar", ["#c:b", "x:a"]))
    index.add(_file("c:b", "mods/a.jar", ["#c:a", "x:b"]))

    tag = index.resolve("items", "c:a")

    assert tag is not None
    assert set(tag.values) == {"x:a", "x:b"}
    assert index.resolve("items", "c:b") is not None
    other = index.resolve("items", "c:b")
    assert other is not None and other.cycles == ("c:a",)
    assert tag.cycles == () and tag.broken == ("c:b",)


def test_an_unknown_tag_does_not_resolve() -> None:
    assert TagIndex().resolve("items", "c:nothing") is None


# --- reading from the server ---


def _inner_jar(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as jar:
        for name, content in files.items():
            jar.writestr(name, content)
    return buffer.getvalue()


def test_tags_come_from_mods_nested_jars_and_datapacks(modpack) -> None:
    nested = _inner_jar({modpack.tag_path("c:nested"): json.dumps(_tag(["fabric:thing"]))})
    modpack.add_mod(
        "fabric-api",
        {},
        files={
            modpack.tag_path("c:ingots"): json.dumps(_tag(["a:ingot"])),
            "META-INF/jars/convention-tags.jar": nested,
        },
    )
    modpack.add_datapack("tweaks", {}, tags={"c:ingots": _tag(["b:ingot"])})
    datapacks = modpack.root / "world" / "datapacks"
    with zipfile.ZipFile(datapacks / "zipped.zip", "w") as archive:
        archive.writestr("pack.mcmeta", json.dumps({"pack": {"pack_format": 15}}))
        archive.writestr(modpack.tag_path("c:from_zip"), json.dumps(_tag(["z:item"])))

    index = Project.open(modpack.root).tag_index

    assert index.tag_ids("items") == ["c:from_zip", "c:ingots", "c:nested"]
    ingots = index.resolve("items", "c:ingots")
    assert ingots is not None
    assert [f.source.replace("\\", "/") for f in ingots.files] == [
        "mods/fabric-api.jar",
        "pack tweaks",
    ]
    nested_tag = index.resolve("items", "c:nested")
    assert nested_tag is not None and nested_tag.files[0].source.endswith("!convention-tags.jar")
    assert index.warnings == []


def test_unreadable_tag_files_are_collected_as_warnings(modpack) -> None:
    modpack.add_mod("a", {}, files={modpack.tag_path("c:bad"): "{oops"})
    modpack.add_mod("b", {}, files={modpack.tag_path("c:odd"): json.dumps({"values": 5})})

    index = Project.open(modpack.root).tag_index

    assert any("c/tags" in w or "tags/" in w for w in index.warnings)
    assert any("values must be a list" in w for w in index.warnings)


def test_other_kinds_of_tags_are_kept_apart(modpack) -> None:
    modpack.add_mod(
        "a",
        {},
        files={
            modpack.tag_path("c:stone", "items"): json.dumps(_tag(["a:item"])),
            modpack.tag_path("c:stone", "blocks"): json.dumps(_tag(["a:block"])),
        },
    )
    project = Project.open(modpack.root)

    s = show_tag(project, "c:stone", folder="blocks").values  # type: ignore[union-attr]
    assert {k: tuple(s.replace("\\", "/") for s in v) for k, v in s.items()} == {
        "a:block": ("mods/a.jar",)
    }  # type: ignore[union-attr]
    s = show_tag(project, "c:stone").values  # type: ignore[union-attr]
    assert {k: tuple(s.replace("\\", "/") for s in v) for k, v in s.items()} == {
        "a:item": ("mods/a.jar",)
    }  # type: ignore[union-attr]
    assert project.tag_index.folders() == ["blocks", "items"]


# --- queries ---


def _server(modpack) -> Project:
    modpack.add_mod(
        "a",
        {},
        files={
            modpack.tag_path("c:ingots/iron"): json.dumps(_tag(["a:iron", "#c:missing"])),
            modpack.tag_path("c:ingots/zinc"): json.dumps(_tag(["a:zinc"])),
            modpack.tag_path("a:own"): json.dumps(_tag(["a:thing"])),
        },
    )
    modpack.add_datapack("tweaks", {}, tags={"c:ingots/iron": _tag(["b:iron"])})
    return Project.open(modpack.root)


def test_listing_filters_by_text_and_namespace(modpack) -> None:
    project = _server(modpack)

    everything = list_tags(project)
    assert [t.tag_id for t in everything] == ["a:own", "c:ingots/iron", "c:ingots/zinc"]
    assert [t.tag_id for t in list_tags(project, "ZINC")] == ["c:ingots/zinc"]
    assert [t.tag_id for t in list_tags(project, namespace="a")] == ["a:own"]
    iron = next(t for t in everything if t.tag_id == "c:ingots/iron")
    assert (iron.files, iron.values, iron.problems) == (2, 2, 1)


def test_a_missing_tag_gets_similar_suggestions(modpack) -> None:
    project = _server(modpack)

    assert similar_tags(project, "#c:ingots/iorn") == ["c:ingots/iron"]
    assert show_tag(project, "c:nothing") is None


# --- the commands ---


def _run(monkeypatch, capsys, modpack, *argv: str) -> tuple[int, str, str]:
    monkeypatch.setattr("sys.argv", ["server", "tags", *argv[:1], str(modpack.root), *argv[1:]])
    code = main()
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_tags_list_prints_counts_and_problems(modpack, monkeypatch, capsys) -> None:
    _server(modpack)

    code, out, _ = _run(monkeypatch, capsys, modpack, "list", "ingots")

    assert code == 0
    assert "c:ingots/iron" in out and "2 file(s)  2 values  (1 problem)" in out
    assert "c:ingots/zinc" in out and "a:own" not in out
    assert "Tags found: 2" in out


def test_tags_list_says_what_kinds_exist_when_nothing_matches(modpack, monkeypatch, capsys) -> None:
    _server(modpack)

    _, out, _ = _run(monkeypatch, capsys, modpack, "list", "--kind", "fluids")

    assert "Tags found: 0" in out and "Kinds of tags found: items" in out


def test_tags_show_names_files_values_and_problems(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod(
        "a",
        {},
        files={modpack.tag_path("c:iron"): json.dumps(_tag(["a:iron", "#c:missing", "shared:x"]))},
    )
    modpack.add_datapack("tweaks", {}, tags={"c:iron": _tag(["b:iron", "shared:x"], replace=True)})
    modpack.add_datapack("zzz", {}, tags={"c:iron": _tag(["shared:x"])})

    code, out, _ = _run(monkeypatch, capsys, modpack, "show", "#c:iron")

    assert code == 0
    assert "#c:iron  (items)" in out
    assert "Defined in 3 file(s), in load order:" in out
    assert "2. pack tweaks  [replace: drops what the files before it gave]" in out
    assert "the order of datapacks is kept in the world" in out
    assert "Dropped by a later replace: mods/a.jar" in out.replace("\\", "/")
    assert "Values (2):" in out and "a:iron" not in out
    assert "shared:x" in out and "pack tweaks (+1 more)" in out


def test_tags_show_can_name_every_source_and_report_problems(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod(
        "a",
        {},
        files={modpack.tag_path("c:iron"): json.dumps(_tag(["a:iron", "#c:missing"]))},
    )
    modpack.add_datapack("tweaks", {}, tags={"c:iron": _tag(["a:iron"])})

    _, out, _ = _run(monkeypatch, capsys, modpack, "show", "c:iron", "--sources")

    assert "Problem: the required tag #c:missing is not defined by any scanned source" in out
    assert "a:iron" in out and "mods/a.jar, pack tweaks" in out.replace("\\", "/")
    assert "Includes tags: #c:missing" in out


def test_tags_show_accepts_the_singular_kind_and_suggests_for_a_typo(
    modpack, monkeypatch, capsys
) -> None:
    _server(modpack)

    code, out, _ = _run(monkeypatch, capsys, modpack, "show", "c:ingots/zinc", "--kind", "item")
    assert code == 0 and "a:zinc" in out

    code, _, err = _run(monkeypatch, capsys, modpack, "show", "c:ingots/iorn")
    assert code == 2
    assert "was not found among the items tags. Did you mean c:ingots/iron?" in err


def test_a_tag_that_includes_a_broken_tag_is_broken_too() -> None:
    index = TagIndex()
    index.add(_file("c:outer", "mods/a.jar", ["#c:inner", "x:fine"]))
    index.add(_file("c:inner", "mods/a.jar", ["#c:gone"]))
    index.add(
        TagFile("items", "c:tolerant", "mods/a.jar", 1, False, (TagEntry("c:inner", True, False),))
    )

    outer = index.resolve("items", "c:outer")
    tolerant = index.resolve("items", "c:tolerant")

    assert outer is not None and outer.broken == ("c:inner",) and outer.missing == ()
    assert tolerant is not None and tolerant.broken == ()  # an optional reference may fail


def test_strict_versions_read_text_and_number_flags_but_report_them() -> None:
    replace, entries, problems = parse_tag(
        {
            "replace": "true",
            "values": [{"id": "a:b", "required": "false"}, {"id": "a:c", "required": 0}],
        },
        strict=True,
    )

    assert replace is True
    assert [e.required for e in entries] == [False, False]
    assert problems == [
        "replace is the text 'true', not true or false: the game may refuse the file",
        "values[0].required is the text 'false', not true or false: the game may refuse the file",
        "values[1].required is the number 0, not true or false: the game may refuse the file",
    ]


def test_1_20_ignores_a_flag_written_as_text() -> None:
    replace, entries, problems = parse_tag(
        {"replace": "true", "values": [{"id": "a:b", "required": "false"}]}
    )

    assert replace is False and entries[0].required is True
    assert problems == [
        "replace is the text 'true', not true or false: the game ignores it and uses false",
        "values[0].required is the text 'false', not true or false: "
        "the game ignores it and uses true",
    ]


def test_1_20_is_quiet_when_the_outcome_is_what_was_meant() -> None:
    replace, entries, problems = parse_tag(
        {
            "replace": "false",
            "values": [{"id": "a:b", "required": "true"}, {"id": "a:c", "required": 0}],
        }
    )

    assert replace is False and [e.required for e in entries] == [True, False]
    assert problems == []


def test_the_project_reads_tag_flags_as_its_version_does(modpack) -> None:
    data = {"replace": "true", "values": ["a:y"]}
    modpack.add_mod("a", {}, files={modpack.tag_path("c:t"): json.dumps(_tag(["a:x"]))})
    modpack.add_mod("b", {}, files={modpack.tag_path("c:t"): json.dumps(data)})

    project = Project.open(modpack.root, mc_version=modpack.profile.name)
    tag = show_tag(project, "c:t")

    expected = ["a:y"] if modpack.profile.strict_tags else ["a:x", "a:y"]
    assert tag is not None and sorted(tag.values) == expected


def test_listing_can_show_only_the_tags_that_cannot_load(modpack) -> None:
    modpack.add_mod(
        "a",
        {},
        files={
            modpack.tag_path("c:fine"): json.dumps(_tag(["a:x"])),
            modpack.tag_path("c:broken"): json.dumps(_tag(["#c:gone"])),
            modpack.tag_path("c:outer"): json.dumps(_tag(["#c:broken"])),
        },
    )
    project = Project.open(modpack.root)

    problems = list_tags(project, only_problems=True)

    assert [t.tag_id for t in problems] == ["c:broken", "c:outer"]
