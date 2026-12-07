"""`check --fix`: replace item IDs that no mod assets define."""

import json
import zipfile
from pathlib import Path
from typing import Any

from rserver.cli import main

LANG = json.dumps(
    {
        "item.create.brass_ingot": "Brass Ingot",
        "item.create.display_board": "Display Board",
        "item.createaddition.electrum_spool": "Electrum Spool",
    }
)
FILES = {"assets/create/lang/en_us.json": LANG}
DISPLAY = "create:pressing/display"


def _pressing(result: str, **extra: Any) -> dict[str, Any]:
    return {
        "type": "create:pressing",
        "ingredients": [{"item": "create:brass_ingot"}],
        "results": [{"item": result}],
        **extra,
    }


def _check(monkeypatch, capsys, modpack, *extra: str) -> tuple[int, str]:
    argv = ["server", "check", str(modpack.root), "--mc-version", modpack.profile.name, *extra]
    monkeypatch.setattr("sys.argv", argv)
    code = main()
    return code, capsys.readouterr().out


def _pack_file(modpack, pack: str, recipe_id: str = DISPLAY) -> Path:
    return modpack.root / "world" / "datapacks" / pack / modpack.recipe_path(recipe_id)


def _result_item(path: Path) -> str:
    return json.loads(path.read_text(encoding="utf-8"))["results"][0]["item"]


def test_a_sure_typo_in_a_datapack_recipe_is_fixed_where_it_is(
    modpack, monkeypatch, capsys
) -> None:
    modpack.add_mod("create", {}, files=FILES)
    modpack.add_datapack("tweaks", {DISPLAY: _pressing("create:display_beard", future={"keep": 1})})

    code, out = _check(monkeypatch, capsys, modpack, "--fix")

    assert code == 0
    assert "create:display_beard -> create:display_board  (1 letter off)" in out
    fixed = json.loads(_pack_file(modpack, "tweaks").read_text(encoding="utf-8"))
    assert fixed["results"][0]["item"] == "create:display_board"
    assert fixed["future"] == {"keep": 1}  # everything else is untouched
    _, again = _check(monkeypatch, capsys, modpack)
    assert "no mod assets define" not in again


def test_a_recipe_from_a_mod_is_overridden_in_the_workbench_pack(
    modpack, monkeypatch, capsys
) -> None:
    modpack.add_mod("create", {DISPLAY: _pressing("create:display_beard")}, files=FILES)

    _check(monkeypatch, capsys, modpack, "--fix")

    assert _result_item(_pack_file(modpack, "workbench")) == "create:display_board"
    with zipfile.ZipFile(modpack.root / "mods" / "create.jar") as jar:
        original = json.loads(jar.read(modpack.recipe_path(DISPLAY)))
    assert original["results"][0]["item"] == "create:display_beard"  # the JAR is never changed


def test_dry_run_shows_the_change_and_writes_nothing(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {DISPLAY: _pressing("create:display_beard")}, files=FILES)

    code, out = _check(monkeypatch, capsys, modpack, "--fix", "--dry-run")

    assert code == 0
    assert "Dry run: nothing was written." in out
    lines = [line.strip() for line in out.splitlines()]
    assert any(line.startswith("-") and "create:display_beard" in line for line in lines)
    assert any(line.startswith("+") and "create:display_board" in line for line in lines)
    assert not (modpack.root / "world").exists()


def test_a_guess_is_only_used_with_unsafe_fixes(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {}, files=FILES)
    modpack.add_datapack("tweaks", {DISPLAY: _pressing("create:electrum_spool")})
    other_mod = {"assets/createaddition/lang/en_us.json": LANG}
    modpack.add_mod("createaddition", {}, files=other_mod)

    _, plain = _check(monkeypatch, capsys, modpack, "--fix")

    assert "add --unsafe-fixes" in plain
    assert _result_item(_pack_file(modpack, "tweaks")) == "create:electrum_spool"

    _, unsafe = _check(monkeypatch, capsys, modpack, "--fix", "--unsafe-fixes")

    assert "createaddition:electrum_spool  (same name in another mod, unsafe)" in unsafe
    assert _result_item(_pack_file(modpack, "tweaks")) == "createaddition:electrum_spool"


