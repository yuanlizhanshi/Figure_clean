from ..parsers.graphics_state import contains


WHITE = {(1.0,), (1.0, 1.0, 1.0), (0.0, 0.0, 0.0, 0.0)}


def overlaps(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) + 1e-6 and min(a[3], b[3]) > max(a[1], b[1]) + 1e-6


def propose(analysis, pagebox, config):
    changes, previous = {}, []
    clips = {r.index: r for r in analysis.clips}
    page_area = (pagebox[2] - pagebox[0]) * (pagebox[3] - pagebox[1])
    for r in analysis.records:
        s = r.state
        box = r.geometry_bbox or r.bbox
        candidate = (
            r.kind == "path"
            and not s.complex
            and s.fill in WHITE
            and s.fill_opacity == 1
            and r.rectangle
            and r.operator in {"f", "F", "f*", "B", "B*", "b", "b*"}
        )
        if candidate:
            full_page = contains(box, pagebox)
            panel = (box[2] - box[0]) * (box[3] - box[1]) >= page_area * 0.01 and any(
                clips[c].rectangle and all(abs(a - b) < 0.01 for a, b in zip(box, clips[c].bbox))
                for c in r.active_clips
                if c in clips
            )
            blocked = False
            for prior in previous:
                bounds = [prior.bbox] if prior.bbox else analysis.unknown_paint_bounds
                if bounds is None:
                    blocked = True
                    break
                for bound in bounds:
                    clipped = list(bound)
                    for cid in prior.active_clips:
                        cb = clips[cid].bbox
                        if cb:
                            clipped = [
                                max(clipped[0], cb[0]),
                                max(clipped[1], cb[1]),
                                min(clipped[2], cb[2]),
                                min(clipped[3], cb[3]),
                            ]
                    if overlaps(clipped, box):
                        blocked = True
                        break
                if blocked:
                    break
            if (full_page or panel) and not blocked:
                border = r.operator in {"B", "B*", "b", "b*"} and s.stroke not in WHITE
                changes[r.index] = (
                    "s" if border else "n",
                    "Opaque white page/panel rectangle with no earlier paint underneath; preserve colored border",
                )
                if not border:
                    continue
        previous.append(r)
    return changes
