from typing import Any, Literal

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


RECIPE_FIND = "recipe.find"
RECIPE_SHOW = "recipe.show"

Role = Literal["input", "output", "other"]


class RecipeFindParams(BaseModel):
    item: str = Field(min_length=1)
    role: Literal["any", "input", "output"] = "any"
    recipe_type: str | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)


class RecipeMention(BaseModel):
    role: Role
    path: str
    value: str
    via_tag: bool


class FoundRecipe(BaseModel):
    recipe_id: str
    source: str
    recipe_type: str | None
    mentions: list[RecipeMention]


class RecipeFindData(BaseModel):
    total: int
    offset: int
    limit: int
    item: str
    tags: list[str]
    recipes: list[FoundRecipe]


class RecipeShowParams(BaseModel):
    recipe_id: str = Field(min_length=1)


class RecipeField(BaseModel):
    path: str
    label: str
    kind: str
    role: str
    required: bool
    value: Any


class RecipeIssue(BaseModel):
    kind: str
    path: str
    message: str
    detail: str


class RecipePart(BaseModel):
    """One recipe. A file has several only when it is a conditional wrapper."""

    recipe_type: str | None
    integration: str | None
    label: str | None
    conditions: dict[str, Any]
    fields: list[RecipeField]
    undescribed: dict[str, Any]
    issues: list[RecipeIssue]
    missing_mods: list[str]


class RecipeVersion(BaseModel):
    source: str
    effective: bool
    error: str | None
    disabled: bool
    raw: Any
    parts: list[RecipePart]


class RecipeShowData(BaseModel):
    recipe_id: str
    versions: list[RecipeVersion]
