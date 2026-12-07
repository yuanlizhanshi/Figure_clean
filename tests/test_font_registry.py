"""Fontconfig aliases never masquerade as exact original PostScript faces."""

from types import SimpleNamespace
from figureclean import fonts


def test_index_opens_only_exact_candidates(monkeypatch):
    rows = "Unrelated\t/unrelated.ttf\nWanted\t/wanted.ttf\nOther\t/other.otf\n"
    monkeypatch.setattr(fonts.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=rows))
    opened = []

    class Font:
        def __init__(self, filename, **kwargs):
            opened.append(filename)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def __getitem__(self, key):
            return SimpleNamespace(getDebugName=lambda index: "Wanted")

    monkeypatch.setattr(fonts, "TTFont", Font)
    assert fonts.installed_faces({"Wanted", "Missing"}) == ["/wanted.ttf"]
    assert opened == ["/wanted.ttf"]


def test_stale_fontconfig_postscript_name_is_rejected(monkeypatch):
    monkeypatch.setattr(
        fonts.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="Wanted\t/alias.ttf\n")
    )

    class Font:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def __getitem__(self, key):
            return SimpleNamespace(getDebugName=lambda index: "Substitute")

    monkeypatch.setattr(fonts, "TTFont", Font)
    assert fonts.installed_faces({"Wanted"}) == []


def test_font_audit_cache_preserves_coverage_and_repairs_corruption(tmp_path, monkeypatch):
    from pathlib import Path
    from figureclean.backends.proof_geometry import FontCatalog
    from fontTools.ttLib import TTFont

    path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if not path.exists():
        import pytest

        pytest.skip("DejaVu Sans fixture unavailable")
    original = FontCatalog([path]).audit
    first = FontCatalog([path], audit_cache=tmp_path)
    assert first.audit == original
    real = TTFont.getBestCmap
    calls = []

    def cmap(font, *args, **kwargs):
        calls.append(True)
        return real(font, *args, **kwargs)

    monkeypatch.setattr(TTFont, "getBestCmap", cmap)
    assert FontCatalog([path], audit_cache=tmp_path).audit == original
    assert calls == []
    next(tmp_path.glob("*/font-audit.json")).write_text("{}")
    assert FontCatalog([path], audit_cache=tmp_path).audit == original
    assert len(calls) == 1
