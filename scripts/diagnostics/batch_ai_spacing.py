"""Batch development-only AI spacing repairs with isolated inputs and fidelity gates."""

import argparse
import hashlib
import io
import json
import subprocess
import sys
import time
from pathlib import Path
import shutil

import numpy as np
import pikepdf
import pymupdf


def graphics_pdf(path):
    """Remove only text-show operations from a diagnostic PDF copy."""
    with pikepdf.open(path) as pdf:
        seen = set()

        def clean(stream, resources):
            key = stream.objgen
            if key in seen:
                return
            seen.add(key)
            ops = [
                op
                for op in pikepdf.parse_content_stream(stream)
                if not hasattr(op, "operator") or str(op.operator) not in ("Tj", "TJ", "'", '"')
            ]
            content = pikepdf.unparse_content_stream(ops)
            if isinstance(stream, pikepdf.Page):
                stream.Contents = pdf.make_stream(content)
            else:
                stream.write(content)
            for obj in resources.get("/XObject", {}).values():
                if obj.get("/Subtype") == "/Form":
                    clean(obj, obj.get("/Resources", resources))

        for page in pdf.pages:
            clean(page, page.Resources)
        output = io.BytesIO()
        pdf.save(output)
        return output.getvalue()


def verify_graphics(before, after):
    report = []
    with (
        pymupdf.open(stream=graphics_pdf(before), filetype="pdf") as a,
        pymupdf.open(stream=graphics_pdf(after), filetype="pdf") as b,
    ):
        if len(a) != len(b):
            raise ValueError("Page count changed")
        for i, (x, y) in enumerate(zip(a, b)):
            if x.rect != y.rect:
                raise ValueError("Page size changed")
            px = x.get_pixmap(matrix=pymupdf.Matrix(2, 2))
            py = y.get_pixmap(matrix=pymupdf.Matrix(2, 2))
            ax = np.frombuffer(px.samples, dtype=np.uint8)
            ay = np.frombuffer(py.samples, dtype=np.uint8)
            if ax.shape != ay.shape:
                raise ValueError("Rendered dimensions changed")
            changed = int(np.count_nonzero(ax != ay))
            report.append(dict(page=i + 1, dpi=144, changed_channels=changed, identical=changed == 0))
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--recursive", action="store_true", help="Include subdirectories explicitly")
    args = parser.parse_args()
    source = args.source.resolve()
    output = args.output.resolve()
    work = args.work.resolve()
    output.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    paths = sorted(
        (source.rglob("*.ai") if args.recursive else source.glob("*.ai")),
        key=lambda p: (len(p.relative_to(source).parts), str(p.relative_to(source))),
    )
    manifest = []
    for index, path in enumerate(paths):
        manifest.append(
            dict(
                index=index,
                relative=str(path.relative_to(source)),
                sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                status="PENDING",
            )
        )
    (work / "manifest.json").write_text(json.dumps(manifest, indent=2))
    report_path = output / "spacing_report.json"
    verified = {}

    def publish():
        report_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False))

    publish()
    for row, path in zip(manifest, paths):
        started = time.monotonic()
        folder = work / f"{row['index']:03d}"
        folder.mkdir(exist_ok=True)
        target = output / row["relative"]
        target.parent.mkdir(parents=True, exist_ok=True)
        print("START", row["index"] + 1, "/", len(paths), row["relative"], flush=True)
        try:
            if row["sha256"] in verified:
                prior = verified[row["sha256"]]
                shutil.copy2(prior["target"], target)
                row.update(status=prior["status"], output=str(target), duplicate_of=prior["relative"])
                publish()
                continue
            command = [
                sys.executable,
                str(Path(__file__).with_name("normalize_ai_spacing.py")),
                str(path),
                "--work",
                str(folder),
            ]
            with (folder / "repair.log").open("w") as log:
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=600)
            if result.returncode:
                raise RuntimeError((folder / "repair.log").read_text()[-3000:])
            summary = json.loads((folder / "summary.json").read_text())
            candidate = Path(summary["output"])
            fidelity = verify_graphics(folder / "latest_before.ai", candidate)
            (folder / "graphics_validation.json").write_text(json.dumps(fidelity, indent=2))
            if not all(p["identical"] for p in fidelity):
                row.update(
                    status="REVIEW_REQUIRED",
                    reason="Non-text PDF rendering changed",
                    graphics=fidelity,
                    candidate=str(candidate),
                )
            else:
                if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                    raise ValueError("Source changed during processing")
                shutil.copy2(candidate, target)
                row.update(
                    status="PASS",
                    output=str(target),
                    frames=summary["frames"],
                    tracking_changes=summary["tracking_changes"],
                    graphics=fidelity,
                    illustrator_reopened=True,
                )
                verified[row["sha256"]] = dict(target=target, status=row["status"], relative=row["relative"])
        except Exception as exc:
            row.update(status="FAILED", error=str(exc))
            if any(
                term in str(exc)
                for term in ("RPC_E_SERVERFAULT", "UNSAVED_USER_DOCUMENT", "TimeoutExpired", "timed out")
            ):
                row["seconds"] = round(time.monotonic() - started, 2)
                publish()
                print("PAUSED", row["relative"], str(exc), flush=True)
                break
        row["seconds"] = round(time.monotonic() - started, 2)
        publish()
        print(row["status"], row["index"] + 1, row.get("tracking_changes"), row["seconds"], flush=True)
    print(
        "SUMMARY",
        {state: sum(r["status"] == state for r in manifest) for state in set(r["status"] for r in manifest)},
        flush=True,
    )


