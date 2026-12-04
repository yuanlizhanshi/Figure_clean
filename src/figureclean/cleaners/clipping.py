from ..parsers.graphics_state import contains


def propose(analysis, pagebox, config):
    changes = {}
    by_id = {c.index: c for c in analysis.clips}
    affected_by_clip = {}
    for record in analysis.records:
        for clip_id in record.active_clips:
            affected_by_clip.setdefault(clip_id, []).append(record)
    for clip in analysis.clips:
        if clip.state.complex or not clip.rectangle:
            continue
        # A containing clip adds no restriction to an already active smaller rectangle.
        redundant = any(
            by_id[c].rectangle and contains(clip.bbox, by_id[c].bbox) for c in clip.active_clips if c in by_id
        )
        affected = affected_by_clip.get(clip.index, [])
        if redundant or all(not r.state.complex and contains(clip.bbox, r.bbox) for r in affected):
            changes[clip.index] = (
                None,
                "Rectangular clip contains every conservative paint bound"
                if not redundant
                else "Redundant nested rectangular clip",
            )
    return changes
