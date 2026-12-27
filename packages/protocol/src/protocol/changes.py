from typing import Any

from pydantic import BaseModel, Field

from protocol.check import FixPreview

RECIPES_DISABLE = "recipes.disable"
RECIPES_RESTORE = "recipes.restore"
RECIPES_EDIT = "recipes.edit"
TAGS_ADD = "tags.add"
TAGS_REMOVE = "tags.remove"
CHECK_FIX = "check.fix"
SERVER_RELOAD = "server.reload"


class WriteParams(BaseModel):
    pack: str = "workbench"
    dry_run: bool = False
    reload: bool = False  # send /reload over RCON after writing


class DisableParams(WriteParams):
    recipe_ids: list[str] = Field(min_length=1)
    force: bool = False  # replace a custom recipe
    loader: str | None = None


class RestoreParams(WriteParams):
    recipe_ids: list[str] = Field(min_length=1)


class FieldEdit(BaseModel):
    path: str  # e.g. "results.0.count"
    value: Any  # text is read as JSON when it can be, as "--set" does


class EditParams(WriteParams):
    recipe_id: str
    edits: list[FieldEdit] = Field(min_length=1)
    add: bool = False  # allow fields the integration does not describe
    check: bool = True
    loader: str | None = None


class TagEditParams(WriteParams):
    tag_id: str
    members: list[str] = Field(min_length=1)  # "mod:item" or "#mod:tag"
    kind: str = "items"


class FixParams(WriteParams):
    recipe_type: str | None = None
    skip_namespaces: list[str] = Field(default_factory=list)
    unsafe_fixes: bool = False


class ReloadParams(BaseModel):
    pass


class ReloadData(BaseModel):
    sent: bool
    reply: str  # what the game server answered
    error: str | None


class ChangeData(BaseModel):
    dry_run: bool
    written: list[str]
    deleted: list[str]
    warnings: list[str]
    reload: ReloadData | None  # None: not asked for, or nothing was written


class DisableData(ChangeData):
    changed: list[str]
    already_disabled: list[str]
    kept_custom: list[str]
    not_found: list[str]


class RestoreData(ChangeData):
    changed: list[str]
    not_in_pack: list[str]


class EditData(ChangeData):
    source: str
    unchanged: bool
    diff: list[str]
    patched: dict[str, Any]
    notes: list[str]
    item_warnings: list[str]
    other_packs: list[str]


class TagEditData(ChangeData):
    tag_id: str
    kind: str
    unchanged: bool
    diff: list[str]
    added: list[str]
    removed: list[str]
    already_present: list[str]
    not_found: list[str]
    flattened: list[str]
    snapshot: bool  # the whole tag is written with "replace": true
    not_effective: dict[str, list[str]]


class FixData(ChangeData):
    fixes: FixPreview
