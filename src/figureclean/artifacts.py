"""Bind downloadable exports to immutable project and artifact digests."""

import hashlib
import json
from pathlib import Path

from .compose import atomic_bytes


def project_digest(project):
    return hashlib.sha256(
        json.dumps(project, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def register_export(workspace, stem, project):
    """Publish a manifest only after the writer's required checks pass."""
    workspace = Path(workspace)
    files = [workspace / (stem + suffix) for suffix in (".ai", ".png", ".report.json")]
    report = json.loads(files[-1].read_text())
    if not report.get("glyph_validation", {}).get("passed"):
        raise ValueError("Export has no passing glyph validation")
    records = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    manifest = dict(schema_version=1, project_sha256=project_digest(project), files=records)
    atomic_bytes(workspace / (stem + ".manifest.json"), json.dumps(manifest).encode())


def validate_download(workspace, name, project):
    """Reject stale, incomplete or modified AI exports, including direct URLs."""
    workspace = Path(workspace)
    stem = name.split(".", 1)[0]
    manifest_path = workspace / (stem + ".manifest.json")
    if not manifest_path.is_file():
        if name.endswith((".ai", ".report.json")):
            raise ValueError("No verified export manifest")
        return
    manifest = json.loads(manifest_path.read_text())
    if manifest["project_sha256"] != project_digest(project):
        raise ValueError("Project changed; export the current revision before downloading")
    expected = manifest["files"].get(name)
    if expected is None or hashlib.sha256((workspace / name).read_bytes()).hexdigest() != expected:
        raise ValueError("Export artifact integrity check failed")
