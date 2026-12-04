"""Constrained glyph chains. Font/style changes do not themselves break text."""

from dataclasses import dataclass
import math


@dataclass
class RichTextRun:
    text: str
    font_name: str
    font_size: float
    baseline_shift: float
    fill: tuple


@dataclass
class RichTextObject:
    runs: list
    glyph_ids: list
    anchor: tuple
    rotation: float
    confidence: float

    @property
    def text(self):
        return "".join(r.text for r in self.runs)


def reconstruct(glyphs):
    groups = []
    remaining = set(range(len(glyphs)))
    # Seed by baseline-size: attach smaller scripts to base, not vice versa.
    order = sorted(remaining, key=lambda i: (glyphs[i].page, -glyphs[i].font_size, glyphs[i].origin))
    for seed in order:
        if seed not in remaining:
            continue
        base = glyphs[seed]
        dx, dy = base.direction
        size = base.font_size

        def coordinates(g):
            vx, vy = g.origin[0] - base.origin[0], g.origin[1] - base.origin[1]
            return vx * dx + vy * dy, vx * dy - vy * dx

        pool = []
        for i in remaining:
            g = glyphs[i]
            along, rise = coordinates(g)
            if (
                g.page != base.page
                or g.direction != base.direction
                or g.fill != base.fill
                or g.opacity != base.opacity
            ):
                continue
            if g.clip_context != base.clip_context:
                continue
            ordinary = abs(g.font_size - size) < 0.02 * size and abs(rise) < 0.08 * size
            script = 0.4 * size <= g.font_size <= 0.9 * size and 0.12 * size < abs(rise) < 0.8 * size
            if ordinary or script:
                pool.append((along, i, rise, script))
        pool.sort()
        index = next(j for j, item in enumerate(pool) if item[1] == seed)

        def connected(left, right):
            g = glyphs[left[1]]
            h = glyphs[right[1]]
            # Do not chain across distant paint operations or a large word gap.
            if abs(g.draw_order - h.draw_order) > 4:
                return False
            advance = g.advance_width
            if advance is None:
                advance = abs((g.bbox[2] - g.bbox[0]) * dx) + abs((g.bbox[3] - g.bbox[1]) * dy)
            gap = right[0] - left[0] - advance
            if not -0.15 * size <= gap <= 0.4 * size:
                return False
            if right[3] and left[3] and abs(right[2] - left[2]) > 0.05 * size:
                return False
            return True

        lo = hi = index
        while lo > 0 and connected(pool[lo - 1], pool[lo]):
            lo -= 1
        while hi + 1 < len(pool) and connected(pool[hi], pool[hi + 1]):
            hi += 1
        selected = pool[lo : hi + 1]
        # Avoid treating a separate small label before a baseline as a script.
        while selected and selected[0][3]:
            selected = selected[1:]
        if not selected:
            selected = [pool[index]]
        runs = []
        ids = []
        for _, i, rise, _ in selected:
            g = glyphs[i]
            remaining.remove(i)
            ids.append(g.id)
            style = (g.font_name, round(g.font_size, 4), round(rise, 3), g.fill)
            if (
                runs
                and (
                    runs[-1].font_name,
                    round(runs[-1].font_size, 4),
                    round(runs[-1].baseline_shift, 3),
                    runs[-1].fill,
                )
                == style
            ):
                runs[-1].text += g.unicode_text
            else:
                runs.append(RichTextRun(g.unicode_text, g.font_name, g.font_size, rise, g.fill))
        groups.append(
            RichTextObject(
                runs,
                ids,
                glyphs[selected[0][1]].origin,
                math.degrees(math.atan2(dy, dx)),
                min(glyphs[i].provenance_confidence for _, i, _, _ in selected),
            )
        )
    return groups
