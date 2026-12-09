"""Caller font policies must survive runtime preparation unchanged."""

from types import SimpleNamespace

import pymupdf
import pytest

from figureclean.backends import proof_runtime


@pytest.mark.parametrize(
    "requested",
    [None, {"strategy": "strict_original"}, {"strategy": "character_level_fallback", "family": "Arial"}],
)
def test_explicit_policy_is_not_overwritten(tmp_path, monkeypatch, requested):
    runtime = proof_runtime.NativeRuntime.__new__(proof_runtime.NativeRuntime)
    runtime.fonts = []
    runtime.fallback_font = "Arial"
    runtime.font_discovery = True
    runtime.index = SimpleNamespace(paths_for=lambda names: [])
    runtime.repair_resources = "off"
    runtime.inkscape = "unused"
    runtime.si = tmp_path
    runtime.env = {}
    monkeypatch.setattr("figureclean.backends.proof_export.run", lambda *a, **kw: None)

    class Captured(Exception):
        pass

    captured = {}

    def adapter(*args, **kwargs):
        captured.update(kwargs)
        raise Captured()

    monkeypatch.setattr(proof_runtime, "adapt", adapter)
    with pymupdf.open() as doc:
        doc.new_page()
        data = doc.tobytes()
    options = {"font_resolution": requested} if requested is not None else {}
    with pytest.raises(Captured):
        runtime.prepare(data, tmp_path, options)
    assert captured["font_resolution"] == (
        requested or {"strategy": "character_level_fallback", "family": "Arial"}
    )
