"""Durable stage execution evidence, kept separate from fidelity verdicts."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
import time


QUALITY_STATUSES = frozenset(
    {
        "PASS",
        "PASS_WITH_WARNINGS",
        "INFEASIBLE_LAYOUT",
        "UNSUPPORTED_FEATURE",
        "INVALID_INPUT",
        "FAILED",
        "UNVERIFIED",
    }
)
STAGES = (
    "original_pdf",
    "scientific_inkscape_import",
    "geometry_adapter",
    "typography",
    "layout_optimizer",
    "proof_native_writer",
    "illustrator_reopen",
)


class StageAudit:
    """Persist stage failures without treating successful execution as fidelity."""

    def __init__(self, path):
        self.path = Path(path)
        self.report = {
            "schema_version": 1,
            "quality_status": "UNVERIFIED",
            "stages": {name: {"execution": "not_run", "checks": {}} for name in STAGES},
        }

    def flush(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix="audit-", dir=self.path.parent)
        try:
            with os.fdopen(descriptor, "w") as stream:
                json.dump(self.report, stream, ensure_ascii=False, indent=2, allow_nan=False)
            os.replace(temporary, self.path)
        finally:
            Path(temporary).unlink(missing_ok=True)

    @contextmanager
    def stage(self, name):
        entry = self.report["stages"][name]
        entry.update(execution="running")
        self.flush()
        started = time.perf_counter()
        try:
            yield entry
        except Exception as error:
            entry.update(execution="failed", error_type=type(error).__name__, error=str(error))
            if getattr(error, "issues", None):
                entry["issues"] = error.issues
            self.report["quality_status"] = "FAILED"
            self.report.setdefault("first_failed_stage", name)
            raise
        else:
            entry["execution"] = "completed"
            entry.pop("error", None)
            entry.pop("error_type", None)
            entry.pop("issues", None)
            failed = [stage for stage in STAGES if self.report["stages"][stage]["execution"] == "failed"]
            if not failed and self.report["quality_status"] == "FAILED":
                self.report["quality_status"] = "UNVERIFIED"
                self.report.pop("first_failed_stage", None)
        finally:
            elapsed = time.perf_counter() - started
            attempt = {"seconds": elapsed, "execution": entry["execution"]}
            for key in ("error", "error_type", "issues"):
                if key in entry:
                    attempt[key] = entry[key]
            entry.setdefault("runs", []).append(attempt)
            entry["seconds"] = sum(run["seconds"] for run in entry["runs"])
            self.flush()

    def run(self, name, operation, *args, **kwargs):
        with self.stage(name):
            return operation(*args, **kwargs)

    def timings(self, stage, values):
        """Record diagnostic sub-timings without changing execution status."""
        entry = self.report["stages"].setdefault(stage, {"execution": "not_run", "checks": {}})
        entry.setdefault("timings", {}).update(
            {name: round(float(value), 4) for name, value in values.items()}
        )
        self.flush()

    def check(self, stage, name, status, evidence):
        if status not in QUALITY_STATUSES:
            raise ValueError(f"Unknown quality status: {status}")
        self.report["stages"][stage]["checks"][name] = {"status": status, "evidence": evidence}
        # A passed partial check must never promote the entire pipeline.
        self.flush()
