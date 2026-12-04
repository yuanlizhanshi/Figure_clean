from dataclasses import dataclass, field


@dataclass
class CleanConfig:
    backend: str = "native"
    remove_backgrounds: bool = True
    simplify_clipping: bool = True
    release_text_clipping: bool = True
    remove_invisible_strokes: bool = True
    remove_redundant_strokes: bool = True
    optimize_text_encoding: bool = False
    text_strategy: str = "illustrator"
    max_glyph_displacement_pt: float = 0.05
    preserve_rich_text: bool = True
    merge_text: bool = True
    remove_duplicates: bool = True
    remove_invisible_objects: bool = True
    simplify_groups: bool = True
    semantic_grouping: bool = False
    validation: bool = True
    mode: str = "safe"
    clipping_mode: str = "safe"
    pages: list[int] | None = None
    validation_dpis: tuple[int, ...] = (150, 300)
    min_ssim: float = 0.999
    max_changed_fraction: float = 0.0001
    max_pixel_difference: int = 8
    global_font: str | None = None
    min_font_size: float | None = None
    max_font_size: float | None = None
    font_mapping: dict[str, str] = field(default_factory=dict)
    selected_object_ids: list[str] = field(default_factory=list)
    remove_selected_strokes: bool = False
    normalize_stroke_width: float | None = None
    fix_hairline_strokes: bool = False
    max_file_mb: int = 50
    max_pages: int = 100
    max_operators: int = 2_000_000
    max_render_pixels: int = 30_000_000

    def __post_init__(self):
        import math

        if self.backend not in {"native", "scientific_inkscape"}:
            raise ValueError("Unsupported backend")

        if self.text_strategy not in {"illustrator", "strict", "balanced", "maximum_editability"}:
            raise ValueError("Unsupported text strategy")
        if not math.isfinite(self.max_glyph_displacement_pt) or self.max_glyph_displacement_pt < 0:
            raise ValueError("Glyph displacement tolerance must be nonnegative and finite")
        for value in (self.min_font_size, self.max_font_size):
            if value is not None and (not math.isfinite(value) or value <= 0 or value > 1296):
                raise ValueError("Font size limits must be positive finite values up to 1296 pt")
        if (
            self.min_font_size is not None
            and self.max_font_size is not None
            and self.min_font_size > self.max_font_size
        ):
            raise ValueError("Minimum font size cannot exceed maximum font size")
        if self.global_font is not None:
            if not isinstance(self.global_font, str) or not self.global_font.strip():
                raise ValueError("Global font must be a nonempty installed font name")
            self.global_font = self.global_font.strip()
        if not isinstance(self.font_mapping, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) for k, v in self.font_mapping.items()
        ):
            raise ValueError("font_mapping must map font names to font names")
        if self.mode not in {"safe", "standard", "custom"}:
            raise ValueError("mode must be safe, standard or custom")
        if self.clipping_mode not in {"safe", "geometry", "off"}:
            raise ValueError("clipping_mode must be safe, geometry or off")
        if not self.validation_dpis or any(d < 72 or d > 600 for d in self.validation_dpis):
            raise ValueError("validation_dpis must contain values between 72 and 600")
        if self.normalize_stroke_width is not None and self.normalize_stroke_width <= 0:
            raise ValueError("normalize_stroke_width must be positive")
