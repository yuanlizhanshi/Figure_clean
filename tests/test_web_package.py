"""The website must launch from the installed package, not a checkout's app/ folder."""

from pathlib import Path
import subprocess
import sys
from figureclean.web import launcher


def test_launcher_uses_packaged_app(monkeypatch, tmp_path):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(launcher.subprocess, "call", lambda cmd: calls.append(cmd) or 0)
    assert launcher.launch(port=8765) == 0
    command = calls[0]
    assert Path(command[4]).is_file()
    assert command[4].endswith("figureclean/web/app.py")
    assert command[-1] == "false"
    assert command[command.index("--server.port") + 1] == "8765"


def test_web_cli_help():
    result = subprocess.run(
        [sys.executable, "-m", "figureclean.cli", "web", "--help"], capture_output=True, text=True
    )
    assert result.returncode == 0 and "--port" in result.stdout
