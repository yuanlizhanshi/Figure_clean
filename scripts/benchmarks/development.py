"""Replay every registered development page without skipping detector failures."""

import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def source_digest():
    digest = hashlib.sha256()
    for path in sorted(Path("src/figureclean").rglob("*.py")):
        digest.update(str(path).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", type=Path, default=Path("benchmarks/nb4_layout_audit/inventory.json"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--width-mm", type=float)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    initial = source_digest()
    unique = {}
    for row in json.loads(args.inventory.read_text()):
        unique.setdefault((row["sha256"], row["page"]), row)
    rows = list(unique.values())[: args.limit]
    started = time.monotonic()

    def run(row):
        folder = args.output / (row["sha256"][:16] + "-" + str(row["page"]))
        folder.mkdir(exist_ok=True)
        row = dict(row)
        row.setdefault("panels", 0)
        if args.width_mm is not None:
            row["test_width_mm"] = args.width_mm
        request = folder / "input.json"
        request.write_text(json.dumps(row))
        result = folder / "result.json"
        result.unlink(missing_ok=True)
        with (folder / "run.log").open("w") as log:
            process = subprocess.Popen(
                [sys.executable, str(Path(__file__).with_name("development_case.py")), str(request)],
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                process.wait(timeout=240)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        if process.returncode == 0 and result.is_file():
            value = json.loads(result.read_text())
        else:
            value = dict(row, status="failed", stage="worker", error=f"Exit {process.returncode}")
        print(value["status"], row["file"], value.get("error", "")[:500], flush=True)
        return value

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(run, rows))
    final = source_digest()
    report = dict(
        schema_version=1,
        requested_width_mm=args.width_mm,
        dataset="development",
        independent_generalization=False,
        algorithm_sha256_start=initial,
        algorithm_sha256_end=final,
        frozen_run=initial == final,
        seconds=time.monotonic() - started,
        results=results,
    )
    (args.output / "report.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
