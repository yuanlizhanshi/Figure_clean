"""Scientific spacing normalization must preserve semantic boundaries."""

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "spacing_diagnostic", Path(__file__).parents[1] / "scripts/diagnostics/normalize_ai_spacing.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def char(text, **kwargs):
    return dict(
        text=text,
        font="ArialMT",
        size=5,
        baseline=0,
        horizontalScale=100,
        tracking=44,
        autoKern="AutoKernType.NOAUTOKERN",
        **kwargs,
    )


def test_normalize_words_but_keep_operators_and_script_transitions():
    characters = [char(c) for c in "RNA h−1=x"]
    characters[5]["baseline"] = characters[6]["baseline"] = 3
    characters[5]["size"] = characters[6]["size"] = 3.5
    assert module.spacing_indices(characters) == [0, 1, 2, 3]


def test_keep_mixed_font_and_existing_optical_settings():
    characters = [char(c) for c in "ABCD"]
    characters[1]["font"] = "Arial-ItalicMT"
    characters[2]["autoKern"] = "AutoKernType.OPTICAL"
    characters[2]["tracking"] = 0
    assert module.spacing_indices(characters) == []
