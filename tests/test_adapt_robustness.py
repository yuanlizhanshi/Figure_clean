from pathlib import Path

import pytest

from figureclean.backends.proof_geometry import FontCatalog, inferred_style, text_rgb
from figureclean.text.glyph_parser import Glyph


def arial():
    path = Path("/mnt/c/Windows/Fonts/arial.ttf")
    if not path.is_file():
        pytest.skip("Licensed Arial test fixture not installed")
    return FontCatalog([path])


def glyph(text, size=10, font="ArialMT"):
    return Glyph(0, 0, text, 1, font, size, (0, 0), (0, 0, 1, 1), (1, 0), (0, 0, 0), 1, 0)


def test_multi_character_glyph_advance_is_summed():
    catalog = arial()
    face = catalog.fonts["ArialMT"]
    cmap = face.getBestCmap()
    expected = sum(face["hmtx"][cmap[ord(char)]][0] for char in "ff") / face["head"].unitsPerEm * 10
    assert catalog.character(glyph("ff"))["advance"] == pytest.approx(expected)


def test_style_inference_uses_font_name():
    assert inferred_style("Arial-BoldItalicMT") == 3
    assert inferred_style("NimbusSans-Italic") == 2
    assert inferred_style("DejaVuSans") == 0


def test_gray_and_cmyk_text_colors_convert_to_rgb():
    assert text_rgb((0.5,)) == (0.5, 0.5, 0.5)
    assert text_rgb((0.0, 0.0, 1.0)) == (0.0, 0.0, 1.0)
    assert text_rgb((0.0, 1.0, 1.0, 0.0)) == (1.0, 0.0, 0.0)
    with pytest.raises(ValueError):
        text_rgb((0.1, 0.2))
