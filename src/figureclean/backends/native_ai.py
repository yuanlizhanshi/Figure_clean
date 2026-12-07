"""Conservative SI logical-group to original content-order glyph correspondence.

SI supplies text membership and order. A separate bounded repair joins adjacent
log/base/FC tokens only when original glyph provenance and script geometry agree.
Repeated strings use SVG spatial anchors. Unsupported noncontiguous sequences
are reported, never destructively guessed.
"""

import json
from pathlib import Path
import math
import re
from dataclasses import replace
from lxml import etree
from ..text.native_models import RichTextObject, RichTextRun


def restore_log_fc_tokens(objects, source_glyphs):
    """Repair contiguous log/base/FC source tokens before typography clamps scripts.

    This bounded mathematical-token repair does not cluster unrelated labels.
    Require contiguous source membership, common direction/style/clip, a smaller
    lowered base, and adjacent glyph geometry. Ambiguous matches remain intact.
    """
    order = {g.id: i for i, g in enumerate(source_glyphs)}
    ordered = sorted(objects, key=lambda obj: order[obj.glyphs[0].id])
    removed, replacements, repairs = set(), {}, []
    for head, base, tail in zip(ordered, ordered[1:], ordered[2:]):
        if head.text != "log" or not re.fullmatch(r"[0-9]+", base.text) or tail.text != "FC":
            continue
        group = head.glyphs + base.glyphs + tail.glyphs
        indices = [order[g.id] for g in group]
        if indices != list(range(indices[0], indices[0] + len(indices))):
            continue
        first = group[0]
        dx, dy = first.direction
        size = first.font_size
        if any(
            g.clip_context != first.clip_context
            or g.font_name != first.font_name
            or g.fill != first.fill
            or g.opacity != first.opacity
            or math.dist(g.direction, first.direction) > 0.001
            for g in group
        ):
            continue
        shifts = [(g.origin[0] - first.origin[0]) * dy - (g.origin[1] - first.origin[1]) * dx for g in group]
        if any(abs(g.font_size / size - 1) > 0.02 for g in head.glyphs + tail.glyphs):
            continue
        if any(abs(v) > 0.05 * size for v in shifts[: len(head.glyphs)] + shifts[-len(tail.glyphs) :]):
            continue
        if any(
            not (0.45 <= g.font_size / size <= 0.85 and -0.5 * size <= shift <= -0.05 * size)
            for g, shift in zip(base.glyphs, shifts[len(head.glyphs) :])
        ):
            continue
        gaps = [
            (b.origin[0] - a.origin[0]) * dx + (b.origin[1] - a.origin[1]) * dy - (a.advance_width or 0)
            for a, b in zip(group, group[1:])
        ]
        if any(gap < -0.25 * size or gap > 0.6 * size for gap in gaps):
            continue
        replacements[head.id] = replace(
            head,
            text="".join(g.unicode_text for g in group),
            glyphs=group,
            runs=[
                RichTextRun(g.unicode_text, g.font_name, g.font_size, shift, g.fill)
                for g, shift in zip(group, shifts)
            ],
            glyph_positions=[g.origin for g in group],
            source_glyph_ids=[g.id for g in group],
        )
        removed.update((base.id, tail.id))
        repairs.append(dict(id=head.id, members=[head.id, base.id, tail.id], kind="contiguous_log_base_FC"))
    return [replacements.get(obj.id, obj) for obj in objects if obj.id not in removed], repairs


def _source_span_is_local(group):
    """Reject accidental string matches spanning distant source text objects."""
    for previous, current in zip(group, group[1:]):
        size = max(previous.font_size, current.font_size)
        if math.dist(previous.origin, current.origin) > max(
            3 * size, (previous.advance_width or 0) + 2 * size
        ):
            return False
    return True


def _anchor_distance(anchor, group, alignment):
    """Compare the complete source span with SI's declared text anchor."""
    first, last = group[0], group[-1]
    dx, dy = first.direction
    advance = last.advance_width
    if advance is None:
        advance = abs(dx) * (last.bbox[2] - last.bbox[0]) + abs(dy) * (last.bbox[3] - last.bbox[1])
    length = (last.origin[0] - first.origin[0]) * dx + (last.origin[1] - first.origin[1]) * dy + advance
    fraction = {"middle": 0.5, "end": 1}.get(alignment, 0)
    expected = (first.origin[0] + length * fraction * dx, first.origin[1] + length * fraction * dy)
    return math.dist(anchor, expected)


