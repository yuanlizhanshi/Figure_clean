"""Local TJ → tracking rewrite; encoded bytes, resources, paint order and clips retained."""

import copy
import io
import math
import pikepdf
from ..parsers.graphics_state import multiply
from ..validation.rendering import render_pdf
from ..validation.visual import compare_images
from .font_metrics import width_table
from .layout_optimizer import fit_tracking


def instruction(op, *args):
    return pikepdf.ContentStreamInstruction(list(args), pikepdf.Operator(op))


def optimize_stream(page, tolerance):
    resources = page.get("/Resources", {})
    fonts = resources.get("/Font", {})
    state = dict(
        font=None, size=0.0, Tc=0.0, Tw=0.0, Tz=100.0, Tr=0.0, ctm=(1, 0, 0, 1, 0, 0), tm=(1, 0, 0, 1, 0, 0)
    )
    stack = []
    output = []
    decisions = []
    for index, item in enumerate(pikepdf.parse_content_stream(page)):
        if not hasattr(item, "operator"):
            output.append(item)
            continue
        op = str(item.operator)
        args = item.operands
        if op == "q":
            stack.append(copy.copy(state))
        elif op == "Q":
            if stack:
                state = stack.pop()
        elif op == "Tf":
            state["font"] = str(args[0])
            state["size"] = float(args[1])
        elif op in ("Tc", "Tw", "Tz", "Tr"):
            state[op] = float(args[0])
        elif op == "cm":
            state["ctm"] = multiply(state["ctm"], tuple(map(float, args)))
        elif op == "Tm":
            state["tm"] = tuple(map(float, args))
        elif op == "BT":
            state["tm"] = (1, 0, 0, 1, 0, 0)
        font = fonts.get(state["font"]) if state["font"] else None
        metrics = width_table(font) if font is not None else None
        if op != "TJ" or metrics is None or state["size"] <= 0 or state["Tz"] <= 0 or state["Tr"] != 0:
            output.append(item)
            continue
        values = list(args[0])
        widths, default, step = metrics
        if not any(not isinstance(v, pikepdf.String) and abs(float(v)) > 0.001 for v in values):
            output.append(item)
            continue
        positions = []
        natural = []
        payload = b""
        cursor = 0.0
        base = 0.0
        valid = True
        for value in values:
            if not isinstance(value, pikepdf.String):
                cursor -= float(value) * state["size"] / 1000
                continue
            raw = bytes(value)
            if len(raw) % step:
                valid = False
                break
            payload += raw
            for k in range(0, len(raw), step):
                code = int.from_bytes(raw[k : k + step], "big")
                w = widths.get(code, default)
                if w is None:
                    valid = False
                    break
                positions.append(cursor)
                natural.append(base)
                advance = (
                    w * state["size"] / 1000 + state["Tc"] + (state["Tw"] if step == 1 and code == 32 else 0)
                )
                cursor += advance
                base += advance
        transform = multiply(state["ctm"], state["tm"])
        physical = (
            math.hypot(transform[0], transform[1]) * state["Tz"] / 100 * float(page.get("/UserUnit", 1))
        )
        if not valid or len(positions) < 3 or physical <= 0 or abs(positions[0]) > 1e-8:
            output.append(item)
            continue
        fit = fit_tracking(positions, natural, tolerance / physical)
        if not fit["accepted"]:
            decisions.append(
                dict(
                    operator=index,
                    strategy="original",
                    reason="tracking fit exceeds displacement budget",
                    maximum_error_pt=fit["maximum_error"] * physical,
                )
            )
            output.append(item)
            continue
        tracking = fit["tracking"]
        # Restore the exact text cursor after the show. Subsequent Tj remains aligned.
        optimized_end = base + len(positions) * tracking
        correction = (optimized_end - cursor) * 1000 / state["size"]
        output.extend([instruction("Tc", state["Tc"] + tracking), instruction("Tj", pikepdf.String(payload))])
        if abs(correction) > 1e-8:
            output.append(instruction("TJ", pikepdf.Array([correction])))
        output.append(instruction("Tc", state["Tc"]))
        decisions.append(
            dict(
                operator=index,
                strategy="tracking_based",
                glyph_count=len(positions),
                tracking_pt=tracking * physical,
                maximum_error_pt=fit["maximum_error"] * physical,
                font=str(font.get("/BaseFont", "")),
            )
        )
    return pikepdf.unparse_content_stream(output), decisions


