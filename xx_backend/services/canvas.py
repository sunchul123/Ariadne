"""Typed notebook pages. A Markdown document never shares a page with drawing blocks."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Mark(StrictModel):
    type: Literal["bold", "italic", "strike", "underline", "code"]


class TextRun(StrictModel):
    type: Literal["text"]
    text: str = Field(min_length=1, max_length=50000)
    marks: list[Mark] = Field(default_factory=list, max_length=5)


class HardBreak(StrictModel):
    type: Literal["hardBreak"]


class Paragraph(StrictModel):
    type: Literal["paragraph"]
    content: list[TextRun | HardBreak] = Field(default_factory=list, max_length=5000)


class Document(StrictModel):
    type: Literal["doc"]
    content: list[Paragraph] = Field(min_length=1, max_length=2000)


Coord = Annotated[float, Field(ge=0, le=10000, allow_inf_nan=False)]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$|^auto$")]


class TextBlock(StrictModel):
    type: Literal["text"]
    x: Coord
    y: Coord
    width: int = Field(ge=120, le=1600)
    size: int = Field(ge=12, le=42)
    color: Color
    doc: Document


class Stroke(StrictModel):
    type: Literal["pen", "marker"]
    color: Color
    width: int | None = Field(default=None, ge=1, le=42)
    points: list[list[Coord]] = Field(min_length=2, max_length=8192)

    @model_validator(mode="after")
    def check_points(self):
        if any(len(p) != 2 for p in self.points):
            raise ValueError("笔迹坐标无效")
        return self


class Markdown(StrictModel):
    type: Literal["markdown"]
    source: str = Field(max_length=300000)


class PageContent(StrictModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    blocks: list[Annotated[TextBlock | Stroke | Markdown, Field(discriminator="type")]] = Field(max_length=800)

    @model_validator(mode="after")
    def validate_size(self):
        if len(self.blocks) > 1 and any(isinstance(b, Markdown) for b in self.blocks):
            raise ValueError("Markdown 文档必须单独成页")
        if len(self.model_dump_json(exclude_unset=True).encode()) > 900000:
            raise ValueError("笔记已满，请新建一页")
        return self


class PageChange(PageContent):
    version: int = Field(ge=1)
