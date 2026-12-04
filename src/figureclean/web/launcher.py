"""Launch the website from an installed wheel, without a source checkout."""

from pathlib import Path
import importlib.util
import subprocess
import sys


def launch(address="127.0.0.1", port=8501):
    if importlib.util.find_spec("streamlit") is None:
        raise RuntimeError('Install the website with: pip install "figureclean[web]"')
    return subprocess.call(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(Path(__file__).with_name("app.py")),
            "--server.address",
            address,
            "--server.port",
            str(port),
            "--browser.gatherUsageStats",
            "false",
        ]
    )
