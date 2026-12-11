"""Partition annotation candidate envelopes, retaining successful local transactions."""

import copy
import math
import time
from dataclasses import replace
from shapely.geometry import box
from .collision_graph import components


def optimize(records, *, density=None, protected=(), structural=(), config=None, reference_aware=True):
    from ..annotations import optimize_annotations, overlap_report, leader_shape

    started = time.monotonic()
    envelopes = {}
    for r in records:
        b = r["bbox"]
        reach = max(config.distance_multipliers) * max(1, b[3] - b[1])
        movable = r.get("target") is not None and not r.get("locked") and r["id"] not in config.locked
        reach = reach if movable else 0
        env = [b[0] - reach, b[1] - reach, b[2] + reach, b[3] + reach]
        # Leader crossings can couple spatially separated labels.
        line = leader_shape(r, b)
        if line is not None:
            lb = line.bounds
            env = [min(env[0], lb[0]), min(env[1], lb[1]), max(env[2], lb[2]), max(env[3], lb[3])]
        envelopes[r["id"]] = env
    groups = components(envelopes)
    by_id = {r["id"]: r for r in records}
    reports = []
    for group in groups:
        subset = [copy.deepcopy(by_id[i]) for i in group]
        # Bounded, deterministic repulsion supplies additional continuous candidates.
        for r in subset:
            r["candidate_shifts"] = []
            b = r["bbox"]
            h = max(1, b[3] - b[1])
            for other in subset:
                if other["id"] == r["id"]:
                    continue
                q = other["bbox"]
                if not box(*b).intersects(box(*q)):
                    continue
                choices = [
                    (q[0] - b[2] - 0.1, 0),
                    (q[2] - b[0] + 0.1, 0),
                    (0, q[1] - b[3] - 0.1),
                    (0, q[3] - b[1] + 0.1),
                ]
                delta = min(choices, key=lambda v: math.hypot(*v))
                if math.hypot(*delta) <= max(config.distance_multipliers) * h:
                    r["candidate_shifts"].append(delta)
        local_density = density
        parents = {r.get("parent_panel") for r in subset}
        if isinstance(density, dict):
            local_density = density.get(next(iter(parents))) if len(parents) == 1 else None
        local = optimize_annotations(
            subset,
            density=local_density,
            protected=protected,
            structural=structural,
            config=replace(config, componentwise=False),
            reference_aware=reference_aware,
        )
        local["component_ids"] = group
        reports.append(local)
    moves = {i: m for r in reports for i, m in r["moves"].items()}
    final = {i: b for r in reports for i, b in r["final_boxes"].items()}
    reference = {r["id"]: box(*r["reference_bbox"]) for r in records}
    before = overlap_report(reference, {r["id"]: box(*r["bbox"]) for r in records}, config.area_tolerance_pt2)
    after = overlap_report(reference, {i: box(*b) for i, b in final.items()}, config.area_tolerance_pt2)
    distances = [math.hypot(*v) for v in moves.values()]
    return dict(
        mode=config.mode,
        moves=moves,
        final_boxes=final,
        components=reports,
        active_ids=sorted({i for r in reports for i in r["active_ids"]}),
        before=before,
        after=after,
        before_excess_area_pt2=sum(c["excess_area_pt2"] for c in before),
        after_excess_area_pt2=sum(c["excess_area_pt2"] for c in after),
        remaining_new_or_worsened=sum(c["excess_area_pt2"] > config.area_tolerance_pt2 for c in after),
        overflow=[r["id"] for r in records if not box(*r["panel_bounds"]).covers(box(*final[r["id"]]))],
        labels_retained=len(final),
        label_count=len(records),
        max_displacement_pt=max(distances, default=0),
        mean_displacement_pt=sum(distances) / max(1, len(distances)),
        seconds=time.monotonic() - started,
        data_endpoint_error_pt=0.0,
        continuous_infeasibility_proven=False,
        solver=[s for r in reports for s in r["solver"]],
        budget_reason=None,
        component_budget_reasons=[r["budget_reason"] for r in reports if r["budget_reason"]],
    )
