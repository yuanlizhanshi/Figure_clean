import json
from dataclasses import asdict


def propose(analysis, pagebox, config):
    changes, previous = {}, None
    for r in analysis.records:
        # Coincident fills can strengthen antialiased edges; rule-level pixels decide acceptance.
        eligible = (
            r.kind == "path" and not r.state.complex and r.state.fill_opacity == r.state.stroke_opacity == 1
        )
        fingerprint = (
            json.dumps([r.commands, r.operator, asdict(r.state)], sort_keys=True) if eligible else None
        )
        if fingerprint is not None and fingerprint == previous:
            changes[r.index] = ("n", "Consecutive identical opaque paint, same graphics and clip state")
        previous = fingerprint
    return changes
