from typing import Any, Literal

from pydantic import BaseModel, Field

RECIPE_LIST = "recipe.list"

# clean: matches its description; issues: breaks it; undescribed: no integration knows the type;
# disabled: a file that only switches a recipe off.
RecipeStatus = Literal["clean", "issues", "undescribed", "disabled"]

# none: as the mod has it; added: only datapacks define it;
# replaced: a datapack covers the mod's recipe; disabled: a datapack switches it off.
RecipeChange = Literal["none", "added", "replaced", "disabled"]


class RecipeListParams(BaseModel):
    namespace: str | None = None  # only recipes whose ID starts with this namespace
    recipe_type: str | None = None
    status: RecipeStatus | None = None
    change: RecipeChange | None = None
    query: str | None = None  # a part of the recipe ID
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)


class RecipeSummary(BaseModel):
    recipe_id: str
    source: str  # the JAR path, or "pack <name>"
    recipe_type: str | None
    status: RecipeStatus
    issue_count: int
    change: RecipeChange
    mod_source: str | None  # the JAR that has the recipe, even when a datapack covers it
    packs: list[str]  # datapacks that define it, in load order
    result: str | None  # the first item it makes, for the icon


class RecipeListData(BaseModel):
    total: int  # how many recipes matched the filters
    offset: int
    limit: int
    recipes: list[RecipeSummary]
    # What can be filtered by, counted over all recipes whatever the filters.
    namespaces: dict[str, int]
    recipe_types: dict[str, int]


RECIPE_FIND = "recipe.find"
RECIPE_SHOW = "recipe.show"

Role = Literal["input", "output", "other"]


class RecipeFindParams(BaseModel):
    item: str = Field(min_length=1)  # a full ID, "stick" for "minecraft:stick", or "#tag"
    role: Literal["any", "input", "output"] = "any"
    recipe_type: str | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)


class RecipeMention(BaseModel):
    role: Role
    path: str  # where in the recipe JSON, e.g. "results.0.item"
    value: str
    via_tag: bool  # the recipe names a tag that holds the item, not the item itself


class FoundRecipe(BaseModel):
    recipe_id: str
    source: str
    recipe_type: str | None
    mentions: list[RecipeMention]
    change: RecipeChange
    mod_source: str | None
    packs: list[str]
    result: str | None


class RecipeFindData(BaseModel):
    total: int
    offset: int
    limit: int
    item: str  # the ID that was searched for
    tags: list[str]  # item tags that hold it
    recipes: list[FoundRecipe]


class RecipeShowParams(BaseModel):
    recipe_id: str = Field(min_length=1)


class RecipeField(BaseModel):
    path: str
    label: str
    kind: str  # "stacks", "stack", "keyed_stacks", "integer" ...
    role: str
    required: bool
    value: Any  # as written in the file


class RecipeIssue(BaseModel):
    kind: str  # "invalid", "undeclared", "unknown_id", "bad_tag"
    path: str
    message: str
    detail: str


class RecipePart(BaseModel):
    """One recipe. A file has several only when it is a conditional wrapper."""

    recipe_type: str | None
    integration: str | None  # None: no integration knows the type, so there are no fields
    label: str | None
    conditions: dict[str, Any]
    fields: list[RecipeField]
    undescribed: dict[str, Any]  # fields of the file that the description does not name
    issues: list[RecipeIssue]
    missing_mods: list[str]  # it makes items of these mods, which were not found


class RecipeVersion(BaseModel):
    source: str
    effective: bool  # the version the game is expected to use
    error: str | None
    disabled: bool
    raw: Any
    parts: list[RecipePart]


class RecipeShowData(BaseModel):
    recipe_id: str
    versions: list[RecipeVersion]
