"""Measure real isolated Composer operations, including process startup costs."""

import argparse
import hashlib
import json
import platform
from pathlib import Path
import statistics
import threading
import time
import uuid

import psutil

from figureclean import FigureComposer
from figureclean.worker import run_operation


def percentile(values, fraction):
    ordered = sorted(values)
    location = (len(ordered) - 1) * fraction
    lower = int(location)
    return ordered[lower] + (ordered[min(lower + 1, len(ordered) - 1)] - ordered[lower]) * (location - lower)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if args.repeats < 2:
        parser.error("At least two repetitions are required")
    if args.output.exists():
        parser.error("Use a new output directory to preserve cold-start evidence")
    args.output.mkdir(parents=True)
    fig = FigureComposer(workspace=args.output / "work")
    panel = fig.add_pdf(args.input, x_mm=0, y_mm=0, width_mm=183)
    panel.update(
        mode="scientific",
        formatting_width_pt=panel["width_pt"],
        typography_config=dict(mode="proportional", min_font_size_pt=5, max_font_size_pt=8),
        layout_config=dict(mode="fixed_width"),
    )
    records = []

    def measure(label, operation):
        stopped = threading.Event()
        samples = []

        def sample():
            process = psutil.Process()
            while not stopped.is_set():
                total = 0
                for child in [process, *process.children(recursive=True)]:
                    try:
                        total += child.memory_info().rss
                    except psutil.Error:
                        pass
                samples.append(total)
                stopped.wait(0.05)

        monitor = threading.Thread(target=sample, daemon=True)
        monitor.start()
        started = time.monotonic()
        name = uuid.uuid4().hex
        record = dict(operation=label)
        try:
            result = run_operation(fig.workspace, fig.project, operation, panel_id=panel["id"], name=name)
            if operation == "preview":
                panel["width_pt"], panel["height_pt"] = result["size"]
                fig.project["artboard"].update(
                    width_pt=panel["width_pt"], height_pt=panel["height_pt"], margin_pt=0
                )
            artifact = fig.workspace / (name + (".ai" if operation == "export" else ".png"))
            record.update(
                status="PASS",
                output_bytes=artifact.stat().st_size,
                sha256=hashlib.sha256(artifact.read_bytes()).hexdigest(),
            )
        except Exception as error:
            record.update(status="FAILED", error=str(error))
        finally:
            record["seconds"] = time.monotonic() - started
            stopped.set()
            monitor.join()
            record["host_process_tree_peak_rss_bytes"] = max(samples, default=0)
            records.append(record)
            print(label, record["status"], round(record["seconds"], 3), flush=True)
        return record["status"] == "PASS"

    if measure("cold_preview", "preview"):
        for _ in range(args.repeats):
            measure("repeated_apply", "preview")
        for _ in range(args.repeats):
            measure("prepared_export", "export")
    summary = {}
    for label in sorted({r["operation"] for r in records}):
        values = [r["seconds"] for r in records if r["operation"] == label]
        summary[label] = dict(
            n=len(values), median=statistics.median(values), p95=percentile(values, 0.95), maximum=max(values)
        )
    report = dict(
        schema_version=1,
        source_sha256=hashlib.sha256(args.input.read_bytes()).hexdigest(),
        platform=platform.platform(),
        python=platform.python_version(),
        records=records,
        summary=summary,
        limitations=[
            "Host RSS excludes the Docker daemon and remote writer containers",
            "Cold preview has one observation; its percentile is not a population estimate",
            "Repeated Apply includes worker startup but excludes browser network and polling",
            "Small-sample timing is diagnostic, not final corpus performance acceptance",
        ],
    )
    (args.output / "report.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
