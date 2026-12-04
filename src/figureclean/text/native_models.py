"""Native text export models. Original PDF glyphs are the geometry authority."""

from dataclasses import dataclass, field


@dataclass
class RichTextRun:
    text: str
    font_name: str
    font_size: float
    baseline_shift: float
    fill_color: tuple
    tracking: float = 0.0
    kerning: list[float] = field(default_factory=list)


@dataclass
class RichTextObject:
    id: str
    text: str
    runs: list[RichTextRun]
    anchor: tuple[float, float]
    rotation: float
    glyph_positions: list
    source_glyph_ids: list[int]
    source_frame_ids: list[int]
    clip_context: tuple
    z_order: int
    confidence: float
    glyphs: list = field(default_factory=list)
