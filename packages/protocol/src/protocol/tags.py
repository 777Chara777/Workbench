from pydantic import BaseModel, Field

TAGS_LIST = "tags.list"
TAGS_SHOW = "tags.show"


class TagListParams(BaseModel):
    kind: str = "items"
    query: str | None = None
    namespace: str | None = None
    only_problems: bool = False
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)


class TagRow(BaseModel):
    tag_id: str
    files: int
    values: int
    problems: int


class TagListData(BaseModel):
    total: int
    offset: int
    limit: int
    kind: str
    tags: list[TagRow]
    kinds: list[str]
    warnings: list[str]


class TagShowParams(BaseModel):
    tag_id: str = Field(min_length=1)
    kind: str = "items"


class TagEntryData(BaseModel):
    value: str
    is_tag: bool
    required: bool


class TagFileData(BaseModel):
    source: str
    replace: bool
    entries: list[TagEntryData]


class TagValue(BaseModel):
    value: str
    sources: list[str]


class TagShowData(BaseModel):
    kind: str
    tag_id: str
    values: list[TagValue]
    files: list[TagFileData]
    references: list[str]
    missing: list[str]
    cycles: list[str]
    broken: list[str]
    discarded: list[str]
    warnings: list[str]
