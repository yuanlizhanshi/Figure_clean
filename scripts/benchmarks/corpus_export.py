#!/usr/bin/env python3
"""Export a PDF corpus through ``figureclean export-ai`` without touching the source tree.

Every input is copied before conversion. The harness refuses an output tree that
overlaps the source tree, records source hashes before/after the run, validates
native AI text records and page sizes, optionally compares raster SSIM, and
classifies failures so they can be triaged and rerun.
"""

from __future__ import annotations

import argparse
import csv
import fnmatch
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

DEFAULT_SOURCE = Path("/mnt/c/Users/armstrong/Desktop/NB4_final_version")
REPO_ROOT = Path(__file__).resolve().parents[2]
FIELDS = [
    "relative_path",
    "sha256",
    "bytes",
    "pages",
    "status",
    "failure_class",
    "wall_seconds",
    "export_seconds",
    "exit_code",
    "expected_texts",
    "native_texts",
    "page_size_ok",
    "ssim_150",
    "ssim_300",
    "stage_seconds",
    "output",
    "log",
    "error",
]

FAILURE_PATTERNS = [
    ("SI_MEMBERSHIP", r"Incomplete SI membership"),
    ("INVALID_INPUT", r"PDF has no pages|Select distinct, valid one-based page numbers|Invalid PDF resources|InvalidPDF|FileDataError|cannot open document|is encrypted"),
    ("FONT_UNRESOLVED", r"Missing exact original font|Missing original font|No .* face covers|ExportFontError|Missing .* in "),
    ("ANIM_OUTPUT", r"\bANIM_OUTPUT\b|Native frame count mismatch|Missing native Illustrator records|PROOF can't write|opacity masks"),
    ("VALIDATION", r"output validation"),
    ("TIMEOUT", r"\bTIMEOUT\b|Timed out|TimeoutExpired|timed out"),
    ("ENV_MISSING", r"Configure FIGURECLEAN_SI_PATH|executable not found|docker: not found|preflight|Inkscape not found"),
    ("GEOMETRY", r"geometry adapter|Tracking out of writer range|Canvas must not|one source character"),
    ("OUTLINE_TEXT", r"OUTLINE_TEXT|outline text"),
]
COMMAND_TIME = re.compile(r"Command finished in ([0-9.]+)s")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def inventory(root, files):
    result = {}
    for path in files:
        rel = path.relative_to(root).as_posix()
        stat = path.stat()
        result[rel] = {"sha256": sha256_file(path), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    return result


def collect_pdfs(root, only=None):
    files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")
    if only:
        files = [p for p in files if fnmatch.fnmatch(p.relative_to(root).as_posix(), only)]
    return files


def safe_name(relative):
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(relative).stem)[:80].strip("._") or "input"
    return f"{sha256_bytes(relative.encode())[:10]}_{stem}"


def classify(text):
    for name, pattern in FAILURE_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return name
    return "UNKNOWN"


def percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[index]


def read_stage_seconds(stages_root):
    stages = {}
    if not stages_root or not stages_root.is_dir():
        return stages
    for audit in stages_root.rglob("stage-audit.json"):
        try:
            report = json.loads(audit.read_text())
        except (OSError, ValueError):
            continue
        for name, entry in (report.get("stages") or {}).items():
            seconds = entry.get("seconds")
            if isinstance(seconds, (int, float)):
                stages[name] = round(stages.get(name, 0.0) + seconds, 3)
    return stages


def page_rect(data, page_index=0):
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = doc[page_index]
        return page.rect.width, page.rect.height, len(doc)


