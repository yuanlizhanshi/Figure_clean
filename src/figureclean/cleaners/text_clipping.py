"""Release rectangular masks scoped exclusively to text, never shared plot masks."""


def propose(analysis, pagebox, config):
    edits = {}
    for clip in analysis.clips:
        if not clip.rectangle or clip.state.complex:
            continue
        affected = [record for record in analysis.records if clip.index in record.active_clips]
        if affected and all(record.kind == "text" and not record.state.complex for record in affected):
            edits[clip.index] = (
                None,
                "Release text-only rectangular clip so full glyphs remain visible when resizing; intentional text visibility change",
            )
    return edits
