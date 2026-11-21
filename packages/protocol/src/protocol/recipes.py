from typing import Literal

from pydantic import BaseModel, Field

RECIPE_LIST = "recipe.list"


class RecipeListParams(BaseModel):
    mod_id: str | None = None
    recipe_type: str | None = None
    status: Literal["parsed", "unsupported", "invalid"] | None = None
    query: str | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)


class RecipeSummary(BaseModel):
    recipe_id: str
    mod_id: str | None
    recipe_type: str | None
    status: Literal["parsed", "unsupported", "invalid"]
    error: str | None


class RecipeListData(BaseModel):
    total: int  # всего подошло под фильтры
    offset: int
    limit: int
    recipes: list[RecipeSummary]
