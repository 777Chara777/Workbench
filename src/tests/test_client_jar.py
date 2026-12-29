"""The game client JAR: finding, choosing, downloading and what it adds."""

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from rclient.launch import in_process
from rclient.session import Session, SessionError
from rserver.sources import client_jar
from rserver.sources.client_jar import (
    MANIFEST_URL,
    ClientJarError,
    download_client_jar,
    find_client_jar,
)


def _client_bytes(version: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as jar:
        jar.writestr("version.json", json.dumps({"id": version}))
        jar.writestr("assets/minecraft/textures/item/stick.png", b"stick")
        jar.writestr(
            "assets/minecraft/models/item/stick.json",
            json.dumps({"textures": {"layer0": "item/stick"}}),
        )
        jar.writestr(
            "assets/minecraft/lang/en_us.json", json.dumps({"item.minecraft.stick": "Stick"})
        )
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def no_real_launcher(monkeypatch, tmp_path) -> Path:
    folder = tmp_path / "dot-minecraft"
    monkeypatch.setattr(client_jar, "launcher_folders", lambda: [folder])
    return folder


def _opened(modpack) -> Session:
    modpack.add_mod("create", {})
    log = modpack.root / "logs" / "latest.log"
    log.parent.mkdir(exist_ok=True)
    log.write_text(f"Starting minecraft server version {modpack.profile.name}\n", encoding="utf-8")
    session = Session(in_process())
    session.open(str(modpack.root))
    return session


def _jar(folder: Path, version: str) -> Path:
    path = folder / "versions" / version / f"{version}.jar"
    path.parent.mkdir(parents=True)
    path.write_bytes(_client_bytes(version))
    return path


def test_the_launcher_folder_is_searched(modpack, no_real_launcher) -> None:
    path = _jar(no_real_launcher, modpack.profile.name)

    data = _opened(modpack).assets()

    assert (data.path, data.origin, data.warning) == (str(path), "launcher", None)


def test_a_chosen_jar_gives_vanilla_icons_and_names(modpack, tmp_path) -> None:
    session = _opened(modpack)
    assert session.assets().path is None
    assert session.icons(["minecraft:stick"]).missing == ["minecraft:stick"]
    _jar(tmp_path / "mine", modpack.profile.name)

    session.use_client_jar(str(tmp_path / "mine"))

    assert session.assets().origin == "chosen"
    assert list(session.icons(["minecraft:stick"]).icons) == ["minecraft:stick"]
    assert [i.name for i in session.search_items("minecraft:stick").items] == ["Stick"]


def test_a_file_without_textures_is_refused(modpack, tmp_path) -> None:
    other = tmp_path / "other.jar"
    with zipfile.ZipFile(other, "w") as jar:
        jar.writestr("a.txt", "a")

    with pytest.raises(SessionError, match="not a client JAR"):
        _opened(modpack).use_client_jar(str(other))


def _mojang(content: bytes, sha1: str, url: str = "https://piston-data.mojang.com/client.jar"):
    client = {"url": url, "sha1": sha1, "size": len(content)}
    pages = {
        MANIFEST_URL: {"versions": [{"id": "1.20.1", "url": "https://piston-meta.mojang.com/v"}]},
        "https://piston-meta.mojang.com/v": {"downloads": {"client": client}},
    }

    def fetch(address: str) -> io.BytesIO:
        return io.BytesIO(json.dumps(pages[address]).encode() if address in pages else content)

    return fetch


def test_a_download_is_checked_and_kept_in_the_server_folder(tmp_path) -> None:
    content = _client_bytes("1.20.1")

    path = download_client_jar(
        tmp_path, "1.20.1", _mojang(content, hashlib.sha1(content).hexdigest())
    )

    assert path.read_bytes() == content
    found = find_client_jar(tmp_path, "1.20.1")
    assert found is not None and found.origin == "downloaded"


@pytest.mark.parametrize(
    ("sha1", "url", "message"),
    [
        ("0" * 40, "https://piston-data.mojang.com/client.jar", "checksum"),
        ("0" * 40, "https://example.org/client.jar", "Not a Mojang address"),
    ],
)
def test_a_bad_download_leaves_nothing(tmp_path, sha1: str, url: str, message: str) -> None:
    with pytest.raises(ClientJarError, match=message):
        download_client_jar(tmp_path, "1.20.1", _mojang(b"data", sha1, url))

    assert not list(tmp_path.rglob("*.jar")) and not list(tmp_path.rglob("*.part"))
