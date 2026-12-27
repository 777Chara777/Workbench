from typing import Self

from pydantic import BaseModel, Field, model_validator

CHECK_RUN = "check.run"


class CheckParams(BaseModel):
    recipe_type: str | None = None
    use_assets: bool = True  # False: item IDs are not checked
    skip_namespaces: list[str] = Field(default_factory=list)
    fix_preview: bool = False  # plan the fixes of unknown item IDs, write nothing
    unsafe_fixes: bool = False
    pack: str = "workbench"  # datapack that would override recipes of mods

    @model_validator(mode="after")
    def _fixes_need_assets(self) -> Self:
        if self.fix_preview and not self.use_assets:
            raise ValueError("fix_preview needs the item catalog, so use_assets must be true")
        if self.unsafe_fixes and not self.fix_preview:
            raise ValueError("unsafe_fixes only makes sense together with fix_preview")
        return self


class ProblemExample(BaseModel):
    recipe_id: str
    detail: str


class ProblemData(BaseModel):
    kind: str
    path: str
    message: str
    count: int
    examples: list[ProblemExample]


class CheckedType(BaseModel):
    recipe_type: str
    total: int
    clean: int
    problems: list[ProblemData]  # most frequent first


class UnknownItem(BaseModel):
    item_id: str
    recipes: list[str]
    hints: list[str]


class UnusableTag(BaseModel):
    kind: str  # "items" or "fluids"
    tag_id: str
    reason: str
    recipes: list[str]
    hints: list[str]


class RecipeRef(BaseModel):
    recipe_id: str
    source: str


class MissingMod(BaseModel):
    namespace: str
    recipes: list[RecipeRef]


class ItemFixData(BaseModel):
    item_id: str
    replacement: str
    reason: str
    safe: bool


class NotFixed(BaseModel):
    item_id: str
    reason: str


class FieldChange(BaseModel):
    path: str
    old: str
    new: str


class FixedRecipeData(BaseModel):
    recipe_id: str
    source: str
    target: str  # the datapack that would get the file
    changes: list[FieldChange]
    diff: list[str]


class SkippedFix(BaseModel):
    recipe_id: str
    reason: str


class FixPreview(BaseModel):
    fixes: list[ItemFixData]
    not_fixed: list[NotFixed]
    recipes: list[FixedRecipeData]
    skipped: list[SkippedFix]


class CheckData(BaseModel):
    warnings: list[str]
    namespaces: int | None  # None: item IDs were not checked
    known_items: int | None
    types: list[CheckedType]
    undescribed: dict[str, int]  # recipe type -> number of recipes
    unknown_items: list[UnknownItem]
    unusable_tags: list[UnusableTag]
    missing_mods: list[MissingMod]
    guarded: int  # recipes with load conditions whose tag problems are not reported
    disabled: int
    unreadable: int
    fix_preview: FixPreview | None