def validate_native_output(outfile, report, source_bytes, ssim_dpi):
    """Return validation details; raise ValueError with ``output validation`` on failure."""
    from figureclean.backends.proof_export import native_check

    problems = []
    ssim = {}
    page_sizes = []
    native_counts = []
    expected_counts = []
    entries = report.get("pages", [])
    if not entries:
        raise ValueError("output validation: empty report")
    if outfile.suffix.lower() == ".zip":
        with zipfile.ZipFile(outfile) as archive:
            names = set(archive.namelist())
            for entry in entries:
                name = entry.get("file")
                if name not in names:
                    problems.append(f"missing {name}")
                    continue
                data = archive.read(name)
                expected = entry.get("logical_texts", 0)
                with _temporary_file(data) as temporary:
                    checks = native_check(temporary, expected)
                record = checks["native_text_records"]
                native_counts.append(record)
                expected_counts.append(expected)
                if record != expected:
                    problems.append(f"{name}: {record} != {expected}")
                width, height, count = page_rect(data)
                if count != 1:
                    problems.append(f"{name}: {count} pages")
                source_page = entry.get("page", 1) - 1
                source_width, source_height, _ = page_rect(source_bytes, source_page)
                if abs(width - source_width) > 0.05 or abs(height - source_height) > 0.05:
                    problems.append(
                        f"{name}: size {(width, height)} != {(source_width, source_height)}"
                    )
                page_sizes.append([round(width, 3), round(height, 3)])
                if ssim_dpi:
                    value = _ssim(source_bytes, source_page, data, ssim_dpi)
                    if value is not None:
                        key = str(ssim_dpi)
                        ssim[key] = min(ssim.get(key, 1.0), value)
    else:
        data = outfile.read_bytes()
        if len(entries) != 1:
            problems.append(f"report has {len(entries)} pages")
        expected = entries[0].get("logical_texts", 0)
        checks = native_check(outfile, expected)
        native_counts.append(checks["native_text_records"])
        expected_counts.append(expected)
        if checks["native_text_records"] != expected:
            problems.append(f"{checks['native_text_records']} != {expected}")
        width, height, count = page_rect(data)
        if count != 1:
            problems.append(f"{count} pages")
        source_page = entries[0].get("page", 1) - 1
        source_width, source_height, _ = page_rect(source_bytes, source_page)
        if abs(width - source_width) > 0.05 or abs(height - source_height) > 0.05:
            problems.append(f"size {(width, height)} != {(source_width, source_height)}")
        page_sizes.append([round(width, 3), round(height, 3)])
        if ssim_dpi:
            value = _ssim(source_bytes, source_page, data, ssim_dpi)
            if value is not None:
                ssim[str(ssim_dpi)] = value
    if problems:
        raise ValueError("output validation: " + "; ".join(problems[:5]))
    return {
        "native_texts": sum(native_counts),
        "expected_texts": sum(expected_counts),
        "page_sizes": page_sizes,
        "ssim": ssim,
    }


class _temporary_file:
    def __init__(self, data):
        self.data = data
        self.path = None

    def __enter__(self):
        import tempfile

        descriptor, name = tempfile.mkstemp(suffix=".ai")
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(self.data)
        self.path = Path(name)
        return self.path

    def __exit__(self, *exc):
        if self.path:
            self.path.unlink(missing_ok=True)


def _ssim(source_bytes, source_page, ai_bytes, dpi):
    from figureclean.validation.rendering import render_pdf
    from figureclean.validation.visual import compare_images

    # Oversized poster pages exceed the render-pixel guard at 150/300 DPI;
    # fall back to the highest safe DPI so quality is still measured.
    for attempt in (dpi, 100, 72, 50, 36):
        try:
            before = render_pdf(source_bytes, source_page, attempt)
            after = render_pdf(ai_bytes, 0, attempt)
            return compare_images(before, after)["ssim"]
        except Exception:
            continue
    return None


