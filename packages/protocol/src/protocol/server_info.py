from pydantic import BaseModel, Field

INFO_GET = "info.get"
DATAPACKS_LIST = "datapacks.list"
PACK_LIST = "pack.list"
INTEGRATIONS_LIST = "integrations.list"
INTEGRATIONS_VALIDATE = "integrations.validate"


class InfoParams(BaseModel):
    full: bool = False


class FolderData(BaseModel):
    origin: str
    path: str
    files: int | None 


class InfoData(BaseModel):
    server: str
    minecraft_version: str | None
    version_source: str
    server_jar: str | None
    server_jar_recipes: int
    mod_count: int
    loader: str | None
    recipe_files: int
    world: str
    datapack_count: int
    integration_count: int
    recipe_type_count: int
    folders: list[FolderData]
    known_items_file: str
    known_items: int
    item_tags: int | None
    tag_kinds: int | None
    items: int | None
    item_namespaces: int | None


class DatapacksParams(BaseModel):
    classify: bool = False


class PackRecipeData(BaseModel):
    recipe_id: str
    kind: str | None


class DatapackData(BaseModel):
    name: str
    kind: str
    pack_format: int | None
    recipes: list[PackRecipeData]


class DatapacksData(BaseModel):
    directory: str
    datapacks: list[DatapackData]
    conflicts: dict[str, list[str]]
    warnings: list[str]


class PackListParams(BaseModel):
    pack: str = Field(min_length=1)


class PackRow(BaseModel):
    label: str
    id: str


class PackListData(BaseModel):
    pack: str
    rows: list[PackRow]
    problems: list[str]


class NoParams(BaseModel):
    pass


class IntegrationData(BaseModel):
    id: str
    name: str
    origin: str
    source: str
    recipe_types: list[str]
    replaced_types: list[str]


class IntegrationsData(BaseModel):
    integrations: list[IntegrationData]
    notes: list[str]
    problems: list[str]
    folders: list[FolderData]


class ValidateParams(BaseModel):
    files: list[str] = Field(min_length=1)


class ValidatedFile(BaseModel):
    path: str
    ok: bool
    problems: list[str]
    integration_id: str | None
    name: str | None
    recipe_types: list[str]
    replaces: dict[str, str]


class ValidateData(BaseModel):
    files: list[ValidatedFile]
