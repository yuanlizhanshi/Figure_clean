import io
import logging

import pymupdf as fitz
import pikepdf

from .cleaners import background, clipping, duplicate, grouping, invisible, stroke, text, text_clipping
from .parsers.pdf_parser import analyze_stream
from .validation.rendering import render_pdf
from .validation.structural import compare_structure
from .validation.visual import compare_images

logger = logging.getLogger(__name__)
RULES = [
    ("background", "remove_backgrounds", background),
    ("clipping", "simplify_clipping", clipping),
    ("text_clipping", "release_text_clipping", text_clipping),
    ("stroke", "remove_invisible_strokes", stroke),
    ("invisible", "remove_invisible_objects", invisible),
    ("duplicate", "remove_duplicates", duplicate),
    ("text", "merge_text", text),
    ("grouping", "simplify_groups", grouping),
]


def validate(before, after, config, pages, background_change=False, text_clip_change=False):
    structural = compare_structure(before, after)
    visuals = []
    passed = structural["passed"]
    for pi in pages:
        for dpi in config.validation_dpis:
            for bg in ["white", "gray"] if background_change else ["white", "gray"]:
                a = render_pdf(before, pi, dpi, bg, config.max_render_pixels)
                b = render_pdf(after, pi, dpi, bg, config.max_render_pixels)
                metrics = compare_images(a, b)
                intentional = text_clip_change or (background_change and bg == "gray")
                ok = (
                    metrics.get("ssim", 0) >= config.min_ssim
                    and metrics.get(
                        "significant_changed_pixel_fraction"
                        if background_change
                        else "changed_pixel_fraction",
                        1,
                    )
                    <= config.max_changed_fraction
                    and metrics.get("max_pixel_difference", 255) <= config.max_pixel_difference
                )
                passed &= ok or intentional
                visuals.append(
                    dict(
                        page=pi,
                        dpi=dpi,
                        background=bg,
                        intentional=intentional,
                        passed=ok or intentional,
                        **metrics,
                    )
                )
    return dict(passed=bool(passed), structural=structural, visual=visuals)


def run_pipeline(data, config):
    current, changes, validations, warnings, summaries = data, [], [], [], []
    lineage = {}
    with pikepdf.open(io.BytesIO(data)) as doc:
        pages = list(range(len(doc.pages))) if config.pages is None else sorted(set(config.pages))
        if any(p < 0 or p >= len(doc.pages) for p in pages):
            raise ValueError("Page index out of range")
    if config.clipping_mode == "geometry":
        warnings.append("Geometry clipping not implemented: using conservative safe clipping")
    if config.semantic_grouping:
        warnings.append("Semantic grouping is not implemented; original drawing order retained")
    if config.remove_redundant_strokes:
        warnings.append(
            "Redundant-stroke handling is limited to identical adjacent opaque paths via duplicate rule"
        )
    if config.font_mapping:
        warnings.append("Font mapping applies to SVG only; PDF embedded fonts remain unchanged")
    if (
        config.remove_selected_strokes
        or config.normalize_stroke_width is not None
        or config.fix_hairline_strokes
    ):
        raise NotImplementedError(
            "Intentional PDF stroke editing is not yet supported; safe invisible-stroke removal is available"
        )
    for name, flag, module in RULES:
        if not getattr(config, flag) or (name == "clipping" and config.clipping_mode == "off"):
            continue
        pending, candidates = [], 0
        next_lineage = dict(lineage)
        with pikepdf.open(io.BytesIO(current)) as doc:
            for pi in pages:
                page = doc.pages[pi]
                analysis = analyze_stream(
                    page, page.get("/Resources", {}), pi, max_operators=config.max_operators
                )
                if name == "background":
                    # Unknown text/image paint is conservatively bounded by all such paints.
                    # Forms can contain paths, so retain the unknown barrier for those pages.
                    xobjects = page.get("/Resources", {}).get("/XObject", {})
                    if not any(x.get("/Subtype") == "/Form" for x in xobjects.values()):
                        crop = tuple(map(float, page.cropbox))
                        unit = float(page.get("/UserUnit", 1))
                        inverse = ~fitz.Matrix(unit, 0, 0, -unit, -crop[0] * unit, crop[3] * unit)
                        with fitz.open(stream=current, filetype="pdf") as rendered:
                            analysis.unknown_paint_bounds = [
                                tuple(fitz.Rect(box) * inverse)
                                for kind, box in rendered[pi].get_bboxlog()
                                if kind not in {"fill-path", "stroke-path", "ignore-text"}
                            ]
                warnings.extend(analysis.warnings)
                edits = module.propose(analysis, tuple(map(float, page.cropbox)), config)
                if name == "text":
                    edits.update(text.positioned_runs(analysis, page.get("/Resources", {})))
                origins = lineage.get(pi, list(range(len(analysis.instructions))))
                candidates += len(edits)
                if not edits:
                    continue
                rewritten = []
                rewritten_origins = []
                for index, instruction in enumerate(analysis.instructions):
                    if index not in edits:
                        rewritten.append(instruction)
                        rewritten_origins.append(origins[index])
                        continue
                    replacement, reason = edits[index]
                    pending.append(
                        dict(
                            rule=name,
                            page=pi,
                            source_reference={
                                "stream": "page",
                                "operator_index": index,
                                "original_operator_index": origins[index],
                            },
                            object_id=f"p{pi}:op{origins[index]}",
                            reason=reason,
                            status="pending",
                        )
                    )
                    if replacement is not None:
                        rewritten_origins.append(origins[index])
                        rewritten.append(
                            pikepdf.ContentStreamInstruction([], pikepdf.Operator(replacement))
                            if isinstance(replacement, str)
                            else replacement
                        )
                next_lineage[pi] = rewritten_origins
                page.Contents = doc.make_stream(pikepdf.unparse_content_stream(rewritten))
            if not pending:
                summaries.append(dict(rule=name, proposed=0, modified=0, rolled_back=0))
                continue
            output = io.BytesIO()
            doc.save(output)
            candidate = output.getvalue()
        try:
            check = (
                validate(current, candidate, config, pages, name == "background", name == "text_clipping")
                if config.validation
                else {"passed": True, "validated": False}
            )
        except Exception as exc:
            check = {"passed": False, "reason": f"Validation failed: {exc}"}
        validations.append(dict(rule=name, **check))
        accepted = check["passed"]
        for item in pending:
            item["status"] = "accepted" if accepted else "rolled_back"
        changes.extend(pending)
        summaries.append(
            dict(
                rule=name,
                proposed=candidates,
                modified=candidates if accepted else 0,
                rolled_back=0 if accepted else candidates,
            )
        )
        if accepted:
            current = candidate
            lineage = next_lineage
        else:
            warnings.append(f"Rule {name} rolled back: visual, structural or text validation failed")
        logger.info("%s: %s %d edits", name, "accepted" if accepted else "rolled back", candidates)
    return current, changes, validations, sorted(set(warnings)), summaries, lineage