def _position_group(characters, glyphs, used):
    """Map SI membership using its parser coordinates, without regrouping text."""
    group, claimed = [], set(used)
    for character in characters:
        # SI may reflow fallback font metrics or normalize script baselines.
        # These positions select membership only; emitted positions remain PDF originals.
        origin = character["points_pt"][0]
        candidates = sorted(
            (
                (math.dist(origin, glyph.origin), glyph)
                for glyph in glyphs
                if glyph.id not in claimed and glyph.unicode_text == character["text"]
            ),
            key=lambda item: item[0],
        )
        # An inferred SI space is not a source glyph. Missing visible characters
        # or ambiguous coincident glyphs must remain a hard mapping failure.
        if not candidates or candidates[0][0] > candidates[0][1].font_size * 0.5:
            if character["text"].isspace():
                continue
            return None
        if len(candidates) > 1 and candidates[1][0] - candidates[0][0] < 0.05:
            return None
        glyph = candidates[0][1]
        group.append(glyph)
        claimed.add(glyph.id)
    return group or None


def match_logical_svg(svg, glyphs):
    root = etree.parse(str(svg))
    sidecar = Path(str(svg) + ".positions.json")
    positions = json.loads(sidecar.read_text()) if sidecar.is_file() else {}
    sequence = "".join(g.unicode_text for g in glyphs)
    used, objects, failures = set(), [], []
    for element in sorted(root.xpath('//*[local-name()="text"]'), key=lambda e: -len("".join(e.itertext()))):
        text = "".join(element.itertext())
        ident = element.get("id")
        style = dict(part.split(":", 1) for part in element.get("style", "").split(";") if ":" in part)
        alignment = style.get("text-anchor", element.get("text-anchor", "start")).strip()
        first_text = next((node for node in element.iter() if node.text), element)
        chain, node = [], first_text
        while node is not element:
            chain.append(node)
            node = node.getparent()
        for node in reversed(chain):
            inherited = dict(part.split(":", 1) for part in node.get("style", "").split(";") if ":" in part)
            alignment = inherited.get("text-anchor", node.get("text-anchor", alignment)).strip()
        # SI flattened transforms express CSS pixels; original PDF units are points.
        matrix = re.search(r"matrix\(([^)]+)\)", element.get("transform", ""))
        if matrix is None:
            failures.append(dict(id=ident, text=text, reason="unsupported SI transform"))
            continue
        a, b, c, d, e, f = map(float, re.split(r"[ ,]+", matrix[1].strip()))
        x, y = float(element.get("x", "0").split()[0]), float(element.get("y", "0").split()[0])
        anchor = ((a * x + c * y + e) * 0.75, (b * x + d * y + f) * 0.75)
        candidates = []
        start = 0
        while text and (start := sequence.find(text, start)) >= 0:
            group = glyphs[start : start + len(text)]
            if not any(g.id in used for g in group) and _source_span_is_local(group):
                distance = _anchor_distance(anchor, group, alignment)
                candidates.append((distance, group))
            start += 1
        if not candidates and any(ch.isspace() for ch in text):
            # SI may insert inferred word spaces inside a rich-text expression.
            # Recover only an existing contiguous source span; never create or
            # discard original glyphs, change non-whitespace characters or regroup.
            indices = [i for i, ch in enumerate(sequence) if not ch.isspace()]
            compact = "".join(sequence[i] for i in indices)
            needle = "".join(ch for ch in text if not ch.isspace())
            start = 0
            while needle and (start := compact.find(needle, start)) >= 0:
                group = glyphs[indices[start] : indices[start + len(needle) - 1] + 1]
                if not any(g.id in used for g in group) and _source_span_is_local(group):
                    distance = _anchor_distance(anchor, group, alignment)
                    candidates.append((distance, group))
                start += 1
        if not candidates and ident in positions:
            mapped = _position_group(positions[ident], glyphs, used)
            if mapped is not None:
                candidates.append((0.0, mapped))
        candidates.sort(key=lambda v: v[0])
        if (
            not candidates
            or candidates[0][0] > max(12, len(text) * 2)
            or (len(candidates) > 1 and candidates[1][0] - candidates[0][0] < 1)
        ):
            failures.append(
                dict(id=ident, text=text, reason="missing or ambiguous spatial/source-order mapping")
            )
            continue
        group = candidates[0][1]
        text = "".join(g.unicode_text for g in group)
        first = group[0]
        dx, dy = first.direction
        if any(abs(g.direction[0] - dx) + abs(g.direction[1] - dy) > 0.001 for g in group):
            failures.append(dict(id=ident, text=text, reason="inconsistent direction"))
            continue
        runs = []
        for g in group:
            shift = (g.origin[0] - first.origin[0]) * dy - (g.origin[1] - first.origin[1]) * dx
            runs.append(RichTextRun(g.unicode_text, g.font_name, g.font_size, shift, g.fill))
        objects.append(
            RichTextObject(
                ident,
                text,
                runs,
                first.origin,
                -math.degrees(math.atan2(dy, dx)),
                [g.origin for g in group],
                [g.id for g in group],
                [],
                first.clip_context,
                first.draw_order,
                1.0,
                group,
            )
        )
        used.update(g.id for g in group)
    # SI omits standalone space-only elements. Preserve source spaces at an
    # existing logical object's boundary without merging any SI text groups.
    owners = {g.id: obj for obj in objects for g in obj.glyphs}
    for index, glyph in enumerate(glyphs):
        if glyph.id in used or glyph.unicode_text != " " or index == 0:
            continue
        previous = glyphs[index - 1]
        obj = owners.get(previous.id)
        if obj is None or obj.glyphs[-1].id != previous.id:
            continue
        dx, dy = previous.direction
        delta = (glyph.origin[0] - previous.origin[0], glyph.origin[1] - previous.origin[1])
        along = delta[0] * dx + delta[1] * dy
        across = abs(delta[0] * dy - delta[1] * dx)
        size = max(previous.font_size, glyph.font_size)
        if (
            glyph.direction != previous.direction
            or glyph.clip_context != previous.clip_context
            or not 0 <= along <= 2 * size
            or across > size * 0.25
        ):
            continue
        first = obj.glyphs[0]
        shift = (glyph.origin[0] - first.origin[0]) * dy - (glyph.origin[1] - first.origin[1]) * dx
        obj.glyphs.append(glyph)
        obj.source_glyph_ids.append(glyph.id)
        obj.glyph_positions.append(glyph.origin)
        obj.text += glyph.unicode_text
        obj.runs.append(RichTextRun(" ", glyph.font_name, glyph.font_size, shift, glyph.fill))
        owners[glyph.id] = obj
        used.add(glyph.id)
    # A space following a raised script may instead belong to the next baseline
    # fragment. Prepend only when that immediate source neighbour is compatible.
    for index in range(len(glyphs) - 2, -1, -1):
        glyph, following = glyphs[index : index + 2]
        if glyph.id in used or glyph.unicode_text != " ":
            continue
        obj = owners.get(following.id)
        if obj is None or obj.glyphs[0].id != following.id:
            continue
        dx, dy = following.direction
        delta = (following.origin[0] - glyph.origin[0], following.origin[1] - glyph.origin[1])
        size = max(glyph.font_size, following.font_size)
        if (
            glyph.direction != following.direction
            or glyph.clip_context != following.clip_context
            or not 0 <= delta[0] * dx + delta[1] * dy <= 2 * size
            or abs(delta[0] * dy - delta[1] * dx) > size * 0.25
        ):
            continue
        shift = delta[0] * dy - delta[1] * dx
        for run in obj.runs:
            run.baseline_shift += shift
        obj.runs.insert(0, RichTextRun(" ", glyph.font_name, glyph.font_size, 0, glyph.fill))
        obj.glyphs.insert(0, glyph)
        obj.source_glyph_ids.insert(0, glyph.id)
        obj.glyph_positions.insert(0, glyph.origin)
        obj.anchor = glyph.origin
        obj.text = " " + obj.text
        owners[glyph.id] = obj
        used.add(glyph.id)
    return objects, failures
