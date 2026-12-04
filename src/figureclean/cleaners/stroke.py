def propose(analysis, pagebox, config):
    changes = {}
    for r in analysis.records:
        if r.kind == "path" and not r.state.complex and r.state.stroke_opacity == 0:
            replacement = {"S": "n", "s": "n", "B": "f", "B*": "f*", "b": "f", "b*": "f*"}.get(r.operator)
            if replacement:
                changes[r.index] = (replacement, "Zero-opacity stroke removed; fill and path retained")
    return changes
