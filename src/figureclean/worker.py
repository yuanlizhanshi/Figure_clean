"""Isolated Composer operations with bounded process lifetime and resources."""

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import signal
import shutil
import subprocess
import sys
import tempfile
import time
import uuid


@dataclass(frozen=True)
class WorkerLimits:
    timeout_seconds: float = 600
    cpu_seconds: int = 600
    cpu_cores: int = 2
    memory_mb: int = 8192
    output_mb: int = 1024
    isolate_network: bool = True

    def __post_init__(self):
        for value in (self.timeout_seconds, self.cpu_seconds, self.cpu_cores, self.memory_mb, self.output_mb):
            if isinstance(value, bool) or not math.isfinite(value) or value <= 0:
                raise ValueError("Worker limits must be finite and positive")
        for value in (self.cpu_seconds, self.cpu_cores, self.memory_mb, self.output_mb):
            if not isinstance(value, int):
                raise ValueError("CPU, memory and output limits must be positive integers")
        if not isinstance(self.isolate_network, bool):
            raise ValueError("Network isolation must be a Boolean")

    @classmethod
    def from_environment(cls):
        """Read explicitly configured limits without accepting arbitrary commands."""
        try:
            return cls(**json.loads(os.environ.get("FIGURECLEAN_WORKER_LIMITS", "{}")))
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError(f"Invalid FIGURECLEAN_WORKER_LIMITS configuration: {exc}") from exc


class WorkerFailure(RuntimeError):
    """An isolated operation failed without invalidating the server process."""

    def __init__(self, message, *, quality_status="FAILED", issues=None):
        super().__init__(message)
        self.quality_status = quality_status
        self.issues = issues or []


class WorkerCancelled(WorkerFailure):
    """The caller cancelled an isolated operation."""


def _command(arguments, isolate_network):
    if not isolate_network:
        return arguments
    executable = shutil.which("unshare")
    if os.name != "posix" or executable is None:
        raise WorkerFailure("Network-isolated workers require Linux unshare support")
    return [executable, "--user", "--map-root-user", "--net", *arguments]


def _stop(process):
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    elif process.poll() is None:
        process.kill()
    process.wait()


