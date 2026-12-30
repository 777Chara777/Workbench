"""Machine templates: where the slots of a recipe go on the machine's own screen.

A template says nothing about the recipe format; integrations do that.
Coordinates are pixels of the texture, as the game draws them.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TEMPLATES_GET = "templates.get"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Region(_Strict):
    u: int = Field(ge=0)  # where the piece is in the texture
    v: int = Field(ge=0)
    width: int = Field(gt=0, le=256)
    height: int = Field(gt=0, le=256)


class Background(Region):
    texture: str  # "mod:gui/container/name", without "textures/" and ".png"


class Progress(Region):
    x: int = Field(ge=0)  # where the bar is drawn on the background
    y: int = Field(ge=0)


class Point(_Strict):
    x: int = Field(ge=0)
    y: int = Field(ge=0)


class Grid(Point):
    columns: int = Field(gt=0, le=9)
    rows: int = Field(gt=0, le=9)
    step: int = Field(default=18, gt=0)


class MachineTemplate(_Strict):
    format: Literal[1]
    name: str
    recipe_types: list[str] = Field(min_length=1)
    background: Background
    # A grid for crafting, or one point per ingredient in the order of the recipe.
    inputs: Grid | list[Point]
    outputs: list[Point] = Field(min_length=1)
    fields: dict[str, Point] = Field(default_factory=dict)
    progress: Progress | None = None


class TemplateParams(BaseModel):
    recipe_type: str


class TemplateData(BaseModel):
    template: MachineTemplate | None  # None: there is no template for the type
    texture: str | None  # PNG file, base64; None: the texture was not found
    problems: list[str]  # template files that could not be used
