"""Shared fixtures: fake modpacks built for each supported Minecraft version."""

from __future__ import annotations

import io
import json
import socket
import struct
import threading
import zipfile
from pathlib import Path
from typing import Any

import pytest

from rserver.versions import PROFILES, VersionProfile


class ModpackBuilder:
    def __init__(self, root: Path, profile: VersionProfile) -> None:
        self.root = root
        self.profile = profile

    def recipe_path(self, recipe_id: str) -> str:
        namespace, _, path = recipe_id.partition(":")
        return f"data/{namespace}/{self.profile.recipe_dir}/{path}.json"

    def tag_path(self, tag_id: str, folder: str = "items") -> str:
        namespace, _, path = tag_id.partition(":")
        return f"data/{namespace}/tags/{self.profile.tag_folder(folder)}/{path}.json"

    def add_vanilla(
        self,
        *,
        recipes: dict[str, Any] | None = None,
        tags: dict[str, Any] | None = None,
        items: tuple[str, ...] = ("stick", "iron_ingot", "stone"),
        version: str = "1.20.1",
        bundled: bool = True,
        name: str = "server.jar",
    ) -> Path:
        """Write a Minecraft server jar: the way 1.18+ ships it (bundled) or as one plain jar."""
        files: dict[str, str] = {
            "version.json": json.dumps({"id": version}),
            "data/minecraft/advancements/story/root.json": "{}",
        }
        for recipe_id, data in (recipes or {}).items():
            files[self.recipe_path(recipe_id)] = json.dumps(data)
        for tag_id, data in (tags or {}).items():
            files[self.tag_path(tag_id)] = json.dumps(data)
        lang = {f"item.minecraft.{item}": item.replace("_", " ").title() for item in items}
        files["assets/minecraft/lang/en_us.json"] = json.dumps(lang)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as inner:
            for path, content in files.items():
                inner.writestr(path, content)
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w") as jar:
            if bundled:
                inner_path = f"META-INF/versions/{version}/server-{version}.jar"
                jar.writestr(
                    "META-INF/versions.list", f"abc123\t{version}\t{version}/server-{version}.jar\n"
                )
                jar.writestr(inner_path, buffer.getvalue())
                jar.writestr("net/minecraft/bundler/Main.class", b"")
            else:
                for path, content in files.items():
                    jar.writestr(path, content)
        return target

    def add_mod(
        self, mod_id: str, recipes: dict[str, Any], files: dict[str, str | bytes] | None = None
    ) -> None:
        mods = self.root / "mods"
        mods.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(mods / f"{mod_id}.jar", "w") as jar:
            jar.writestr("fabric.mod.json", json.dumps({"id": mod_id}))
            for recipe_id, data in recipes.items():
                jar.writestr(self.recipe_path(recipe_id), json.dumps(data))
            for name, content in (files or {}).items():
                jar.writestr(name, content)

    def add_datapack(
        self, name: str, recipes: dict[str, Any], tags: dict[str, Any] | None = None
    ) -> Path:
        pack = self.root / "world" / "datapacks" / name
        pack.mkdir(parents=True, exist_ok=True)
        meta = {"pack": {"pack_format": self.profile.pack_format, "description": name}}
        (pack / "pack.mcmeta").write_text(json.dumps(meta), encoding="utf-8")
        for recipe_id, data in recipes.items():
            target = pack / self.recipe_path(recipe_id)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(data), encoding="utf-8")
        for tag_id, data in (tags or {}).items():
            target = pack / self.tag_path(tag_id)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(data), encoding="utf-8")
        return pack


@pytest.fixture(params=list(PROFILES.values()), ids=lambda profile: profile.name)
def profile(request: pytest.FixtureRequest) -> VersionProfile:
    return request.param


@pytest.fixture
def modpack(tmp_path: Path, profile: VersionProfile) -> ModpackBuilder:
    return ModpackBuilder(tmp_path, profile)


class FakeRconServer:
    """Speaks just enough RCON to test the client: auth, then commands."""

    def __init__(self, password: str = "secret", reply: str = "Reloading!") -> None:
        self.password = password
        self.reply = reply
        self.commands: list[str] = []
        self._listener = socket.socket()
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(5)
        self.port: int = self._listener.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self) -> None:
        self._listener.close()

    def _serve(self) -> None:
        while True:
            try:
                connection, _ = self._listener.accept()
            except OSError:
                return
            with connection:
                self._handle(connection)

    def _handle(self, connection: socket.socket) -> None:
        try:
            while (packet := self._read(connection)) is not None:
                request_id, kind, body = packet
                if kind == 3:
                    accepted = body == self.password
                    self._send(connection, request_id if accepted else -1, 2, "")
                elif kind == 2:
                    self.commands.append(body)
                    self._send(connection, request_id, 0, self.reply)
        except OSError:
            return

    @staticmethod
    def _read(connection: socket.socket) -> tuple[int, int, str] | None:
        header = connection.recv(4)
        if len(header) < 4:
            return None
        (length,) = struct.unpack("<i", header)
        data = b""
        while len(data) < length:
            chunk = connection.recv(length - len(data))
            if not chunk:
                return None
            data += chunk
        request_id, kind = struct.unpack("<ii", data[:8])
        return request_id, kind, data[8:-2].decode("utf-8")

    @staticmethod
    def _send(connection: socket.socket, request_id: int, kind: int, body: str) -> None:
        payload = struct.pack("<ii", request_id, kind) + body.encode("utf-8") + b"\x00\x00"
        connection.sendall(struct.pack("<i", len(payload)) + payload)


@pytest.fixture
def rcon_server():
    server = FakeRconServer()
    yield server
    server.close()


@pytest.fixture
def closed_port() -> int:
    """A local port where nothing is listening."""
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port: int = probe.getsockname()[1]
    probe.close()
    return port


@pytest.fixture(autouse=True)
def _isolated_config(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tests must not read the descriptions in the real user folder of whoever runs them."""
    monkeypatch.setenv("WORKBENCH_CONFIG_DIR", str(tmp_path_factory.mktemp("config")))
