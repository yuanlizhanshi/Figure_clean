"""Conservative SI logical-group to original content-order glyph correspondence.

SI supplies text membership and order. A unified continuity pass joins fragments
only when original glyph provenance, baseline and boundary evidence agree.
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


def restore_text_continuity(objects, source_glyphs):
    """Repair SI fragment boundaries from source continuity and geometric evidence.

    This is a conservative post-pass over existing logical groups, not a new
    parser or a nearest-neighbour text clusterer. No glyphs or spaces are added.
    """
    from statistics import median

    order = {g.id: i for i, g in enumerate(source_glyphs)}
    ordered = sorted(objects, key=lambda obj: order[obj.glyphs[0].id])
    replacements, removed, repairs = {}, set(), []
    operators = set("=<>≤≥±+−−*/×÷:,;")
    opening, closing = set("([{“"), set(")]}”")

    def evidence(left, right):
        group = left.glyphs + right.glyphs
        indices = [order[g.id] for g in group]
        if indices != list(range(indices[0], indices[0] + len(indices))):
            return None
        first = group[0]
        dx, dy = first.direction
        if any(
            g.page != first.page
            or g.clip_context != first.clip_context
            or g.fill != first.fill
            or g.opacity != first.opacity
            or g.resource_scope != first.resource_scope
            or math.dist(g.direction, first.direction) > 0.001
            for g in group
        ):
            return None
        a, b = left.glyphs[-1], right.glyphs[0]
        if abs(b.draw_order - a.draw_order) > 1:
            return None
        if a.advance_width is None:
            return None
        size = max(
            (g.font_size for g in group if g.unicode_text not in opening | closing),
            default=max(g.font_size for g in group),
        )
        if size <= 0:
            return None
        along = (b.origin[0] - a.origin[0]) * dx + (b.origin[1] - a.origin[1]) * dy
        gap = along - a.advance_width
        if along < 0 or not -0.35 * size <= gap <= 0.6 * size:
            return None
        for previous, following in zip(group, group[1:]):
            if previous.advance_width is None:
                return None
            advance = (following.origin[0] - previous.origin[0]) * dx + (
                following.origin[1] - previous.origin[1]
            ) * dy
            if advance < 0 or not -0.35 * size <= advance - previous.advance_width <= 0.6 * size:
                return None
        # A common body baseline is required even when the first run is a script.
        body = [g for g in group if 0.9 <= g.font_size / size <= 1.1]
        baseline = median(g.origin[0] * dy - g.origin[1] * dx for g in body)
        for g in group:
            shift = g.origin[0] * dy - g.origin[1] * dx - baseline
            ratio = g.font_size / size
            if not 0.45 <= ratio <= 1.6 or abs(shift) > 0.6 * size:
                return None
            if ratio >= 0.9 and abs(shift) > 0.12 * size:
                return None
        boundary_shift = abs((b.origin[0] - a.origin[0]) * dy - (b.origin[1] - a.origin[1]) * dx)
        script = min(a.font_size, b.font_size) / size <= 0.85 and 0.05 * size <= boundary_shift <= 0.6 * size
        left_text, right_text = left.text.rstrip(), right.text.lstrip()
        if not left_text or not right_text:
            return None
        punctuation = left_text[-1] in opening | operators or right_text[0] in closing | operators
        explicit_space = left.text[-1].isspace() or right.text[0].isspace()

        def numeric(text):
            return any(ch.isdigit() for ch in text) and all(
                ch.isdigit() or ch in "+−-⁺⁻₊₋.,·eE× " for ch in text
            )

        if not script and numeric(left_text) and numeric(right_text):
            return None
        # Same-baseline standalone numbers are independent ticks unless a real
        # operator or explicit word-space demonstrates expression membership.
        if (
            not script
            and not punctuation
            and not explicit_space
            and (numeric(left_text) or numeric(right_text))
        ):
            return None
        shared_run = a.draw_order == b.draw_order and a.source_stream_id == b.source_stream_id
        style_change = a.font_name != b.font_name
        if script:
            kind = "script_transition"
        elif punctuation:
            kind = "punctuation_continuity"
        elif explicit_space and gap <= 0.15 * size:
            kind = "source_word_space"
        elif shared_run and gap <= 0.12 * size:
            kind = "source_run_continuity"
        elif style_change and gap <= 0.12 * size:
            kind = "font_run_transition"
        else:
            return None
        return dict(kind=kind, gap_pt=gap, baseline_delta_pt=boundary_shift)

    for index, head in enumerate(ordered):
        if head.id in removed:
            continue
        current = head
        members, edges = [head.id], []
        for next_index in range(index + 1, len(ordered)):
            right = ordered[next_index]
            if len(members) >= 32 or len(current.glyphs) + len(right.glyphs) > 1024:
                break
            edge = evidence(current, right)
            if edge is None:
                break
            group = current.glyphs + right.glyphs
            first = group[0]
            dx, dy = first.direction
            shifts = [
                (g.origin[0] - first.origin[0]) * dy - (g.origin[1] - first.origin[1]) * dx for g in group
            ]
            current = replace(
                current,
                text="".join(g.unicode_text for g in group),
                glyphs=group,
                runs=[
                    RichTextRun(g.unicode_text, g.font_name, g.font_size, shift, g.fill)
                    for g, shift in zip(group, shifts)
                ],
                glyph_positions=[g.origin for g in group],
                source_glyph_ids=[g.id for g in group],
                source_frame_ids=list(dict.fromkeys(current.source_frame_ids + right.source_frame_ids)),
            )
            removed.add(right.id)
            members.append(right.id)
            edges.append(edge)
        if edges:
            replacements[head.id] = current
            repairs.append(dict(id=head.id, members=members, kind="source_text_continuity", evidence=edges))
    return [replacements.get(obj.id, obj) for obj in objects if obj.id not in removed], repairs


def restore_log_fc_tokens(objects, source_glyphs):
    """Compatibility alias for the unified continuity repair."""
    return restore_text_continuity(objects, source_glyphs)


def restore_log_expression_tokens(objects, source_glyphs):
    """Compatibility alias for the unified continuity repair."""
    return restore_text_continuity(objects, source_glyphs)


def restore_statistical_tokens(objects, source_glyphs):
    """Compatibility alias for the unified continuity repair."""
    return restore_text_continuity(objects, source_glyphs)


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


def _baseline_candidates(text, glyphs, used, anchor, alignment):
    """Match a complete SI string on a source baseline across separate scripts.

    SI may remove script runs and reflow the remaining body. A complete exact
    character sequence plus source baseline is stronger evidence than enlarging
    each character's nearest-neighbour radius to follow cumulative drift.
    """
    needle = "".join(c for c in text if not c.isspace())
    if len(needle) < 2:
        return []
    candidates, seen = [], set()
    for first in glyphs:
        if first.id in used or first.unicode_text != needle[0]:
            continue
        dx, dy = first.direction
        line = [
            g
            for g in glyphs
            if g.id not in used
            and abs(g.direction[0] - dx) + abs(g.direction[1] - dy) < 0.001
            and abs((g.origin[0] - first.origin[0]) * dy - (g.origin[1] - first.origin[1]) * dx)
            < 0.15 * min(g.font_size, first.font_size)
        ]
        compact = [g for g in line if not g.unicode_text.isspace()]
        sequence = "".join(g.unicode_text for g in compact)
        start = 0
        while (start := sequence.find(needle, start)) >= 0:
            group = compact[start : start + len(needle)]
            # Keep actual source spaces between matched members of this baseline.
            left, right = line.index(group[0]), line.index(group[-1])
            group = line[left : right + 1]
            key = tuple(g.id for g in group)
            if key not in seen and _source_span_is_local(group):
                seen.add(key)
                candidates.append((_anchor_distance(anchor, group, alignment), group))
            start += 1
    return candidates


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
        if not candidates or candidates[0][0] > max(2.0, candidates[0][1].font_size):
            if character["text"].isspace():
                continue
            return None
        if len(candidates) > 1 and candidates[1][0] - candidates[0][0] < 0.05:
            return None
        glyph = candidates[0][1]
        group.append(glyph)
        claimed.add(glyph.id)
    return group or None


def _span_groups(element, characters, glyphs, used):
    """Recover exact source runs using SI span boundaries and bounded geometry.

    Whole-run matching avoids greedy repeated-character swaps after SI reflow.
    Comparable-size runs on distinct baselines are not inferred to be scripts.
    """
    chunks = [text for text in element.itertext() if text]
    if len(chunks) < 2 or "".join(c["text"] for c in characters) != "".join(chunks):
        return None
    claimed, mapped, offset = set(used), [], 0
    for chunk in chunks:
        points = characters[offset : offset + len(chunk)]
        offset += len(chunk)
        choices = []
        for start in range(len(glyphs) - len(chunk) + 1):
            group = glyphs[start : start + len(chunk)]
            if "".join(g.unicode_text for g in group) != chunk:
                continue
            if any(g.id in claimed for g in group) or not _source_span_is_local(group):
                continue
            distances = [math.dist(c["points_pt"][0], g.origin) for c, g in zip(points, group)]
            if any(d > max(2, 1.25 * g.font_size) for d, g in zip(distances, group)):
                continue
            choices.append((sum(distances) / len(distances), group))
        choices.sort(key=lambda item: item[0])
        if not choices or (len(choices) > 1 and choices[1][0] - choices[0][0] < 1):
            return None
        group = choices[0][1]
        claimed.update(g.id for g in group)
        mapped.append(group)
    result = [mapped[0]]
    for group in mapped[1:]:
        a, b = result[-1][-1], group[0]
        dx, dy = a.direction
        shift = abs((b.origin[0] - a.origin[0]) * dy - (b.origin[1] - a.origin[1]) * dx)
        size = max(a.font_size, b.font_size)
        if (
            min(a.font_size, b.font_size) / size >= 0.8
            and shift > 0.45 * size
            and (a.fill != b.fill or min(a.font_size, b.font_size) / size >= 0.9)
        ):
            result.append(group)
        else:
            result[-1].extend(group)
    return result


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
            candidates.extend(_baseline_candidates(text, glyphs, used, anchor, alignment))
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
            recovered = _span_groups(element, positions.get(ident, []), glyphs, used)
            if recovered is None:
                failures.append(
                    dict(id=ident, text=text, reason="missing or ambiguous spatial/source-order mapping")
                )
                continue
        else:
            recovered = [candidates[0][1]]
        for part, group in enumerate(recovered):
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
                    ident if len(recovered) == 1 else f"{ident}-source-{part}",
                    text,
                    runs,
                    first.origin,
                    -math.degrees(math.atan2(dy, dx)),
                    [g.origin for g in group],
                    [g.id for g in group],
                    [ident] if len(recovered) > 1 else [],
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
