"""Compare fixed anchors, upstream adjustText, global MILP and local MILP."""

import json
import copy
from pathlib import Path
import time
import importlib.metadata

import numpy as np
from shapely.geometry import box
from adjustText import iterate
from figureclean.annotations import AnnotationConfig, optimize_annotations, overlap_report, boundary_endpoint
from figureclean.annotation_adapter import (
    build_annotation_graph,
    raster_density,
    apply_annotation_layout,
    protected_marker_shapes,
)
from figureclean.scaling import normalize_scene, ScaleConfig, TypographyConfig, StrokeConfig
from figureclean.backends.proof_geometry import FontCatalog


def force_baseline(records):
    start = time.monotonic()
    movable = [r for r in records if not r["locked"]]
    fixed = [r for r in records if r["locked"]]
    # adjustText uses xmin,xmax,ymin,ymax in display coordinates.
    coords = np.array([[r["bbox"][i] for i in (0, 2, 1, 3)] for r in movable])
    original = coords.copy()
    target = np.array([r["target"] for r in movable])
    static = np.array([[r["bbox"][i] for i in (0, 2, 1, 3)] for r in fixed]).reshape(-1, 4)
    state = np.random.get_state()
    np.random.seed(42)
    try:
        for _ in range(200):
            coords, error = iterate(
                coords,
                target,
                static_coords=static,
                max_move=(2, 2),
                expand=(1.0, 1.0),
                force_pull=(0.01, 0.01),
            )
            if error == 0 or time.monotonic() - start > 5:
                break
    finally:
        np.random.set_state(state)
    moves = {r["id"]: [0.0, 0.0] for r in records}
    for i, r in enumerate(movable):
        moves[r["id"]] = [float(coords[i, 0] - original[i, 0]), float(coords[i, 2] - original[i, 2])]
    return moves, time.monotonic() - start


def score(records, moves):
    ref = {r["id"]: box(*r["reference_bbox"]) for r in records}
    observed = {r["id"]: box(*[v + moves[r["id"]][i % 2] for i, v in enumerate(r["bbox"])]) for r in records}
    conflicts = overlap_report(ref, observed)
    return dict(
        new_or_worsened=sum(c["excess_area_pt2"] > 0.01 for c in conflicts),
        excess_area_pt2=sum(c["excess_area_pt2"] for c in conflicts),
        remaining_overlap_area_pt2=sum(c["area_pt2"] for c in conflicts),
        max_displacement_pt=max([float(np.linalg.norm(v)) for v in moves.values()] + [0]),
        label_retention=1.0,
        overflow=[r["id"] for r in records if not box(*r["panel_bounds"]).covers(observed[r["id"]])],
    )


def run(folder):
    p = Path(folder)
    scene = json.loads((p / "scene.json").read_text())
    ref = json.loads((p / "reference.json").read_text())
    data = (p / "original.pdf").read_bytes()
    catalog = FontCatalog(json.loads((p / "fonts.json").read_text()))
    rows = []
    for width in (scene["page_size"][0] * 25.4 / 72, 183, 50):
        for minimum in (5, 6, 8):
            result = normalize_scene(
                p / "geometry.svg",
                scene,
                p / "baseline-tmp.svg",
                ScaleConfig(target_width_mm=width),
                TypographyConfig(min_font_size_pt=minimum),
                StrokeConfig(),
                catalog,
            )
            records = build_annotation_graph(scene, ref, result, data)
            density, _ = raster_density(data, result["final_size_pt"], result["scale"], result["offset_pt"])
            for method in ("fixed", "adjustText", "global_candidates", "reference_local"):
                started = time.monotonic()
                if method == "fixed":
                    moves = {r["id"]: [0.0, 0.0] for r in records}
                elif method == "adjustText":
                    moves, _ = force_baseline(records)
                elif method == "global_candidates":
                    candidates = copy.deepcopy(records)
                    initial = {}
                    for r in candidates:
                        if r["locked"]:
                            initial[r["id"]] = [0, 0]
                            continue
                        height = r["bbox"][3] - r["bbox"][1]
                        dx = r["target"][0] + height * 0.5 - r["bbox"][0]
                        dy = r["target"][1] - height * 0.5 - r["bbox"][1]
                        initial[r["id"]] = [dx, dy]
                        r["bbox"] = [v + (dx, dy)[i % 2] for i, v in enumerate(r["bbox"])]
                        endpoint = boundary_endpoint(r["bbox"], r["target"])
                        idx, point = (0, 1) if r["text_at_start"] else (-1, -1)
                        old = r["pdf_items"][idx][point]
                        new = [(endpoint[i] - r["data_offset"][i]) / r["data_scale"] for i in (0, 1)]
                        if r["pdf_items"][idx][0] == "c":
                            control = 2 if r["text_at_start"] else -2
                            r["pdf_items"][idx][control] = [
                                r["pdf_items"][idx][control][i] + new[i] - old[i] for i in (0, 1)
                            ]
                        r["pdf_items"][idx][point] = new
                        r["leader_points"][0] = endpoint
                    protected, _ = protected_marker_shapes(data, candidates)
                    protected += [shape for shape, _ in getattr(density, "protected_ink", [])]
                    report = optimize_annotations(
                        candidates,
                        density=density,
                        protected=protected,
                        config=AnnotationConfig(mode="full"),
                        reference_aware=False,
                    )
                    moves = {
                        ident: [v[i] + initial[ident][i] for i in (0, 1)]
                        for ident, v in report["moves"].items()
                    }
                else:
                    report = apply_annotation_layout(
                        p / "baseline-tmp.svg", scene, ref, result, data, AnnotationConfig()
                    )
                    moves = report["moves"]
                rows.append(
                    dict(
                        width_mm=width,
                        min_font_pt=minimum,
                        method=method,
                        moves=moves,
                        seconds=time.monotonic() - started,
                        **score(records, moves),
                    )
                )
                print(rows[-1], flush=True)
    (p / "baselines.json").write_text(
        json.dumps(dict(adjustText_version=importlib.metadata.version("adjustText"), results=rows), indent=2)
    )


if __name__ == "__main__":
    import sys

    run(sys.argv[1])
