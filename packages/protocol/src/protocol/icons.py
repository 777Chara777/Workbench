from pydantic import BaseModel, Field

ICONS_GET = "icons.get"


class IconsParams(BaseModel):
    item_ids: list[str] = Field(min_length=1, max_length=200)


class IconsData(BaseModel):
    icons: dict[str, str]  # item ID -> PNG file, base64
    missing: list[str]
