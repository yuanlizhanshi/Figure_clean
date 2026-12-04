"""Resolve a local Chromium executable without downloading anything at runtime."""

import os
from pathlib import Path


def launch_chromium(playwright):
    configured = os.environ.get("FIGURECLEAN_CHROMIUM")
    default = Path(playwright.chromium.executable_path)
    if configured:
        executable = Path(configured)
        if not executable.is_file():
            raise ValueError("FIGURECLEAN_CHROMIUM does not point to an executable")
    elif default.is_file():
        executable = default
    else:
        cached = sorted((Path.home() / ".cache/ms-playwright").glob("chromium-*/chrome-linux*/chrome"))
        if not cached:
            raise RuntimeError("Install Chromium with: python -m playwright install chromium")
        executable = cached[-1]
    return playwright.chromium.launch(executable_path=str(executable), headless=True, args=["--no-sandbox"])