def run_one(task):
    relative, source_root, output_root, pages_mode, ssim_dpi, timeout, keep_stages = task
    source_root, output_root = Path(source_root), Path(output_root)
    source = (source_root / relative).resolve()
    if not source.is_relative_to(source_root):
        return {"relative_path": relative, "status": "fail", "failure_class": "INVALID_INPUT",
                "error": "path escapes source root"}
    started = time.monotonic()
    row = {field: "" for field in FIELDS}
    row.update(relative_path=relative, status="fail", failure_class="UNKNOWN")
    try:
        source_bytes = source.read_bytes()
        row["sha256"] = sha256_bytes(source_bytes)
        row["bytes"] = len(source_bytes)
        import pymupdf

        with pymupdf.open(stream=source_bytes, filetype="pdf") as doc:
            pages = len(doc)
        row["pages"] = pages
        folder = output_root / "files" / safe_name(relative)
        folder.mkdir(parents=True, exist_ok=True)
        copy = output_root / "inputs" / (safe_name(relative) + ".pdf")
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(source_bytes)
        one_page = pages_mode == "1" or pages == 1
        outfile = folder / ("result.ai" if one_page else "result.zip")
        report_path = folder / "report.json"
        log_path = folder / "run.log"
        command = [
            sys.executable,
            "-m",
            "figureclean.cli",
            "export-ai",
            str(copy),
            "--output",
            str(outfile),
            "--report",
            str(report_path),
            "--log",
            str(log_path),
        ]
        if pages_mode == "1":
            command += ["--pages", "1"]
        if keep_stages:
            command.append("--keep-stages")
        env = os.environ.copy()
        env["FIGURECLEAN_ROOT"] = str(REPO_ROOT)
        export_started = time.monotonic()
        try:
            completed = subprocess.run(
                command,
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            row.update(
                failure_class="TIMEOUT",
                error=f"timed out after {timeout}s",
                wall_seconds=round(time.monotonic() - started, 3),
                output=str(outfile),
                log=str(log_path),
            )
            row["export_seconds"] = round(time.monotonic() - export_started, 3)
            return row
        row["export_seconds"] = round(time.monotonic() - export_started, 3)
        row["output"], row["log"] = str(outfile), str(log_path)
        row["exit_code"] = completed.returncode
        log_tail = ""
        if log_path.exists():
            log_tail = log_path.read_text(errors="replace")[-200_000:]
        evidence = "\n".join((completed.stdout or "", completed.stderr or "", log_tail))
        if completed.returncode != 0:
            row["failure_class"] = classify(evidence)
            row["error"] = (completed.stderr or completed.stdout or log_tail).strip()[-1500:]
            row["wall_seconds"] = round(time.monotonic() - started, 3)
            stage_root = folder
            row["stage_seconds"] = json.dumps(read_stage_seconds(stage_root), sort_keys=True)
            return row
        report = json.loads(report_path.read_text())
        details = validate_native_output(outfile, report, source_bytes, ssim_dpi)
        row.update(
            status="pass",
            failure_class="",
            expected_texts=details["expected_texts"],
            native_texts=details["native_texts"],
            page_size_ok=True,
            error="",
        )
        for key, value in details["ssim"].items():
            row["ssim_" + key] = round(value, 6)
        stage_root = folder
        stages = read_stage_seconds(stage_root)
        if stages:
            row["stage_seconds"] = json.dumps(stages, sort_keys=True)
        else:
            times = [float(value) for value in COMMAND_TIME.findall(log_tail)]
            if times:
                row["stage_seconds"] = json.dumps({"commands": round(sum(times), 3)}, sort_keys=True)
    except Exception as exc:  # noqa: BLE001 - harness must classify every failure
        row["failure_class"] = classify(f"{type(exc).__name__}: {exc}")
        row["error"] = f"{type(exc).__name__}: {exc}"[-1500:]
    row["wall_seconds"] = round(time.monotonic() - started, 3)
    return row


def summary_for(rows, run_root, source_root, params, source_unchanged, total_seconds):
    passed = [row for row in rows if row["status"] == "pass"]
    failures = [row for row in rows if row["status"] != "pass"]
    classes = {}
    for row in failures:
        classes[row["failure_class"]] = classes.get(row["failure_class"], 0) + 1
    walls = [float(row["wall_seconds"]) for row in passed if row["wall_seconds"] not in ("", None)]
    stages = {}
    for row in passed:
        raw = row.get("stage_seconds") or ""
        if not raw:
            continue
        try:
            values = json.loads(raw)
        except ValueError:
            continue
        for name, seconds in values.items():
            stages.setdefault(name, []).append(float(seconds))
    return {
        "run_root": str(run_root),
        "source_root": str(source_root),
        "params": params,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(rows),
        "passed": len(passed),
        "failed": len(failures),
        "failure_classes": dict(sorted(classes.items())),
        "wall_seconds": {
            "median": round(statistics.median(walls), 3) if walls else None,
            "mean": round(statistics.mean(walls), 3) if walls else None,
            "p95": round(percentile(walls, 0.95), 3) if walls else None,
            "max": round(max(walls), 3) if walls else None,
        },
        "stage_median_seconds": {
            name: round(statistics.median(values), 3) for name, values in sorted(stages.items())
        },
        "source_unchanged": source_unchanged,
        "total_seconds": round(total_seconds, 3),
    }


def write_outputs(rows, run_root, source_root, params, source_unchanged, total_seconds):
    rows = sorted(rows, key=lambda row: row["relative_path"])
    with open(run_root / "results.csv", "w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    failures = [row["relative_path"] for row in rows if row["status"] != "pass"]
    (run_root / "failures.txt").write_text("\n".join(failures) + ("\n" if failures else ""))
    summary = summary_for(rows, run_root, source_root, params, source_unchanged, total_seconds)
    (run_root / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary, failures


def load_rows(run_root):
    path = run_root / "results.csv"
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as stream:
        return [dict(row) for row in csv.DictReader(stream)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--timeout", type=float, default=None)
    parser.add_argument("--pages", choices=("all", "1"), default=None)
    parser.add_argument("--ssim", choices=("150", "300", "off"), default=None)
    parser.add_argument("--only", help="fnmatch against the source-relative path")
    parser.add_argument("--keep-stages", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--rerun-failures", type=Path, help="Rerun only the failures recorded in this run")
    args = parser.parse_args(argv)

    if args.rerun_failures:
        run_root = args.rerun_failures.resolve()
        previous = json.loads((run_root / "summary.json").read_text())
        source_root = Path(previous["source_root"]).resolve()
        params = previous.get("params", {})
        previous_rows = load_rows(run_root)
        relative_paths = [
            line.strip() for line in (run_root / "failures.txt").read_text().splitlines() if line.strip()
        ]
        output_root = run_root
        args.pages = args.pages or params.get("pages", "all")
        args.ssim = args.ssim or params.get("ssim", "off")
        args.timeout = args.timeout or params.get("timeout", 900)
        args.workers = args.workers or params.get("workers", min(4, os.cpu_count() or 1))
    else:
        args.workers = args.workers or min(4, os.cpu_count() or 1)
        args.timeout = args.timeout or 900
        args.pages = args.pages or "all"
        args.ssim = args.ssim or "off"
        source_root = args.source.resolve()
        if not source_root.is_dir():
            parser.error(f"source directory does not exist: {source_root}")
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        output_root = (args.output or (REPO_ROOT / ".figureclean-work" / "corpus" / timestamp)).resolve()
        params = {
            "workers": args.workers,
            "timeout": args.timeout,
            "pages": args.pages,
            "ssim": args.ssim,
            "only": args.only,
        }
        previous_rows = []
        files = collect_pdfs(source_root, args.only)
        relative_paths = [path.relative_to(source_root).as_posix() for path in files]

    output_root.mkdir(parents=True, exist_ok=True)
    if source_root == output_root or source_root in output_root.parents:
        parser.error("output directory must not be inside the source directory")
    inputs_root = output_root / "inputs"
    if inputs_root == source_root or source_root in inputs_root.parents:
        parser.error("input copies must not be written into the source directory")
    if not relative_paths:
        parser.error("no PDFs selected")

    ssim_dpi = None if args.ssim == "off" else int(args.ssim)
    all_files = collect_pdfs(source_root)
    before = inventory(source_root, all_files)
    started = time.monotonic()
    tasks = [
        (relative, str(source_root), str(output_root), args.pages, ssim_dpi, args.timeout, args.keep_stages)
        for relative in relative_paths
    ]
    rows = []
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(run_one, task): task[0] for task in tasks}
        for index, future in enumerate(as_completed(futures), 1):
            row = future.result()
            rows.append(row)
            state = "pass" if row["status"] == "pass" else row["failure_class"]
            print(f"[{index}/{len(tasks)}] {state:16s} {row['wall_seconds']:7.2f}s {row['relative_path']}", flush=True)
    after = inventory(source_root, all_files)
    source_unchanged = before == after

    merged = {row["relative_path"]: row for row in previous_rows}
    merged.update({row["relative_path"]: row for row in rows})
    all_rows = [merged[relative] for relative in sorted(merged)]
    summary, failures = write_outputs(
        all_rows, output_root, source_root, params, source_unchanged, time.monotonic() - started
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if failures:
        print(f"\n{len(failures)} failure(s); see {output_root / 'failures.txt'}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
