"""Adobe-free PDF to native AI orchestration, shared by the CLI and integrations."""

import hashlib
import io
import json
import logging
import math
import time
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

import pikepdf
import pymupdf
import zstandard


logger = logging.getLogger("figureclean.export_ai")


def run(command, env):
    start = time.monotonic()
    logger.info("Starting command: %r", command)
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=600)
    logger.info(
        "Command finished in %.2fs, exit=%s\nstdout: %s\nstderr: %s",
        time.monotonic() - start,
        result.returncode,
        result.stdout,
        result.stderr,
    )
    if result.returncode:
        raise RuntimeError(f"{Path(command[0]).name} failed: {(result.stderr or result.stdout)[-4000:]}")


def native_check(path, expected):
    with pikepdf.open(path) as pdf:
        private = pdf.pages[0].PieceInfo.Illustrator.Private
        keys = sorted(
            (str(k) for k in private if re.fullmatch(r"/AI(?:PDF)?PrivateData\d+", str(k))),
            key=lambda k: int(re.search(r"\d+$", k)[0]),
        )
        packed = b"".join(private[k].read_bytes() for k in keys)
    marker = b"%AI24_ZStandard_Data"
    if not packed.startswith(marker):
        raise ValueError("Missing native Illustrator records")
    native = zstandard.ZstdDecompressor().decompress(packed[len(marker) :], max_output_size=512_000_000)
    count = native.count(b"/AI11Text :")
    if count != expected:
        raise ValueError(f"Native frame count mismatch: {count} != {expected}")
    return {
        "native_text_records": count,
        "private_records_valid": True,
        "illustrator_runtime_verified": False,
    }


def export_ai(
    source,
    output,
    *,
    pages=None,
    report=None,
    font_files=None,
    font=None,
    min_font_size=None,
    max_font_size=None,
    remove_backgrounds=True,
    remove_duplicates=True,
    release_text_clipping=True,
    canvas_width=None,
    canvas_height=None,
):
    """Export one page as .ai, or selected pages as a ZIP. Page numbers are one-based."""
    for value in (min_font_size, max_font_size, canvas_width, canvas_height):
        if value is not None and (not math.isfinite(value) or value <= 0):
            raise ValueError("Font size must be a finite positive number")
    if min_font_size and max_font_size and min_font_size > max_font_size:
        raise ValueError("Minimum font size must not exceed maximum")
    logger.info(
        "Export requested: source=%s output=%s pages=%s font=%s min=%s max=%s",
        source,
        output,
        pages,
        font,
        min_font_size,
        max_font_size,
    )
    source, output = Path(source).resolve(), Path(output).resolve()
    report = Path(report).resolve() if report else None
    if source == output or (report and report in (source, output)):
        raise ValueError("Input, output and report must be different files")
    from .proof_runtime import NativeRuntime

    runtime = NativeRuntime(font_files, font)
    options = dict(
        font=font,
        min_font_size=min_font_size,
        max_font_size=max_font_size,
        remove_backgrounds=remove_backgrounds,
        remove_duplicates=remove_duplicates,
        release_text_clipping=release_text_clipping,
        canvas_width=canvas_width,
        canvas_height=canvas_height,
    )
    artifacts, reports = {}, []
    with pymupdf.open(source) as doc:
        selected = list(pages) if pages is not None else list(range(1, len(doc) + 1))
        if (
            not selected
            or len(set(selected)) != len(selected)
            or any(p < 1 or p > len(doc) for p in selected)
        ):
            raise ValueError("Select distinct, valid one-based page numbers")
        if output.suffix.lower() not in (".ai", ".zip") or (
            output.suffix.lower() == ".ai" and len(selected) != 1
        ):
            raise ValueError("Use .ai for one page, or .zip for multiple pages")
        for page in selected:
            with tempfile.TemporaryDirectory(prefix="native-", dir=runtime.work) as folder:
                folder = Path(folder)
                ai = folder / "result.ai"
                if len(doc) == 1:
                    pdf_bytes = source.read_bytes()
                else:
                    with pymupdf.open() as single:
                        single.insert_pdf(doc, from_page=page - 1, to_page=page - 1)
                        pdf_bytes = single.tobytes()
                geometry, scene = runtime.prepare(pdf_bytes, folder, options)
                runtime.write(geometry, ai)
                checks = native_check(ai, len(scene["texts"]))
                logger.info("Page %s: native validation passed: %s", page, checks)
                name = f"{source.stem}_p{page}_clean.ai"
                artifacts[name] = ai.read_bytes()
                reports.append(
                    dict(
                        page=page,
                        file=name,
                        logical_texts=len(scene["texts"]),
                        characters=sum(len(t["geometry"]) for t in scene["texts"]),
                        checks=checks,
                        scene=scene,
                    )
                )
    result = dict(
        backend="Scientific Inkscape + PROOF",
        adobe_runtime_required=False,
        source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        pages=reports,
    )
    if output.suffix.lower() == ".zip":
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in artifacts.items():
                archive.writestr(name, data)
            archive.writestr("report.json", json.dumps(result, ensure_ascii=False, indent=2))
        data = buffer.getvalue()
    else:
        data = next(iter(artifacts.values()))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as temp:
        temp.write(data)
        temporary = Path(temp.name)
    temporary.replace(output)
    if report:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Export complete: %s", output)
    return result
