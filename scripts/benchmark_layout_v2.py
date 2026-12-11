"""Serial, resumable development benchmark through bounded production workers."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import time
import uuid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True, help="JSON list of source PDF paths")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument("--width-mm", type=float, default=80)
    parser.add_argument("--engine", choices=("legacy", "v2"), default="v2")
    parser.add_argument("--minimum-font", type=float)
    args = parser.parse_args()
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[name] = "1"
    from figureclean.composer import FigureComposer
    from figureclean.worker import run_operation, WorkerLimits

    args.output.mkdir(parents=True, exist_ok=True)
    lock_dir = Path.home() / ".cache" / "figureclean"
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock = (lock_dir / "benchmark.lock").open("w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    paths = json.loads(args.manifest.read_text())
    results = args.output / "results.jsonl"
    previous = [json.loads(line) for line in results.read_text().splitlines()] if results.exists() else []
    done = {r["input"] for r in previous}
    limits = WorkerLimits(timeout_seconds=240, cpu_seconds=180, cpu_cores=2, memory_mb=4096)
    tested = 0
    for index, path in enumerate(paths):
        if path in done:
            continue
        if tested >= args.limit:
            break
        mem = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        available = int(mem["MemAvailable"].split()[0]) * 1024
        if available < 8 * 1024**3:
            raise RuntimeError("Benchmark stopped: less than 8 GiB host available memory")
        workspace = args.output / f"sample-{index:03d}"
        composer = FigureComposer(workspace=workspace)
        started = time.monotonic()
        row = dict(
            input=path,
            engine=args.engine,
            width_mm=args.width_mm,
            memory_available_before=available,
            limits=vars(limits),
        )
        try:
            panel = composer.add_pdf(path, width_mm=args.width_mm)
            panel["mode"] = "scientific"
            panel["layout_config"] = {
                "mode": "fixed_width",
                "allow_size_expansion": False,
                "engine": args.engine,
            }
            if args.minimum_font:
                panel["typography_config"] = {"mode": "proportional", "min_font_size_pt": args.minimum_font}
            preview = run_operation(
                workspace,
                composer.project,
                "preview",
                panel_id=panel["id"],
                name=uuid.uuid4().hex,
                limits=limits,
            )
            panel["height_pt"] = preview["final_size_pt"][1]
            name = uuid.uuid4().hex
            run_operation(workspace, composer.project, "export", name=name, limits=limits)
            report = json.loads((workspace / (name + ".report.json")).read_text())
            row.update(
                export_status="EXPORT_PASS",
                layout_status=report.get("layout_status", "UNVERIFIED"),
                report=str(workspace / (name + ".report.json")),
                warnings=report.get("warnings", []),
            )
        except Exception as exc:
            row.update(export_status="EXPORT_FAILED", error_type=type(exc).__name__, error=str(exc))
        row["seconds"] = time.monotonic() - started
        with results.open("a") as out:
            out.write(json.dumps(row) + "\n")
        print(json.dumps(row), flush=True)
        tested += 1


if __name__ == "__main__":
    main()
