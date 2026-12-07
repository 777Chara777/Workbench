from typing import Literal

from pydantic import BaseModel, Field

RECIPE_LIST = "recipe.list"

RecipeStatus = Literal["clean", "issues", "undescribed", "disabled"]


class RecipeListParams(BaseModel):
    namespace: str | None = None  # only recipes whose ID starts with this namespace
    recipe_type: str | None = None
    status: RecipeStatus | None = None
    query: str | None = None  # a part of the recipe ID
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)


class RecipeSummary(BaseModel):
    recipe_id: str
    source: str  # the JAR path, or "pack <name>"
    recipe_type: str | None
    status: RecipeStatus
    issue_count: int


class RecipeListData(BaseModel):
    total: int  # how many recipes matched the filters
    offset: int
    limit: int
    recipes: list[RecipeSummary]
