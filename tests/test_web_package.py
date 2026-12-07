"""The default website is the packaged interactive Composer."""

import sys

import pytest

from figureclean import cli
from figureclean.web import launcher


def test_launcher_uses_composer(monkeypatch, tmp_path):
    import uvicorn
    from figureclean.web.composer_server import app

    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(uvicorn, "run", lambda application, **kw: calls.append((application, kw)))
    assert launcher.launch() == 0
    assert calls == [(app, {"host": "127.0.0.1", "port": 8765})]


@pytest.mark.parametrize("arguments", [[], ["web"], ["composer"]])
def test_default_entry_points(monkeypatch, arguments):
    calls = []
    monkeypatch.setattr(sys, "argv", ["figureclean", *arguments])
    monkeypatch.setattr(launcher, "launch", lambda *args: calls.append(args))
    cli.main()
    assert calls == [("127.0.0.1", 8765)]


def test_web_custom_port(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "argv", ["figureclean", "web", "--port", "8766"])
    monkeypatch.setattr(launcher, "launch", lambda *args: calls.append(args))
    cli.main()
    assert calls == [("127.0.0.1", 8766)]


def test_launcher_rejects_public_binding():
    with pytest.raises(ValueError, match="loopback"):
        launcher.launch("0.0.0.0")


def test_composer_homepage():
    from fastapi.testclient import TestClient
    from figureclean.web.composer_server import app

    with TestClient(app) as client:
        response = client.get("/")
    assert response.status_code == 200
    assert "canvas" in response.text.lower()
