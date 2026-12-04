def propose(analysis, pagebox, config):
    changes = {}
    for r in analysis.records:
        if r.kind != "path" or r.state.complex:
            continue
        fill = r.operator not in {"S", "s"}
        stroke = r.operator not in {"f", "F", "f*"}
        if (not fill or r.state.fill_opacity == 0) and (not stroke or r.state.stroke_opacity == 0):
            changes[r.index] = ("n", "All painting components have zero opacity")
    return changes
