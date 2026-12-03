import json

from rserver.cli import main

RECIPE_ID = "create:crushing/zinc"
RECIPE = {"type": "create:crushing", "processingTime": 400, "results": []}


def _run(monkeypatch, *argv: str) -> int:
    monkeypatch.setattr("sys.argv", ["server", *argv])
    return main()


def _edit(monkeypatch, modpack, *extra: str) -> int:
    return _run(
        monkeypatch,
        "edit",
        str(modpack.root),
        RECIPE_ID,
        "--mc-version",
        modpack.profile.name,
        "--set",
        "processingTime=200",
        *extra,
    )


def _written(modpack) -> bool:
    path = modpack.root / "world" / "datapacks" / "workbench" / modpack.recipe_path(RECIPE_ID)
    return path.is_file() and json.loads(path.read_text(encoding="utf-8"))["processingTime"] == 200


def test_reload_is_sent_after_the_files_are_written(modpack, monkeypatch, rcon_server) -> None:
    modpack.add_mod("create", {RECIPE_ID: RECIPE})

    code = _edit(
        monkeypatch,
        modpack,
        "--reload",
        "--rcon-port",
        str(rcon_server.port),
        "--rcon-password",
        "secret",
    )

    assert code == 0
    assert _written(modpack)
    assert rcon_server.commands == ["reload"]


def test_rcon_settings_are_read_from_server_properties(modpack, monkeypatch, rcon_server) -> None:
    modpack.add_mod("create", {RECIPE_ID: RECIPE})
    (modpack.root / "server.properties").write_text(
        f"enable-rcon=true\nrcon.port={rcon_server.port}\nrcon.password=secret\n",
        encoding="utf-8",
    )

    assert _edit(monkeypatch, modpack, "--reload") == 0
    assert rcon_server.commands == ["reload"]


def test_failed_reload_keeps_the_files_and_warns(modpack, monkeypatch, capsys, closed_port) -> None:
    modpack.add_mod("create", {RECIPE_ID: RECIPE})

    code = _edit(
        monkeypatch,
        modpack,
        "--reload",
        "--rcon-port",
        str(closed_port),
        "--rcon-password",
        "secret",
    )

    assert code == 0
    assert _written(modpack)
    assert "reload failed" in capsys.readouterr().err


def test_no_reload_without_the_flag(modpack, monkeypatch, rcon_server, capsys) -> None:
    modpack.add_mod("create", {RECIPE_ID: RECIPE})

    assert _edit(monkeypatch, modpack) == 0
    assert rcon_server.commands == []
    assert "--reload" in capsys.readouterr().out


def test_dry_run_never_reloads(modpack, monkeypatch, rcon_server) -> None:
    modpack.add_mod("create", {RECIPE_ID: RECIPE})

    code = _edit(
        monkeypatch,
        modpack,
        "--dry-run",
        "--reload",
        "--rcon-port",
        str(rcon_server.port),
        "--rcon-password",
        "secret",
    )

    assert code == 0
    assert rcon_server.commands == []


def test_disable_and_restore_can_reload_too(modpack, monkeypatch, rcon_server) -> None:
    modpack.add_mod("create", {RECIPE_ID: RECIPE})
    rcon = ["--reload", "--rcon-port", str(rcon_server.port), "--rcon-password", "secret"]
    common = ["--mc-version", modpack.profile.name, *rcon]

    assert _run(monkeypatch, "disable", str(modpack.root), RECIPE_ID, *common) == 0
    assert _run(monkeypatch, "restore", str(modpack.root), RECIPE_ID, *common) == 0

    assert rcon_server.commands == ["reload", "reload"]
