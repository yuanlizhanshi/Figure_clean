"""Subprocess adapter to unmodified Scientific Inkscape; no Adobe dependency.

The external GPL extension is not copied into the FigureClean wheel. Its exact
source version and intermediate logical objects are included in the report.
"""

from collections import Counter
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from lxml import etree
import pikepdf
import pymupdf

from ..validation.rendering import render_pdf
from ..validation.visual import compare_images


def dependencies():
    executable = os.environ.get("FIGURECLEAN_INKSCAPE") or shutil.which("inkscape")
    upstream = os.environ.get("FIGURECLEAN_SI_PATH", "")
    if not executable or not Path(executable).is_file():
        raise ValueError("Set FIGURECLEAN_INKSCAPE to the installed Inkscape executable")
    if not upstream or not (Path(upstream) / "scientific_inkscape/flatten_plots.py").is_file():
        raise ValueError("Set FIGURECLEAN_SI_PATH to a Scientific-Inkscape source checkout")
    return str(Path(executable).resolve()), Path(upstream).resolve()


def assess(before, after, config):
    """Independent PDF render / live-character checks, never operator-count scoring."""
    checks = []
    with pymupdf.open(stream=before, filetype="pdf") as a, pymupdf.open(stream=after, filetype="pdf") as b:
        if len(a) != len(b):
            return False, [{"reason": "page count changed"}]
        for pi, (left, right) in enumerate(zip(a, b)):
            ta, tb = left.get_texttrace(), right.get_texttrace()

            def chars(spans):
                return Counter(chr(c[0]) for span in spans for c in span["chars"])

            item = {
                "page": pi,
                "characters_preserved": chars(ta) == chars(tb),
                "page_geometry_preserved": max(abs(x - y) for x, y in zip(left.rect, right.rect)) < 0.001,
                "visual": [],
            }
            # Reuse the existing strict correspondence checker; changed style is a failure.
            from ..text.glyph_parser import parse_glyphs
            from ..text.validation import match_glyphs

            ga = [g for g in parse_glyphs(before) if g.page == pi]
            gb = [g for g in parse_glyphs(after) if g.page == pi]
            match = match_glyphs(ga, gb, config.max_glyph_displacement_pt)
            item["glyph_correspondence"] = {k: v for k, v in match.items() if k != "matches"}
            if item["page_geometry_preserved"]:
                for dpi in config.validation_dpis:
                    x, y = render_pdf(before, pi, dpi), render_pdf(after, pi, dpi)
                    whole = compare_images(x, y)
                    local = []
                    scale = dpi / 72
                    for span in ta:
                        r = pymupdf.Rect(span["bbox"]) + (-2, -2, 2, 2)
                        box = (
                            max(0, int(r.x0 * scale)),
                            max(0, int(r.y0 * scale)),
                            min(x.width, int(r.x1 * scale) + 1),
                            min(x.height, int(r.y1 * scale) + 1),
                        )
                        if box[2] > box[0] and box[3] > box[1]:
                            local.append(compare_images(x.crop(box), y.crop(box))["ssim"])
                    item["visual"].append(
                        {"dpi": dpi, "whole": whole, "minimum_local_ssim": min(local, default=1.0)}
                    )
            item["passed"] = (
                item["characters_preserved"]
                and item["page_geometry_preserved"]
                and match["complete"]
                and all(
                    v["whole"].get("ssim", 0) >= config.min_ssim and v["minimum_local_ssim"] >= 0.98
                    for v in item["visual"]
                )
            )
            checks.append(item)
    return all(c["passed"] for c in checks), checks


def clean(data, config):
    if config.global_font or config.min_font_size is not None or config.max_font_size is not None:
        raise ValueError(
            "Scientific Inkscape backend does not yet support global font overrides; choose native backend"
        )
    if (
        config.selected_object_ids
        or config.normalize_stroke_width
        or config.remove_selected_strokes
        or config.fix_hairline_strokes
    ):
        raise ValueError("Object-specific edits require the native backend")
    executable, upstream = dependencies()
    env = dict(os.environ, INKSCAPE_COMMAND=executable)
    metadata = upstream / "FIGURECLEAN_UPSTREAM.json"
    report = {
        "backend": "scientific_inkscape",
        "license": "GPL-2.0-or-later (external tool)",
        "upstream": json.loads(metadata.read_text())
        if metadata.exists()
        else {"path": str(upstream), "commit": "unknown"},
        "pages": [],
        "adobe_invoked": False,
        "illustrator_compatibility": "not guaranteed; SVG grouping can fragment on PDF import",
    }
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="figureclean-si-") as temporary:
        folder = Path(temporary)

        def run(args):
            result = subprocess.run(list(map(str, args)), env=env, capture_output=True, timeout=240)
            if result.returncode:
                raise RuntimeError(
                    "Scientific Inkscape backend failed: " + result.stderr.decode(errors="replace")[-3000:]
                )
            return result.stdout.decode(errors="replace").strip()

        report["inkscape_version"] = run([executable, "--version"])
        with pikepdf.open(io.BytesIO(data)) as pdf:
            for pi in config.pages if config.pages is not None else range(len(pdf.pages)):
                page_input = folder / "input.pdf"
                with pikepdf.Pdf.new() as single:
                    single.pages.append(pdf.pages[pi])
                    single.save(page_input)
                imported, flattened, exported = (
                    folder / n for n in ("import.svg", "flattened.svg", "output.pdf")
                )
                run(
                    [
                        executable,
                        page_input,
                        "--pdf-font-strategy=keep",
                        "--export-type=svg",
                        "--export-filename=" + str(imported),
                    ]
                )
                run(
                    [
                        sys.executable,
                        Path(__file__).with_name("scientific_worker.py"),
                        imported,
                        flattened,
                        upstream,
                        json.dumps(
                            {
                                "fixtext": config.merge_text,
                                "deepungroup": config.simplify_groups,
                                "removerectw": config.remove_backgrounds,
                                "removeduppaths": config.remove_duplicates,
                                "removetextclips": config.release_text_clipping,
                            }
                        ),
                    ]
                )
                root = etree.parse(str(flattened))
                logical = [
                    {"text": "".join(t.itertext()), "svg": etree.tostring(t).decode()}
                    for t in root.xpath('//*[local-name()="text"]')
                ]
                run([executable, flattened, "--export-area-page", "--export-filename=" + str(exported)])
                candidate = exported.read_bytes()
                passed, checks = assess(page_input.read_bytes(), candidate, config)
                accepted = passed or not config.validation
                report["pages"].append(
                    {
                        "page": pi,
                        "logical_text_objects": logical,
                        "validation": checks,
                        "status": "accepted"
                        if passed
                        else "accepted_without_validation"
                        if accepted
                        else "rolled_back",
                    }
                )
                if accepted:
                    with pikepdf.open(exported) as converted:
                        pdf.pages[pi] = converted.pages[0]
            result = io.BytesIO()
            pdf.save(result)
    report["seconds"] = time.perf_counter() - start
    # Byte-identical fallback when all pages failed; retain useful recovery diagnostics.
    return (
        result.getvalue() if any(p["status"].startswith("accepted") for p in report["pages"]) else data
    ), report
