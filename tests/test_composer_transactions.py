"""Input failures and failed jobs must not mutate canonical project state."""

import copy
import io
import json
import threading
import zipfile

import pytest
from fastapi.testclient import TestClient

from figureclean.web import composer_server as server


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "root", tmp_path)
    monkeypatch.setattr(server, "projects", {})
    with TestClient(server.app, raise_server_exceptions=False) as client:
        yield client


def create(client):
    pid = client.post("/api/projects").json()["id"]
    return pid, copy.deepcopy(server.get_project(pid).project)


def test_invalid_pdf_and_missing_project_fields(client):
    pid, project = create(client)
    response = client.post(f"/api/projects/{pid}/assets", files={"file": ("bad.pdf", b"not pdf")})
    assert response.status_code == 422
    del project["panels"]
    assert client.put(f"/api/projects/{pid}", json=project).status_code == 422
    assert client.post(f"/api/projects/{pid}/export", json=project).status_code == 422


@pytest.mark.parametrize("members", [None, {}, {"project.json": b"{}"}])
def test_invalid_project_archive(client, members):
    data = io.BytesIO()
    if members is None:
        data.write(b"not zip")
    else:
        with zipfile.ZipFile(data, "w") as archive:
            for name, payload in members.items():
                archive.writestr(name, payload)
    assert client.post("/api/open", files={"file": ("bad.figureclean", data.getvalue())}).status_code == 422


def test_unknown_panel(client):
    pid, project = create(client)
    response = client.post(
        f"/api/projects/{pid}/preview", json=dict(project=project, panel_id="missing", revision=1)
    )
    assert response.status_code == 422


@pytest.mark.parametrize("outcome", ["failure", "cancel", "success", "stale"])
def test_export_commits_only_successful_current_snapshot(client, monkeypatch, outcome):
    pid, initial = create(client)
    server.save(server.get_project(pid))
    submitted = copy.deepcopy(initial)
    submitted["artboard"]["width_pt"] += 10
    entered, release = threading.Event(), threading.Event()

    def operation(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        if outcome == "failure":
            raise ValueError("test export failure")
        return {"quality_status": "PASS"}

    monkeypatch.setattr(server, "run_operation", operation)
    monkeypatch.setattr(server, "register_export", lambda *args: None)
    jid = client.post(f"/api/projects/{pid}/export", json=submitted).json()["job_id"]
    assert entered.wait(5)
    assert server.get_project(pid).project == initial
    if outcome == "cancel":
        client.post(f"/api/jobs/{jid}/cancel")
    if outcome == "stale":
        client.put(f"/api/projects/{pid}", json=initial | {"guides": [{"axis": "x", "pt": 12}]})
    release.set()
    server.futures[jid].result(timeout=5)
    assert (
        server.jobs[jid]["status"]
        == {"failure": "failed", "cancel": "cancelled", "success": "done", "stale": "failed"}[outcome]
    )
    saved = json.loads((server.get_project(pid).workspace / "autosave.json").read_text())
    expected = submitted if outcome == "success" else initial
    if outcome == "stale":
        expected = initial | {"guides": [{"axis": "x", "pt": 12}]}
    assert saved == server.get_project(pid).project == expected