def optimize_pdf(data, config):
    report = dict(
        backend="in-process local stream rewrite",
        compatibility_profile="Illustrator 30.0.0 / Windows; empirical scope only",
        pages=[],
        external_applications_invoked=False,
    )
    from dataclasses import asdict
    from .glyph_parser import parse_glyphs
    from .rich_text import reconstruct

    glyphs = parse_glyphs(data)
    objects = reconstruct(glyphs)
    report["logical_text_objects"] = [dict(asdict(obj), text=obj.text) for obj in objects]
    report["source_attribution"] = dict(
        total=len(glyphs), exact=sum(g.provenance_confidence == 1 for g in glyphs)
    )
    report["logical_groups_are_predictions"] = True
    current = data
    selected = config.pages
    with pikepdf.open(io.BytesIO(data)) as pdf:
        total = len(pdf.pages)
    for pi in selected if selected is not None else range(total):
        with pikepdf.open(io.BytesIO(current)) as pdf:
            stream, decisions = optimize_stream(
                pdf.pages[pi], (0.0 if config.text_strategy == "strict" else config.max_glyph_displacement_pt)
            )
            if not any(d["strategy"] == "tracking_based" for d in decisions):
                report["pages"].append(dict(page=pi, status="preserved", decisions=decisions))
                continue
            pdf.pages[pi].Contents = pdf.make_stream(stream)
            for owner in (pdf.Root, pdf.pages[pi].obj):
                if "/Illustrator" in owner.get("/PieceInfo", {}):
                    del owner.PieceInfo.Illustrator
            buffer = io.BytesIO()
            pdf.save(buffer)
            candidate = buffer.getvalue()
        # Use actual glyph correspondence and local image differences, not operator counts.
        from .glyph_parser import parse_glyphs
        from .validation import match_glyphs

        before = [g for g in parse_glyphs(current) if g.page == pi]
        after = [g for g in parse_glyphs(candidate) if g.page == pi]
        correspondence = match_glyphs(before, after, max_distance=config.max_glyph_displacement_pt + 0.001)
        checks = []
        local_checks = []
        for dpi in config.validation_dpis:
            a = render_pdf(current, pi, dpi)
            b = render_pdf(candidate, pi, dpi)
            checks.append(dict(dpi=dpi, **compare_images(a, b)))
            # Each glyph neighborhood, including overlapping neighboring glyphs.
            for g in before:
                x0, y0, x1, y1 = g.bbox
                s = dpi / 72
                box = (
                    max(0, int((x0 - 1) * s)),
                    max(0, int((y0 - 1) * s)),
                    min(a.width, int((x1 + 1) * s) + 1),
                    min(a.height, int((y1 + 1) * s) + 1),
                )
                if box[2] > box[0] and box[3] > box[1]:
                    local_checks.append(
                        dict(dpi=dpi, glyph_id=g.id, **compare_images(a.crop(box), b.crop(box)))
                    )
        accepted = (
            correspondence["complete"]
            and all(c["ssim"] >= config.min_ssim for c in checks)
            and all(c["ssim"] >= 0.98 for c in local_checks)
        )
        report["pages"].append(
            dict(
                page=pi,
                status="accepted" if accepted else "rolled_back",
                decisions=decisions,
                correspondence=correspondence,
                visual=checks,
                minimum_local_ssim=min((c["ssim"] for c in local_checks), default=1.0),
                local_threshold=0.98,
            )
        )
        if accepted:
            current = candidate
    return current, report
