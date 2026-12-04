"""Adobe-free PDF to native AI orchestration, shared by the CLI and integrations."""

import hashlib
import io
import json
import logging
import math
import time
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

import pikepdf
import pymupdf
import zstandard

from .proof_geometry import adapt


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
    root = Path(os.environ.get("FIGURECLEAN_ROOT", Path.cwd()))
    inkscape = os.environ.get(
        "FIGURECLEAN_INKSCAPE", str(Path.home() / ".local/opt/figureclean/squashfs-root/AppRun")
    )
    si = Path(os.environ.get("FIGURECLEAN_SI_PATH", root / "third_party/Scientific-Inkscape"))
    proof = os.environ.get("FIGURECLEAN_PROOF")
    env = os.environ.copy()
    env["INKSCAPE_COMMAND"] = inkscape
    config = Path.home() / ".local/opt/figureclean/fonts.conf"
    if config.exists():
        env.setdefault("FONTCONFIG_FILE", str(config))
    fonts = font_files or [p for p in os.environ.get("FIGURECLEAN_FONT_FILES", "").split(os.pathsep) if p]
    if not fonts:
        fonts = [str(p) for p in Path("/mnt/c/Windows/Fonts").glob("arial*.ttf")]
    if font:
        # Fontconfig locates installed faces; configured_text verifies the exact family/style.
        for style in ("Regular", "Bold", "Italic", "Bold Italic"):
            matched = subprocess.run(
                ["fc-match", "-f", "%{file}", f"{font}:style={style}"],
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            candidate = matched.stdout.strip()
            if matched.returncode == 0 and Path(candidate).is_file() and candidate not in fonts:
                fonts.append(candidate)
    if not si.joinpath("scientific_inkscape/flatten_plots.py").exists():
        raise ValueError("Configure FIGURECLEAN_SI_PATH with Scientific Inkscape")
    work = Path(os.environ.get("FIGURECLEAN_WORKDIR", root / ".figureclean-work")).resolve()
    work.mkdir(parents=True, exist_ok=True)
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
            with tempfile.TemporaryDirectory(prefix="native-", dir=work) as folder:
                folder = Path(folder)
                original, imported, flat, geometry, ai = [
                    folder / n for n in ("input.pdf", "import.svg", "flat.svg", "geometry.svg", "result.ai")
                ]
                if len(doc) == 1:
                    original.write_bytes(source.read_bytes())
                else:
                    with pymupdf.open() as single:
                        single.insert_pdf(doc, from_page=page - 1, to_page=page - 1)
                        single.save(original)
                run(
                    [
                        inkscape,
                        str(original),
                        "--pdf-font-strategy=keep",
                        "--export-type=svg",
                        "--export-filename=" + str(imported),
                    ],
                    env,
                )
                run(
                    [
                        sys.executable,
                        str(Path(__file__).with_name("scientific_worker.py")),
                        str(imported),
                        str(flat),
                        str(si),
                        json.dumps(
                            dict(
                                fixtext=True,
                                deepungroup=True,
                                removerectw=remove_backgrounds,
                                removeduppaths=remove_duplicates,
                                removetextclips=release_text_clipping,
                            )
                        ),
                    ],
                    env,
                )
                try:
                    logger.info("Page %s: adapting original glyph geometry", page)
                    scene = adapt(
                        original.read_bytes(),
                        flat,
                        geometry,
                        fonts,
                        font=font,
                        min_font_size=min_font_size,
                        max_font_size=max_font_size,
                        remove_backgrounds=remove_backgrounds,
                        canvas_width=canvas_width,
                        canvas_height=canvas_height,
                    )
                except KeyError as exc:
                    raise ValueError(
                        f"Missing exact original font or text resource: {exc}. Supply --font-file."
                    ) from exc
                args = [
                    str(geometry),
                    "--export-extension=org.inkscape.output.ai.native",
                    "--export-filename=" + str(ai),
                ]
                if proof:
                    command = [proof, *args]
                else:
                    # The existing isolated PROOF build; all document files stay in its mounted workspace.
                    mapped = [a.replace(str(root.resolve()), "/project") for a in args]
                    if not folder.is_relative_to(root.resolve()):
                        raise ValueError("Docker PROOF requires FIGURECLEAN_WORKDIR inside FIGURECLEAN_ROOT")
                    command = [
                        "docker",
                        "exec",
                        "-e",
                        "LD_LIBRARY_PATH=/opt/proof-deps/lib:/opt/proof-deps/lib/x86_64-linux-gnu:/work/build/lib",
                        "-e",
                        "FONTCONFIG_FILE=/work/fonts.conf",
                        "-e",
                        "INKSCAPE_DATADIR=/work/PROOF-vector-workspace/share",
                        "figureclean-proof-build",
                        "/work/build/bin/inkscape",
                        *mapped,
                    ]
                run(command, env)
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
