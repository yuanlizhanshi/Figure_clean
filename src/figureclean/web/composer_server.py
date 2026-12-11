"""Local-only HTTP adapter for the shared FigureComposer model."""

import copy
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
from pathlib import Path
import threading
import time
import traceback
import uuid

from fastapi import FastAPI, UploadFile, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
import pymupdf

from figureclean.composer import FigureComposer
from figureclean.compose import atomic_bytes
from figureclean.worker import run_operation, WorkerCancelled
from figureclean.artifacts import register_export, validate_download, project_digest

app = FastAPI(title="FigureClean Composer")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
static = Path(__file__).with_name("composer_static")
app.mount("/static", StaticFiles(directory=static), name="static")
root = FigureComposer._work() / "composer-web"
root.mkdir(exist_ok=True)
projects = {}
jobs = {}
cancellations = {}
futures = {}
# Queue conversions by default: each worker also launches external backends.
executor = ThreadPoolExecutor(max_workers=int(os.environ.get("FIGURECLEAN_WORKERS", "1")))
lock = threading.Lock()
logger = logging.getLogger(__name__)


@app.middleware("http")
async def local_origin(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin and origin != f"{request.url.scheme}://{request.headers.get('host')}":
        return JSONResponse({"detail": "Cross-origin access is disabled"}, status_code=403)
    return await call_next(request)


@app.exception_handler(ValueError)
async def invalid(request, error):
    return JSONResponse(
        {
            "detail": str(error),
            "quality_status": getattr(error, "quality_status", "INVALID_INPUT"),
            "issues": getattr(error, "issues", []),
        },
        status_code=422,
    )


def get_project(pid):
    if len(pid) != 32 or any(c not in "0123456789abcdef" for c in pid):
        raise HTTPException(404)
    if pid not in projects:
        saved = root / pid / "autosave.json"
        if not saved.exists():
            raise HTTPException(404, "Project not found")
        obj = FigureComposer(workspace=root / pid)
        obj.project = json.loads(saved.read_text())
        projects[pid] = obj
    return projects[pid]


def save(obj):
    atomic_bytes(obj.workspace / "autosave.json", json.dumps(obj.project).encode())


def snapshot(obj, project):
    result = FigureComposer(workspace=obj.workspace)
    result.project = copy.deepcopy(project)
    result.validate()
    return result


def submit(fn):
    jid = uuid.uuid4().hex
    cancellation = threading.Event()
    with lock:
        now = time.time()
        for old, record in list(jobs.items()):
            if record["status"] not in ("queued", "running") and now - record.get("updated_at", now) > 3600:
                jobs.pop(old, None)
                cancellations.pop(old, None)
                futures.pop(old, None)
        maximum = int(os.environ.get("FIGURECLEAN_MAX_PENDING_JOBS", "32"))
        if sum(record["status"] in ("queued", "running") for record in jobs.values()) >= maximum:
            raise HTTPException(429, "Conversion queue is full; retry after a task completes")
        jobs[jid] = dict(status="queued", quality_status="UNVERIFIED", updated_at=now)
        cancellations[jid] = cancellation

    def work():
        jobs[jid] = dict(status="running", quality_status="UNVERIFIED", updated_at=time.time())
        try:
            if cancellation.is_set():
                raise WorkerCancelled("Conversion cancelled")
            result = fn(cancellation)
            with lock:
                if cancellation.is_set():
                    raise WorkerCancelled("Conversion cancelled")
                publication = result.pop("_publication", None)
                if publication:
                    pid, name, project, base_digest = publication
                    current = get_project(pid)
                    if project_digest(current.project) != base_digest:
                        raise ValueError("Project changed during export; export the current revision")
                    register_export(current.workspace, name, project)
                    atomic_bytes(current.workspace / "autosave.json", json.dumps(project).encode())
                    current.project = copy.deepcopy(project)
                jobs[jid] = dict(
                    status="done",
                    quality_status=result.get("quality_status", "UNVERIFIED"),
                    result=result,
                    updated_at=time.time(),
                )
        except WorkerCancelled as exc:
            jobs[jid] = dict(
                status="cancelled", quality_status="UNVERIFIED", error=str(exc), updated_at=time.time()
            )
        except Exception as exc:
            logger.exception("Composer job %s failed", jid)
            jobs[jid] = dict(
                status="failed",
                quality_status=getattr(exc, "quality_status", "FAILED"),
                issues=getattr(exc, "issues", []),
                error=str(exc),
                log=traceback.format_exc(),
                updated_at=time.time(),
            )

    futures[jid] = executor.submit(work)
    return dict(job_id=jid)


@app.get("/")
def index():
    return FileResponse(static / "index.html")


@app.post("/api/projects")
def create():
    pid = uuid.uuid4().hex
    obj = FigureComposer(workspace=root / pid)
    projects[pid] = obj
    save(obj)
    return dict(id=pid, project=obj.project)


@app.get("/api/projects/{pid}")
def read(pid: str):
    return dict(id=pid, project=get_project(pid).project)


@app.put("/api/projects/{pid}")
def update(pid: str, project: dict):
    obj = get_project(pid)
    candidate = snapshot(obj, project)
    with lock:
        obj.project = candidate.project
        save(obj)
    return dict(ok=True)


@app.post("/api/projects/{pid}/assets")
async def upload(pid: str, file: UploadFile):
    obj = get_project(pid)
    data = await file.read(100 * 1024 * 1024 + 1)
    if len(data) > 100 * 1024 * 1024:
        raise ValueError("PDF exceeds 100 MB")
    path = obj.workspace / (uuid.uuid4().hex + ".pdf")
    path.write_bytes(data)
    try:
        sources = obj.import_pdf(path)
        for source in sources:
            source["name"] = Path(file.filename or "document.pdf").name
        save(obj)
        return sources
    finally:
        path.unlink(missing_ok=True)


@app.get("/api/projects/{pid}/sources/{sid}/preview")
def source_preview(pid: str, sid: str):
    obj = get_project(pid)
    source = obj.project["sources"].get(sid)
    if not source:
        raise HTTPException(404)
    png = obj.workspace / (sid + ".png")
    if not png.exists():
        with pymupdf.open(obj.workspace / source["file"]) as doc:
            page = doc[source["page"] - 1]
            scale = min(2, 1400 / max(page.rect.width, page.rect.height))
            page.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).save(str(png))
    return FileResponse(png)


