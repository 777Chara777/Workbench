from pydantic import BaseModel, Field

ASSETS_STATUS = "assets.status"
ASSETS_USE = "assets.use_client_jar"
ASSETS_DOWNLOAD = "assets.download_client"


class AssetsParams(BaseModel):
    pass


class UseClientJarParams(BaseModel):
    path: str = Field(min_length=1)  # the client JAR, or a .minecraft folder


class AssetsData(BaseModel):
    version: str | None
    path: str | None  # None: no client JAR, so no textures of the game
    origin: str | None  # "chosen", "downloaded" or "launcher"
    warning: str | None
