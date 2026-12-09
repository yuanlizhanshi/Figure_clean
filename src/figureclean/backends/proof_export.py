"""Adobe-free PDF to native AI orchestration, shared by the CLI and integrations."""

import hashlib
import io
import json
import logging
import math
import os
import shutil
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


def run(command, env, stage="native command"):
    from .errors import ExportError

    start = time.monotonic()
    logger.info("Starting command: %r", command)
    timeout = float(os.environ.get("FIGURECLEAN_CMD_TIMEOUT", "600"))
    try:
        result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise ExportError("ENV_MISSING", stage, f"executable not found: {command[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise ExportError("TIMEOUT", stage, f"{Path(command[0]).name} exceeded {timeout:g}s") from exc
    logger.info(
        "Command finished in %.2fs, exit=%s\nstdout: %s\nstderr: %s",
        time.monotonic() - start,
        result.returncode,
        result.stdout,
        result.stderr,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout or "")[-4000:]
        lowered = detail.casefold()
        if (
            "proof can't write" in lowered
            or "opacity mask" in lowered
            or "pictures in opacity masks" in lowered
        ):
            code = "ANIM_OUTPUT"
        elif "no such file or directory" in lowered or "cannot connect to the docker" in lowered:
            code = "ENV_MISSING"
        else:
            code = "COMMAND_FAILED"
        raise ExportError(code, stage, f"{Path(command[0]).name} failed: {detail}")


def native_records(path):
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
    return native


def native_structure(path):
    """Count native grouping and masking operators, excluding text payloads."""
    records = native_records(path)
    lines = [line.strip() for line in records.splitlines()]
    return dict(
        group_count=lines.count(b"u"),
        clipping_mask_count=lines.count(b"W"),
        opacity_mask_count=records.count(b"(AI9_Mask)"),
    )


def native_check(path, expected):
    native = native_records(path)
    count = native.count(b"/AI11Text :")
    if count != expected:
        raise ValueError(f"Native frame count mismatch: {count} != {expected}")
    return {
        "native_text_records": count,
        "native_structure": native_structure(path),
        "cleanup": json.loads(Path(path).with_suffix(".cleanup.json").read_text())
        if Path(path).with_suffix(".cleanup.json").exists()
        else None,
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
    keep_stages=False,
    font_discovery="auto",
    fallback_font=None,
    repair_resources="auto",
    single_cleanup=None,
    spacing_mode="natural",
):
    """Export one page as .ai, or selected pages as a ZIP. Page numbers are one-based."""
    from .errors import ExportError

    keep_stages = keep_stages or os.environ.get("FIGURECLEAN_KEEP_STAGES", "").lower() in {"1", "true", "yes"}
    if spacing_mode not in ("natural", "preserve"):
        raise ValueError("spacing_mode must be natural or preserve")
    if font_discovery not in ("auto", "off"):
        raise ValueError("font_discovery must be 'auto' or 'off'")
    if repair_resources not in ("auto", "off"):
        raise ValueError("repair_resources must be 'auto' or 'off'")
    if single_cleanup is None:
        single_cleanup = os.environ.get("FIGURECLEAN_SINGLE_CLEANUP", "1").lower() not in {
            "0",
            "false",
            "no",
            "off",
        }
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

    runtime = NativeRuntime(
        font_files,
        font,
        font_discovery=font_discovery != "off",
        fallback_font=fallback_font,
        repair_resources=repair_resources,
    )
    runtime.preflight()
    options = dict(
        font=font,
        min_font_size=min_font_size,
        max_font_size=max_font_size,
        remove_backgrounds=remove_backgrounds,
        remove_duplicates=remove_duplicates,
        release_text_clipping=release_text_clipping,
        canvas_width=canvas_width,
        canvas_height=canvas_height,
        repair_resources=repair_resources,
        single_cleanup=single_cleanup,
    )
    artifacts, reports = {}, []
    with pymupdf.open(source) as doc:
        if not len(doc):
            raise ExportError("INVALID_INPUT", "input", "PDF has no pages")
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
                try:
                    try:
                        geometry, scene = runtime.prepare(pdf_bytes, folder, options)
                        from ..scaling import normalize_scene, ScaleConfig, TypographyConfig, StrokeConfig
                        from .proof_geometry import FontCatalog

                        catalog = FontCatalog([item["path"] for item in scene["fonts"]])
                        typography_result = normalize_scene(
                            geometry,
                            scene,
                            folder / "typography.svg",
                            ScaleConfig(),
                            TypographyConfig(spacing_mode=spacing_mode),
                            StrokeConfig(),
                            catalog,
                        )
                        runtime.write(folder / "typography.svg", ai)
                    except ExportError:
                        raise
                    except Exception as exc:
                        from ..pdf_validation import InvalidPDF

                        if isinstance(exc, InvalidPDF):
                            code = "INVALID_INPUT"
                        elif str(exc).startswith("Incomplete SI membership"):
                            code = "SI_MEMBERSHIP"
                        elif "font" in str(exc).casefold():
                            code = "FONT_UNRESOLVED"
                        else:
                            code = "GEOMETRY"
                        raise ExportError(code, "prepare", str(exc)[:2000]) from exc
                    try:
                        checks = native_check(ai, len(scene["texts"]))
                        from ..scaling import validate_export

                        with pymupdf.open(ai) as verified:
                            validate_export(verified[0], typography_result, catalog)
                        if not typography_result["glyph_validation"]["passed"]:
                            raise ValueError("Natural-spacing native glyph validation failed")
                    except Exception as exc:
                        raise ExportError("ANIM_OUTPUT", "native validation", str(exc)[:2000]) from exc
                finally:
                    if keep_stages:
                        stages = output.parent / (
                            output.stem + (".stages" if len(selected) == 1 else f".p{page}.stages")
                        )
                        stages.mkdir(parents=True, exist_ok=True)
                        for artifact in sorted(folder.iterdir()):
                            if artifact.is_file() and artifact != ai:
                                shutil.copy2(artifact, stages / artifact.name)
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
                        resource_repairs=scene.get("resource_repairs", []),
                        font_substitutions=len(scene.get("font_substitutions", [])),
                        font_style_conflicts=scene.get("font_style_conflicts", {}),
                        font_policy=scene.get("font_policy"),
                        text_policy=scene.get("text_policy", "native_text"),
                        scene=scene,
                        typography=typography_result,
                    )
                )
    result = dict(
        backend="Scientific Inkscape + PROOF",
        adobe_runtime_required=False,
        source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        font_discovery=font_discovery,
        fallback_font=fallback_font,
        repair_resources=repair_resources,
        single_cleanup=bool(single_cleanup),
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