def verify_objects(before, after, tolerance_pt=0.002):
    """Check all graphics, allowing Adobe's 0.001 pt PDF rounding only."""
    maximum = 0.0

    def equal(a, b, tolerance):
        nonlocal maximum
        if isinstance(a, (pymupdf.Point, pymupdf.Rect, pymupdf.Quad)):
            a = list(a)
        if isinstance(b, (pymupdf.Point, pymupdf.Rect, pymupdf.Quad)):
            b = list(b)
        if isinstance(a, dict) and isinstance(b, dict):
            return set(a) == set(b) and all(
                equal(a[k], b[k], tolerance if k in ("items", "rect", "scissor", "width") else 1e-7)
                for k in a
            )
        if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)):
            return len(a) == len(b) and all(equal(x, y, tolerance) for x, y in zip(a, b))
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            difference = abs(a - b)
            if tolerance == tolerance_pt:
                maximum = max(maximum, difference)
            return difference <= tolerance
        return a == b

    differences = []
    with pymupdf.open(before) as a, pymupdf.open(after) as b:
        if len(a) != len(b):
            return dict(passed=False, reason="page count")
        for page, (x, y) in enumerate(zip(a, b)):

            def paintings(page):
                active = {}
                records = []
                for item in page.get_drawings(extended=True):
                    level = item.get("level", 0)
                    active = {k: v for k, v in active.items() if k < level}
                    if item["type"] in ("group", "clip"):
                        active[level] = {k: v for k, v in item.items() if k not in ("level", "seqno")}
                    else:
                        row = {k: v for k, v in item.items() if k not in ("level", "seqno")}
                        row["_context"] = [active[k] for k in sorted(active)]
                        records.append(row)
                return records

            da = paintings(x)
            db = paintings(y)
            if len(da) != len(db):
                differences.append(dict(page=page, reason="drawing count"))
                continue
            for i, (u, v) in enumerate(zip(da, db)):
                for key in set(u) | set(v):
                    if key == "seqno":
                        continue
                    tolerance = (
                        tolerance_pt if key in ("items", "rect", "scissor", "width", "_context") else 1e-7
                    )
                    if not equal(u.get(key), v.get(key), tolerance):
                        differences.append(dict(page=page, object=i, field=key))
            ia = x.get_image_info(hashes=True)
            ib = y.get_image_info(hashes=True)
            if len(ia) != len(ib):
                differences.append(dict(page=page, reason="image count"))
                continue
            for i, (u, v) in enumerate(zip(ia, ib)):
                for key in (
                    "width",
                    "height",
                    "digest",
                    "bbox",
                    "transform",
                    "colorspace",
                    "bpc",
                    "has-mask",
                ):
                    if not equal(u.get(key), v.get(key), tolerance_pt if key in ("bbox", "transform") else 0):
                        differences.append(dict(page=page, image=i, field=key))
    return dict(
        passed=not differences,
        maximum_coordinate_difference_pt=maximum,
        tolerance_pt=tolerance_pt,
        differences=differences,
    )


if __name__ == "__main__":
    main()