def test_nothing_similar_is_left_alone(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {}, files=FILES)
    modpack.add_datapack("tweaks", {DISPLAY: _pressing("create:completely_different")})

    code, out = _check(monkeypatch, capsys, modpack, "--fix", "--unsafe-fixes")

    assert code == 0
    assert "not fixed: create:completely_different: no similar item found" in out
    assert _result_item(_pack_file(modpack, "tweaks")) == "create:completely_different"


def test_the_same_typo_in_two_recipes_is_not_a_sure_fix(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {}, files=FILES)
    other = "create:pressing/other"
    modpack.add_datapack(
        "tweaks",
        {DISPLAY: _pressing("create:display_beard"), other: _pressing("create:display_beard")},
    )

    _, plain = _check(monkeypatch, capsys, modpack, "--fix")
    assert "used in 2 recipes" in plain
    assert _result_item(_pack_file(modpack, "tweaks")) == "create:display_beard"

    _check(monkeypatch, capsys, modpack, "--fix", "--unsafe-fixes")
    assert _result_item(_pack_file(modpack, "tweaks")) == "create:display_board"
    assert _result_item(_pack_file(modpack, "tweaks", other)) == "create:display_board"


def test_two_equally_close_candidates_are_not_chosen(modpack, monkeypatch, capsys) -> None:
    lang = json.dumps({"item.create.display_board": "A", "item.create.display_beart": "B"})
    modpack.add_mod("create", {}, files={"assets/create/lang/en_us.json": lang})
    modpack.add_datapack("tweaks", {DISPLAY: _pressing("create:display_beard")})

    _, out = _check(monkeypatch, capsys, modpack, "--fix", "--unsafe-fixes")

    assert "several candidates: create:display_beart, create:display_board" in out
    assert _result_item(_pack_file(modpack, "tweaks")) == "create:display_beard"


def test_a_mod_recipe_that_a_pack_overrides_is_not_touched(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {DISPLAY: _pressing("create:display_beard")}, files=FILES)
    modpack.add_datapack("tweaks", {DISPLAY: _pressing("create:display_beard")})

    _, out = _check(monkeypatch, capsys, modpack, "--fix")

    assert out.count(f"{DISPLAY}  [") == 1  # one recipe is fixed, the mod's copy is left out
    assert "[pack tweaks -> tweaks]" in out
    assert _result_item(_pack_file(modpack, "tweaks")) == "create:display_board"
    assert not _pack_file(modpack, "workbench").exists()


def test_a_recipe_in_a_conditional_wrapper_is_not_fixed(modpack, monkeypatch, capsys) -> None:
    wrapper = {
        "type": "porting_lib:conditional",
        "recipes": [
            {
                "fabric:load_conditions": [
                    {"condition": "fabric:all_mods_loaded", "values": ["a"]}
                ],
                "recipe": _pressing("create:display_beard"),
            }
        ],
    }
    modpack.add_mod("create", {}, files=FILES)
    modpack.add_datapack("tweaks", {DISPLAY: wrapper})

    _, out = _check(monkeypatch, capsys, modpack, "--fix", "--unsafe-fixes")

    assert "inside a conditional wrapper" in out
    written = json.loads(_pack_file(modpack, "tweaks").read_text(encoding="utf-8"))
    assert written == wrapper


def test_fix_needs_the_catalog_and_unsafe_needs_fix(modpack, monkeypatch, capsys) -> None:
    modpack.add_mod("create", {}, files=FILES)

    monkeypatch.setattr("sys.argv", ["server", "check", str(modpack.root), "--fix", "--no-assets"])
    assert main() == 2
    assert "--no-assets" in capsys.readouterr().err

    monkeypatch.setattr("sys.argv", ["server", "check", str(modpack.root), "--unsafe-fixes"])
    assert main() == 2
    assert "together with --fix" in capsys.readouterr().err


def test_a_fix_can_reload_the_server(modpack, monkeypatch, capsys, rcon_server) -> None:
    modpack.add_mod("create", {DISPLAY: _pressing("create:display_beard")}, files=FILES)

    _check(
        monkeypatch,
        capsys,
        modpack,
        "--fix",
        "--reload",
        "--rcon-port",
        str(rcon_server.port),
        "--rcon-password",
        "secret",
    )

    assert rcon_server.commands == ["reload"]