@app.post("/api/projects/{pid}/preview")
def panel_preview(pid: str, payload: dict):
    if not isinstance(payload.get("project"), dict):
        raise ValueError("Missing or malformed preview project")
    obj = snapshot(get_project(pid), payload["project"])
    panel = next((p for p in obj.project["panels"] if p["id"] == payload.get("panel_id")), None)
    if panel is None:
        raise ValueError("Unknown panel_id")

    def work(cancellation):
        token = uuid.uuid4().hex
        result = run_operation(
            obj.workspace,
            obj.project,
            "preview",
            panel_id=panel["id"],
            name=token,
            cancel=cancellation,
        )
        return dict(
            **result,
            revision=payload["revision"],
            preview=f"/api/projects/{pid}/files/{token}.png",
        )

    return submit(work)


@app.post("/api/projects/{pid}/export")
def export(pid: str, payload: dict):
    current = get_project(pid)
    obj = snapshot(current, payload)
    with lock:
        base_digest = project_digest(current.project)

    def work(cancellation):
        name = uuid.uuid4().hex
        outcome = run_operation(obj.workspace, obj.project, "export", name=name, cancel=cancellation)
        return dict(
            **outcome,
            _publication=(pid, name, obj.project, base_digest),
            download=f"/api/projects/{pid}/files/{name}.ai",
            preview=f"/api/projects/{pid}/files/{name}.png",
            report=f"/api/projects/{pid}/files/{name}.report.json",
        )

    return submit(work)


@app.post("/api/jobs/{jid}/cancel")
def cancel_job(jid: str):
    if jid not in cancellations:
        raise HTTPException(404)
    with lock:
        if jobs[jid]["status"] in ("queued", "running"):
            cancellations[jid].set()
            future = futures.get(jid)
            if future is not None and future.cancel():
                jobs[jid] = dict(
                    status="cancelled",
                    quality_status="UNVERIFIED",
                    error="Conversion cancelled",
                    updated_at=time.time(),
                )
    return dict(status=jobs[jid]["status"])


@app.get("/api/jobs/{jid}")
def job(jid: str):
    if jid not in jobs:
        raise HTTPException(404)
    return jobs[jid]


@app.get("/api/projects/{pid}/files/{name}")
def download(pid: str, name: str):
    obj = get_project(pid)
    if Path(name).name != name or not (obj.workspace / name).is_file():
        raise HTTPException(404)
    validate_download(obj.workspace, name, obj.project)
    filename = "figureclean-project.figureclean" if name.endswith(".figureclean") else name
    return FileResponse(obj.workspace / name, filename=filename if not name.endswith(".png") else None)


@app.post("/api/projects/{pid}/save")
def project_save(pid: str, project: dict):
    obj = snapshot(get_project(pid), project)
    name = uuid.uuid4().hex + ".figureclean"
    obj.save_project(obj.workspace / name)
    return dict(download=f"/api/projects/{pid}/files/{name}")


@app.post("/api/open")
async def project_open(file: UploadFile):
    pid = uuid.uuid4().hex
    path = root / (pid + ".figureclean")
    data = await file.read(500 * 1024 * 1024 + 1)
    if len(data) > 500 * 1024 * 1024:
        raise ValueError("Project exceeds 500 MB")
    path.write_bytes(data)
    try:
        obj = FigureComposer.open_project(path, workspace=root / pid)
    finally:
        path.unlink(missing_ok=True)
    projects[pid] = obj
    save(obj)
    return dict(id=pid, project=obj.project)


def main():
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser(description="Local FigureClean Composer")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
