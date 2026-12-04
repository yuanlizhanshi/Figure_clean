from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class GraphicsState:
    transform: tuple = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    fill: Any = (0.0,)
    stroke: Any = (0.0,)
    stroke_width: float = 1.0
    fill_opacity: float = 1.0
    stroke_opacity: float = 1.0
    clip_ids: tuple = ()
    line_cap: int = 0
    line_join: int = 0
    miter_limit: float = 10.0
    dash_pattern: tuple = ()
    fill_colorspace: str = "/DeviceGray"
    stroke_colorspace: str = "/DeviceGray"
    complex: bool = False


@dataclass
class GraphicObject:
    id: str
    object_type: str
    page_index: int
    parent_id: str | None = None
    children: list = field(default_factory=list)
    bbox: tuple | None = None
    transform: tuple = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    z_order: int = 0
    fill: Any = None
    stroke: Any = None
    stroke_width: float = 0.0
    fill_opacity: float = 1.0
    stroke_opacity: float = 1.0
    clip_ids: tuple = ()
    source_reference: dict = field(default_factory=dict)
    status: str = "preserved"
    confidence: float = 0.0

    def to_dict(self):
        return asdict(self)


@dataclass
class PathObject(GraphicObject):
    path_commands: list = field(default_factory=list)
    fill_rule: str = "nonzero"
    line_cap: int = 0
    line_join: int = 0
    miter_limit: float = 10.0
    dash_pattern: tuple = ()


@dataclass
class GlyphObject(GraphicObject):
    text: str = ""
    glyph_id: int = -1
    origin: tuple = ()


@dataclass
class TextObject(GraphicObject):
    text: str = ""
    font_family: str = ""
    font_size: float = 0.0
    font_weight: str = "normal"
    font_style: str = "normal"
    rotation: float = 0.0
    baseline: tuple = ()
    glyphs: list = field(default_factory=list)
    character_positions: list = field(default_factory=list)


@dataclass
class ImageObject(GraphicObject):
    xref: int = 0


@dataclass
class GroupObject(GraphicObject):
    opacity: float = 1.0
    blend_mode: str = "Normal"


@dataclass
class ClipObject(GraphicObject):
    path_commands: list = field(default_factory=list)
    fill_rule: str = "nonzero"


@dataclass
class Page:
    index: int
    width: float
    height: float
    objects: list[GraphicObject] = field(default_factory=list)
    rotation: int = 0
    mediabox: tuple = ()
    cropbox: tuple = ()


@dataclass
class Document:
    pages: list[Page]
    warnings: list[str] = field(default_factory=list)
    fonts: list[dict] = field(default_factory=list)
    operator_count: int = 0

    def objects(self):
        return [obj for page in self.pages for obj in page.objects]

    def stats(self):
        objects = self.objects()
        counts = {
            kind: sum(o.object_type == kind for o in objects)
            for kind in ("path", "text", "image", "clip", "group")
        }
        by_id = {obj.id: obj for obj in objects}
        maximum_depth = 0
        for obj in objects:
            if obj.object_type != "group":
                continue
            depth, parent, seen = 1, obj.parent_id, {obj.id}
            while parent in by_id and parent not in seen:
                seen.add(parent)
                depth += 1
                parent = by_id[parent].parent_id
            maximum_depth = max(maximum_depth, depth)
        return dict(
            total_graphic_objects=len(objects),
            path_objects=counts["path"],
            text_objects=counts["text"],
            text_runs=counts["text"],
            glyph_count=sum(len(o.glyphs) for o in objects if isinstance(o, TextObject)),
            image_objects=counts["image"],
            clipping_paths=counts["clip"],
            groups=counts["group"],
            maximum_group_depth=maximum_depth,
            pdf_operator_count=self.operator_count,
            pages=len(self.pages),
        )
