import pytest

from rserver.workspace.detect import find_world_name, read_properties
from rserver.workspace.rcon import RconClient, RconError, resolve_rcon


def test_command_round_trip(rcon_server) -> None:
    with RconClient("127.0.0.1", rcon_server.port, "secret") as client:
        assert client.command("reload") == "Reloading!"
        assert client.command("list") == "Reloading!"

    assert rcon_server.commands == ["reload", "list"]


def test_wrong_password_is_reported(rcon_server) -> None:
    with pytest.raises(RconError, match="password"):
        RconClient("127.0.0.1", rcon_server.port, "nope").connect()


def test_unreachable_server_is_reported(closed_port) -> None:
    with pytest.raises(RconError, match="Cannot connect"):
        RconClient("127.0.0.1", closed_port, "secret").connect()


def test_settings_come_from_server_properties(tmp_path) -> None:
    (tmp_path / "server.properties").write_text(
        "# Minecraft server properties\n"
        "enable-rcon=true\n"
        "rcon.port=25580\n"
        "rcon.password=a\\:b\\=c\n",
        encoding="utf-8",
    )

    settings = resolve_rcon(tmp_path)

    assert (settings.host, settings.port, settings.password) == ("127.0.0.1", 25580, "a:b=c")


def test_rcon_disabled_gives_a_hint(tmp_path) -> None:
    (tmp_path / "server.properties").write_text("enable-rcon=false\n", encoding="utf-8")

    with pytest.raises(RconError, match="enable-rcon=true"):
        resolve_rcon(tmp_path)


def test_empty_password_gives_a_hint(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("WORKBENCH_RCON_PASSWORD", raising=False)
    (tmp_path / "server.properties").write_text(
        "enable-rcon=true\nrcon.password=\n", encoding="utf-8"
    )

    with pytest.raises(RconError, match="No RCON password"):
        resolve_rcon(tmp_path)


def test_explicit_values_win(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("WORKBENCH_RCON_PASSWORD", "from-env")

    from_env = resolve_rcon(tmp_path, port=1234)
    explicit = resolve_rcon(tmp_path, host="10.0.0.5", port=1234, password="given")

    assert (from_env.port, from_env.password) == (1234, "from-env")
    assert (explicit.host, explicit.password) == ("10.0.0.5", "given")


def test_properties_reader_skips_comments_and_missing_file(tmp_path) -> None:
    assert read_properties(tmp_path) == {}
    (tmp_path / "server.properties").write_text(
        "#comment\n\nlevel-name=my world\n", encoding="utf-8"
    )
    assert read_properties(tmp_path) == {"level-name": "my world"}
    assert find_world_name(tmp_path) == "my world"
