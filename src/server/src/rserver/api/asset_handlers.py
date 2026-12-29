"""Where the textures of the game come from."""

from __future__ import annotations

from protocol.assets import AssetsData, AssetsParams, UseClientJarParams
from rserver.sources.client_jar import ClientJarError, choose_client_jar, download_client_jar
from rserver.workspace.project import Project, ProjectError


def status(project: Project, params: AssetsParams) -> AssetsData:
    client = project.client_jar
    return AssetsData(
        version=project.minecraft_version,
        path=str(client.path) if client else None,
        origin=client.origin if client else None,
        warning=client.warning if client else None,
    )


def use_client_jar(project: Project, params: UseClientJarParams) -> AssetsData:
    try:
        choose_client_jar(project.root, params.path, project.minecraft_version)
    except ClientJarError as exc:
        raise ProjectError(str(exc)) from exc
    project.forget_assets()
    return status(project, AssetsParams())


def download(project: Project, params: AssetsParams) -> AssetsData:
    version = project.minecraft_version
    if version is None:
        raise ProjectError("The Minecraft version of the server is not known")
    try:
        download_client_jar(project.root, version)
    except ClientJarError as exc:
        raise ProjectError(str(exc)) from exc
    # What was chosen earlier would still win over the download.
    (project.root / "workbench" / "client_jar.txt").unlink(missing_ok=True)
    project.forget_assets()
    return status(project, AssetsParams())