def _stop_container(name):
    """Terminate the remote backend as well as the local Docker client."""
    if shutil.which("docker"):
        subprocess.run(
            ["docker", "rm", "--force", name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )


def run_operation(workspace, project, operation, *, panel_id=None, name=None, limits=None, cancel=None):
    """Run one immutable project snapshot; never execute user-supplied commands."""
    limits = limits or WorkerLimits.from_environment()
    if operation not in ("preview", "export"):
        raise ValueError("Unknown worker operation")
    workspace = Path(workspace).resolve()
    with tempfile.TemporaryDirectory(prefix="worker-", dir=workspace) as temporary:
        folder = Path(temporary)
        request = folder / "request.json"
        response = folder / "response.json"
        request.write_text(
            json.dumps(
                dict(
                    workspace=str(workspace),
                    project=project,
                    operation=operation,
                    panel_id=panel_id,
                    name=name,
                    limits=vars(limits),
                ),
                allow_nan=False,
            )
        )
        log_path = workspace / ("worker-" + folder.name + ".log")
        environment = dict(os.environ)
        environment.update(
            OMP_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
            MKL_NUM_THREADS="1",
            NUMEXPR_NUM_THREADS="1",
            VECLIB_MAXIMUM_THREADS="1",
        )
        container = "figureclean-worker-" + uuid.uuid4().hex
        environment.update(
            FIGURECLEAN_WORKER_CONTAINER=container,
            FIGURECLEAN_WORKER_WORKSPACE=str(workspace),
            FIGURECLEAN_WORKER_LIMITS=json.dumps(vars(limits)),
        )
        started = time.monotonic()
        peak_rss = 0
        last_sample = 0
        with log_path.open("wb") as log:
            process = subprocess.Popen(
                _command(
                    [sys.executable, "-m", "figureclean.worker", str(request), str(response)],
                    limits.isolate_network,
                ),
                stdout=log,
                stderr=subprocess.STDOUT,
                env=environment,
                start_new_session=os.name == "posix",
            )
            try:
                while process.poll() is None:
                    if cancel is not None and cancel.is_set():
                        raise WorkerCancelled("Conversion cancelled")
                    if time.monotonic() - last_sample >= 0.5:
                        last_sample = time.monotonic()
                        peak_rss = max(peak_rss, process_group_rss(process.pid))
                        if peak_rss > limits.memory_mb * 1024**2:
                            raise WorkerFailure("Worker process group exceeded the aggregate memory budget")
                    if time.monotonic() - started > limits.timeout_seconds:
                        raise WorkerFailure(f"Conversion exceeded {limits.timeout_seconds:g} seconds")
                    time.sleep(0.05)
                if cancel is not None and cancel.is_set():
                    raise WorkerCancelled("Conversion cancelled")
                if not response.is_file():
                    raise WorkerFailure(f"Worker exited with code {process.returncode}; log: {log_path.name}")
                result = json.loads(response.read_text())
                if process.returncode or "error" in result:
                    raise WorkerFailure(
                        result.get("error", f"Worker exited with code {process.returncode}"),
                        quality_status=result.get("quality_status", "FAILED"),
                        issues=result.get("issues", []),
                    )
                result["worker"] = dict(
                    seconds=time.monotonic() - started,
                    log=log_path.name,
                    sampled_peak_process_group_rss_bytes=peak_rss,
                )
                return result
            finally:
                # Kill remaining backend descendants even after the parent exits.
                _stop(process)
                if operation == "export" and not environment.get("FIGURECLEAN_PROOF"):
                    _stop_container(container)


def process_group_rss(group):
    """Conservatively sum resident pages in this worker's process group only."""
    if os.name != "posix" or not Path("/proc").exists():
        return 0
    total = 0
    page_size = os.sysconf("SC_PAGE_SIZE")
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
            if int(fields[2]) == group:
                total += int((entry / "statm").read_text().split()[1]) * page_size
        except (FileNotFoundError, ProcessLookupError, PermissionError, IndexError, ValueError):
            continue
    return total


def _limits(settings):
    if os.name != "posix":
        raise WorkerFailure("Resource-limited workers require Linux/WSL")
    import resource

    if hasattr(os, "sched_setaffinity"):
        allowed = sorted(os.sched_getaffinity(0))
        os.sched_setaffinity(0, allowed[: settings.get("cpu_cores", 2)])
    for kind, value in (
        (resource.RLIMIT_CPU, int(settings["cpu_seconds"])),
        (resource.RLIMIT_AS, int(settings["memory_mb"]) * 1024**2),
        (resource.RLIMIT_FSIZE, int(settings["output_mb"]) * 1024**2),
    ):
        resource.setrlimit(kind, (value, value))


def execute(request):
    """Execute only package operations after applying OS resource limits."""
    _limits(request["limits"])
    from .composer import FigureComposer
    from .compose import atomic_bytes

    workspace = Path(request["workspace"]).resolve()
    obj = FigureComposer(workspace=workspace)
    obj.project = request["project"]
    obj.validate()
    name = request.get("name")
    if not isinstance(name, str) or len(name) != 32 or any(c not in "0123456789abcdef" for c in name):
        raise ValueError("Invalid worker artifact identifier")
    if request["operation"] == "preview":
        panel = next(p for p in obj.project["panels"] if p["id"] == request["panel_id"])
        png, report = obj.preview_panel(panel)
        atomic_bytes(workspace / (name + ".png"), png.read_bytes())
        return dict(
            size=report["final_size_pt"],
            optimization=report.get("optimization"),
            layout_status=report.get("layout_status", "UNCHANGED"),
            layout_quality=report.get("layout_quality"),
            scaling_compliance=report.get("scaling_compliance"),
            typography_compliance=report.get("typography_compliance"),
            scientific_integrity=report.get("scientific_integrity"),
            tick_adjustment=report.get("tick_adjustment"),
            layout_v2=report.get("layout_v2"),
            annotation_layout=report.get("annotation_layout"),
            texts=report.get("texts", []),
            final_size_pt=report["final_size_pt"],
            layout=report.get("layout", {}),
            warnings=report.get("warnings", []),
            quality_status=report.get("quality_status", "UNVERIFIED"),
        )
    if request["operation"] == "export":
        report = obj.export_ai(workspace / (name + ".ai"))
        return dict(
            quality_status=report.get("quality_status", "UNVERIFIED"),
            layout_status=report.get("layout_status", "UNCHANGED"),
            layout_quality=report.get("layout_quality"),
            scaling_compliance=report.get("scaling_compliance"),
            typography_compliance=report.get("typography_compliance"),
            scientific_integrity=report.get("scientific_integrity"),
            warnings=report.get("warnings", []),
        )
    raise ValueError("Unknown worker operation")


def main():
    import traceback

    request, response = map(Path, sys.argv[1:])
    try:
        result = execute(json.loads(request.read_text()))
    except Exception as error:
        traceback.print_exc()
        response.write_text(
            json.dumps(
                dict(
                    error=str(error),
                    error_type=type(error).__name__,
                    quality_status=getattr(error, "quality_status", "FAILED"),
                    issues=getattr(error, "issues", []),
                )
            )
        )
        raise SystemExit(1)
    response.write_text(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
