from pydantic import BaseModel, Field

ITEMS_SEARCH = "items.search"


class ItemSearchParams(BaseModel):
    query: str = ""
    namespace: str | None = None
    lang: str = "en_us"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)


class ItemSummary(BaseModel):
    item_id: str
    name: str | None
    jar_path: str
    sources: list[str]
    texture: str | None


class ItemSearchData(BaseModel):
    total: int
    offset: int
    limit: int
    items: list[ItemSummary]
    namespaces: dict[str, int]
    warnings: list[str]
