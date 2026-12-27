from pydantic import BaseModel

MODPACK_SCAN = "modpack.scan"


class ModpackScanParams(BaseModel):
    modpack_path: str
    world: str | None = None
    mc_version: str | None = None
    vanilla_jar: str | None = None


class ModSummary(BaseModel):
    jar_path: str
    mod_id: str | None
    name: str | None
    version: str | None
    loader: str
    recipe_count: int


class ScanWarningSummary(BaseModel):
    path: str
    message: str


class ModpackScanData(BaseModel):
    modpack_path: str
    mod_count: int
    recipe_count: int
    mods: list[ModSummary]
    warnings: list[ScanWarningSummary]
