"""Transactional semantic layout: measure, plan, repair locally, and remeasure."""

import copy
import json
import time
from pathlib import Path
from lxml import etree
from ..backends.proof_geometry import PX
from . import VERSION
from .structure_detection import recover
from .ticks import reduce_tick_fonts
from .planner import plan
from .solvers.separation import solve
from .validator import measure, check, semantic_check
from .collision_graph import excess


def _original_scaled_bounds(scene, result, text):
    """Scenario A: the source glyphs under the reference width scaling.

    ``reference_bbox_pt`` in the typography result is already scenario B.  The
    original scene is the only independent reference that can reveal collisions
    newly introduced by font substitution, size change or letter spacing.
    """
    records = {t["id"]: t for t in scene.get("texts", [])}
    record = records.get(text["id"])
    scale, offset = result["scale"], result["offset_pt"]
    if record:
        glyphs = record.get("logical", {}).get("glyphs", [])
        boxes = [g.get("bbox") for g in glyphs if g.get("bbox")]
        if boxes:
            bounds = [
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            ]
            return [
                bounds[0] * scale + offset[0],
                bounds[1] * scale + offset[1],
                bounds[2] * scale + offset[0],
                bounds[3] * scale + offset[1],
            ]
    return list(text.get("reference_bbox_pt") or text["bbox_pt"])


def optimize(svg, scene, result, pdf_bytes, config, runtime, options=None):
    options = options or {}
    start = time.monotonic()
    source = Path(svg).read_bytes()
    graph, assignments, regions = recover(
        svg, scene, result, pdf_bytes, config, options.get("overrides")
    )
    before = measure(svg, runtime)
    text_ids = {t["id"] for t in result["texts"]}
    reference = {}
    for text in result["texts"]:
        reference[text["id"]] = _original_scaled_bounds(scene, result, text)
        if text["id"] not in before["bounds"]:
            raise ValueError(f"Missing independent text bounds: {text['id']}")
        graph.nodes[text["id"]].bounds = before["bounds"][text["id"]]
        graph.nodes[text["id"]].original_bounds = reference[text["id"]]
    initial_conflicts = excess(reference, {i: before["bounds"][i] for i in text_ids})
    page = result["final_size_pt"]
    initial_overflow = [
        ident
        for ident in text_ids
        if ident in before["bounds"]
        and (
            before["bounds"][ident][0] < -0.01
            or before["bounds"][ident][1] < -0.01
            or before["bounds"][ident][2] > page[0] + 0.01
            or before["bounds"][ident][3] > page[1] + 0.01
        )
    ]
    # Authorized tick reduction is a formatting step, not a layout gate.  A
    # failure here leaves the requested typography untouched and is reported.
    tick_report = None
    tick_checkpoint = Path(svg).read_bytes()
    try:
        tick_report = reduce_tick_fonts(
            svg, result, graph, measure, runtime, before["bounds"]
        )
        if tick_report.get("changed"):
            before = measure(svg, runtime)
            for text in result["texts"]:
                if text["id"] in before["bounds"]:
                    graph.nodes[text["id"]].bounds = before["bounds"][text["id"]]
    except Exception as exc:
        Path(svg).write_bytes(tick_checkpoint)
        tick_report = dict(
            changed=False,
            groups=[],
            warnings=[f"Tick font adjustment unavailable: {type(exc).__name__}: {exc}"],
            conflicts_before=0,
            conflicts_after=0,
        )
    requested = list(result["final_size_pt"])
    size = list(requested)
    max_shift = float(options.get("max_shift_pt", 18))
    max_height_ratio = float(options.get("max_height_ratio", 2))
    if not 0 < max_shift <= 144 or not 1 <= max_height_ratio <= 4:
        raise ValueError("V2 requires bounded shift and height budgets")
    max_component = int(options.get("max_component_objects", 96))
    max_candidates = int(options.get("max_rendered_candidates", 8))
    if not 1 <= max_component <= 128 or not 1 <= max_candidates <= 24:
        raise ValueError("V2 requires bounded component and candidate budgets")
    attempts = 0
    groups = plan(graph, size, max_shift)
    transactions = []
    texts = {t["id"]: t for t in result["texts"]}
    current = before
    transactions_rejected = 0
    for group in groups:
        if len(group) > max_component or attempts >= max_candidates:
            transactions.append(
                dict(ids=group, status="retained", reason="Local component or render budget reached")
            )
            continue
        nodes = {i: graph.nodes[i] for i in group}
        checkpoint = Path(svg).read_bytes()
        accepted = False
        previous_conflicts = excess(reference, {i: current["bounds"][i] for i in text_ids})
        previous_score = sum(c["excess_area"] for c in previous_conflicts)
        previous_overflow = set(
            i
            for i, b in current["bounds"].items()
            if i in text_ids and (b[0] < -0.01 or b[1] < -0.01 or b[2] > size[0] + 0.01 or b[3] > size[1] + 0.01)
        )
        for growth in (0, max_shift):
            if growth and config.mode not in ("flexible_height", "fixed_width", "fit_content"):
                continue
            height = min(requested[1] * max_height_ratio, size[1] + growth)
            if config.max_height_pt is not None:
                height = min(height, config.max_height_pt)
            for direction in ("minimum", "x", "y"):
                if attempts >= max_candidates:
                    break
                shifts = solve(nodes, reference, [size[0], height], max_shift=max_shift, direction=direction)
                if shifts is None:
                    continue
                root = etree.fromstring(checkpoint)
                for ident, (dx, dy) in shifts.items():
                    if abs(dx) + abs(dy) < 1e-8:
                        continue
                    node = root.xpath("//*[@id=$id]", id=ident)[0]
                    node.set(
                        "transform",
                        f"translate({dx / result['scale'] * PX:.15g},{dy / result['scale'] * PX:.15g}) "
                        + node.get("transform", ""),
                    )
                root.set("height", f"{height:.15g}pt")
                root.set("viewBox", f"0 0 {size[0] * PX:.15g} {height * PX:.15g}")
                Path(svg).write_bytes(etree.tostring(root))
                attempts += 1
                observed = measure(svg, runtime)
                validation = check(reference, before, observed, [size[0], height], requested, config.mode)
                conflicts = validation["conflicts"]
                score = sum(c["excess_area"] for c in conflicts)
                previous_pairs = {(c["first"], c["second"]): c["excess_area"] for c in previous_conflicts}
                worsened = any(
                    c["excess_area"] > previous_pairs.get((c["first"], c["second"]), 0) + 0.01
                    for c in conflicts
                )
                overflow = set(validation["overflow"])
                safe = (
                    validation["graphic_payloads_unchanged"]
                    and validation["character_inventory_passed"]
                    and validation["dimensions_passed"]
                    and not validation["missing_measurements"]
                    and overflow <= previous_overflow
                    and not worsened
                )
                improved = score < previous_score - 0.01 or len(overflow) < len(previous_overflow)
                if safe and improved:
                    for ident, (dx, dy) in shifts.items():
                        graph.nodes[ident].bounds = observed["bounds"][ident]
                        text = texts[ident]
                        text["bbox_pt"] = [v + (dx, dy)[i % 2] for i, v in enumerate(text["bbox_pt"])]
                        text["expected_origins_pt"] = [
                            [x + dx, y + dy] for x, y in text["expected_origins_pt"]
                        ]
                        text["anchor_pt"] = [v + (dx, dy)[i] for i, v in enumerate(text["anchor_pt"])]
                        if abs(dx) + abs(dy) > 1e-8:
                            text["intentional_change"] = True
                    size[1] = height
                    current = observed
                    transactions.append(dict(ids=group, status="committed", shifts=shifts))
                    accepted = True
                    break
                transactions_rejected += 1
                Path(svg).write_bytes(checkpoint)
            if accepted:
                break
        if not accepted:
            Path(svg).write_bytes(checkpoint)
            transactions.append(
                dict(ids=group, status="retained", reason="No validated bounded separation candidate")
            )
    # Annotation repair is a separate transaction.  It only touches labels with
    # a uniquely evidenced leader, and the whole edit is reverted if independent
    # measurement shows a new/worsened conflict or an unexplained payload edit.
    annotation_report = None
    ann_options = dict(options.get("annotations", config.annotations) or {})
    if options.get("optimize_annotations", True) and ann_options.get("mode", "smart") != "preserve":
        ann_options.setdefault("componentwise", True)
        try:
            from ..annotations import AnnotationConfig
            from ..annotation_adapter import apply_annotation_layout
        except ImportError:
            AnnotationConfig = None
        if AnnotationConfig is not None:
            offset = result["offset_pt"]
            ann_reference = dict(
                texts=[
                    dict(
                        id=t["id"],
                        bbox_pt=[
                            (v - offset[i % 2]) / result["scale"]
                            for i, v in enumerate(t.get("reference_bbox_pt") or t["bbox_pt"])
                        ],
                        anchor_pt=[
                            (t["original_scaled_origins_pt"][0][i] - offset[i]) / result["scale"]
                            for i in (0, 1)
                        ],
                    )
                    for t in result["texts"]
                ]
            )
            v2_panels = [
                dict(id=r.id, original_data_bounds=list(r.original_bounds))
                for r in regions
                if r.role in ("Plot", "Heatmap", "RasterPlot", "CategoricalPlot", "InsetPlot")
            ]
            checkpoint = Path(svg).read_bytes()
            temporary = Path(str(svg) + ".annotation-v2.svg")
            staged = copy.deepcopy(result)
            temporary.write_bytes(checkpoint)
            try:
                candidate_report = apply_annotation_layout(
                    temporary,
                    scene,
                    ann_reference,
                    staged,
                    pdf_bytes,
                    AnnotationConfig(**ann_options),
                    panels=v2_panels,
                )
                observed = measure(temporary, runtime)
                candidate_validation = check(
                    reference,
                    current,
                    observed,
                    size,
                    requested,
                    config.mode,
                    allow_graphic_changes=True,
                )
                previous_score = sum(
                    c["excess_area"] for c in excess(reference, {i: current["bounds"][i] for i in text_ids})
                )
                candidate_score = sum(c["excess_area"] for c in candidate_validation["conflicts"])
                changed_graphics = {
                    i
                    for i in set(current["graphics"]) | set(observed["graphics"])
                    if current["graphics"].get(i) != observed["graphics"].get(i)
                }
                allowed_changes = set((candidate_report.get("updated_leaders") or {}).keys())
                reasons = []
                if not candidate_validation["character_inventory_passed"]:
                    reasons.append("character inventory changed")
                if not candidate_validation["dimensions_passed"]:
                    reasons.append("dimensions changed")
                if candidate_validation["missing_measurements"]:
                    reasons.append("missing measurements")
                if candidate_score > previous_score + 0.01:
                    reasons.append("text conflict score worsened")
                current_overflow = {
                    i
                    for i, b in current["bounds"].items()
                    if i in text_ids and (b[0] < 0 or b[1] < 0 or b[2] > size[0] or b[3] > size[1])
                }
                if not set(candidate_validation["overflow"]) <= current_overflow:
                    reasons.append("new overflow")
                if candidate_report.get("leader_text_conflicts"):
                    reasons.append("leader crosses text")
                if candidate_report.get("new_leader_crossings", 0) > 0:
                    reasons.append("new leader crossings")
                if changed_graphics - allowed_changes:
                    reasons.append("unexplained graphic change")
                safe = not reasons
                moved = sum(
                    1
                    for value in (candidate_report.get("moves") or {}).values()
                    if abs(value[0]) + abs(value[1]) > 1e-6
                )
                improved = candidate_score < previous_score - 0.01 or moved > 0
                if safe and not improved:
                    transactions.append(
                        dict(
                            ids=[],
                            status="not_applicable",
                            kind="annotation",
                            reason="No uniquely associated label required movement",
                        )
                    )
                elif safe and improved:
                    temporary.replace(svg)
                    result.clear()
                    result.update(staged)
                    result["annotation_layout"] = candidate_report
                    current = observed
                    for ident in result["texts"]:
                        if ident["id"] in observed["bounds"]:
                            graph.nodes[ident["id"]].bounds = observed["bounds"][ident["id"]]
                    annotation_report = candidate_report
                    transactions.append(
                        dict(
                            ids=sorted(set(candidate_report.get("moves") or {})),
                            status="committed",
                            kind="annotation",
                            moves=candidate_report.get("moves", {}),
                        )
                    )
                else:
                    transactions_rejected += 1
                    transactions.append(
                        dict(
                            ids=[],
                            status="retained",
                            kind="annotation",
                            reason="Independent validation rejected",
                            detail=reasons,
                        )
                    )
            except Exception as exc:
                graph.issues.append(dict(stage="annotation", reason=f"{type(exc).__name__}: {exc}"))
                transactions.append(
                    dict(ids=[], status="retained", kind="annotation", reason="Association or search unavailable")
                )
            finally:
                temporary.unlink(missing_ok=True)
                if Path(svg).read_bytes() != checkpoint and annotation_report is None:
                    Path(svg).write_bytes(checkpoint)
    result["final_size_pt"] = size
    final = measure(svg, runtime)
    validation = check(
        reference,
        before,
        final,
        size,
        requested,
        config.mode,
        allow_graphic_changes=annotation_report is not None,
    )
    if annotation_report is not None:
        # Only the uniquely associated leader/arrow paths may differ.
        changed = {
            i
            for i in set(before["graphics"]) | set(final["graphics"])
            if before["graphics"].get(i) != final["graphics"].get(i)
        }
        allowed = set((annotation_report.get("updated_leaders") or {}).keys())
        validation["unexplained_graphic_changes"] = sorted(changed - allowed)
        if changed - allowed:
            validation["passed"] = False
    semantics = semantic_check(graph, final, size, reference, result)
    committed = any(t["status"] == "committed" for t in transactions)
    tick_changed = bool(tick_report and tick_report.get("changed"))
    committed_any = committed or tick_changed or annotation_report is not None
    residual_conflicts = validation["conflicts"]
    residual_overflow = validation["overflow"]
    pre_existing = validation.get("existing_overlaps") or []
    graphics_ok = bool(validation["graphic_payloads_unchanged"]) or (
        annotation_report is not None and not validation.get("unexplained_graphic_changes")
    )
    hard_problem = (
        not validation["character_inventory_passed"]
        or not graphics_ok
        or not validation["dimensions_passed"]
        or bool(validation["missing_measurements"])
        or bool(validation.get("unexplained_graphic_changes"))
    )
    if hard_problem:
        status = "FALLBACK"
    elif committed_any and not residual_conflicts and not residual_overflow:
        status = "OPTIMIZED"
    elif committed_any:
        status = "PARTIALLY_OPTIMIZED"
    else:
        status = "UNCHANGED"
    classified = sum(1 for n in graph.nodes.values() if n.metadata.get("kind") == "text" and n.parent != "unknown")
    total_texts = len(text_ids)
    semantic_ratio = classified / total_texts if total_texts else 1.0

    def describe(ident):
        node = graph.nodes.get(ident)
        text = texts.get(ident, {})
        role = node.role if node else "Unknown"
        parent = node.parent if node else "unknown"
        size = text.get("final_body_size_pt")
        return f"{ident} ({role}, {size:.2f} pt, region {parent})" if size else f"{ident} ({role}, region {parent})"

    layout_warnings = list(tick_report.get("warnings") or []) if tick_report else []
    for conflict in residual_conflicts[:20]:
        layout_warnings.append(
            f"Text overlap remains: {describe(conflict['first'])} / "
            f"{describe(conflict['second'])}; excess area {conflict['excess_area']:.2f} pt²."
        )
    if len(residual_conflicts) > 20:
        layout_warnings.append(
            f"{len(residual_conflicts) - 20} additional text overlaps remain; see layout_v2.validation.conflicts."
        )
    for ident in residual_overflow[:20]:
        layout_warnings.append(f"Text outside the page: {describe(ident)}.")
    if len(residual_overflow) > 20:
        layout_warnings.append(f"{len(residual_overflow) - 20} additional text objects are outside the page.")
    if pre_existing:
        layout_warnings.append(
            f"{len(pre_existing)} pre-existing text overlap(s) are retained from the source layout."
        )
    if residual_conflicts or residual_overflow:
        layout_warnings.append(
            "Layout refinement could not remove every visual conflict; requested scaling, typography "
            "and all objects were retained."
        )
    unknown_count = sum(
        1
        for ident in text_ids
        if graph.nodes[ident].parent == "unknown"
    )
    if unknown_count:
        layout_warnings.append(
            f"{unknown_count} text object(s) have no sufficiently evidenced semantic owner and were kept locked."
        )
    if hard_problem:
        layout_warnings.append(
            "Layout validation reported a hard integrity problem; inspect layout_v2.validation before publishing."
        )
    layout_quality = dict(
        status=status,
        committed=committed_any,
        tick_font_reduced=tick_changed,
        text_transactions=sum(1 for t in transactions if t.get("status") == "committed" and t.get("kind") != "annotation"),
        annotation_transaction=annotation_report is not None,
        initial_conflicts=len(initial_conflicts),
        initial_overflow=len(initial_overflow),
        residual_conflicts=len(residual_conflicts),
        residual_overflow=len(residual_overflow),
        pre_existing_overlaps=len(pre_existing),
        semantic_unknown_texts=unknown_count,
        warnings=layout_warnings,
    )
    report = dict(
        engine=VERSION,
        layout_status=status,
        layout_quality=layout_quality,
        validation=validation,
        semantics=semantics,
        initial_conflicts=len(initial_conflicts),
        initial_overflow=len(initial_overflow),
        residual_conflicts=residual_conflicts,
        residual_overflow=residual_overflow,
        tick_adjustment=(
            dict(
                changed=tick_report.get("changed"),
                groups=tick_report.get("groups"),
                warnings=tick_report.get("warnings"),
                conflicts_before=tick_report.get("conflicts_before"),
                conflicts_after=tick_report.get("conflicts_after"),
            )
            if tick_report
            else None
        ),
        transactions=transactions,
        transaction_attempts=attempts,
        transaction_rejections=transactions_rejected,
        annotation=(
            dict(
                label_count=annotation_report.get("label_count"),
                labels_retained=annotation_report.get("labels_retained"),
                moved=sum(
                    1 for v in (annotation_report.get("moves") or {}).values() if abs(v[0]) + abs(v[1]) > 0
                ),
                max_displacement_pt=annotation_report.get("max_displacement_pt"),
                remaining_new_or_worsened=annotation_report.get("remaining_new_or_worsened"),
                updated_leaders=len(annotation_report.get("updated_leaders") or {}),
                seconds=annotation_report.get("seconds"),
            )
            if annotation_report
            else None
        ),
        semantic_completeness=dict(
            status="COMPLETE" if semantic_ratio >= 0.99 else "PARTIAL_UNKNOWN",
            classified_texts=classified,
            total_texts=total_texts,
            classified_ratio=semantic_ratio,
            regions=len(regions),
            region_roles=sorted({r.role for r in regions}),
            unknown_texts=sorted(
                i for i in text_ids if graph.nodes[i].parent == "unknown"
            ),
        ),
        structure_issues=graph.issues,
        semantic_graph=graph.to_dict(),
        seconds=time.monotonic() - start,
        requested_size_pt=requested,
        final_size_pt=size,
        scenarios={
            "A_reference": "source glyph bounds under target width scaling",
            "B_typography": "measured SVG after requested typography",
            "C_optimized": "measured SVG after accepted local transactions",
        },
        limitations=[
            "Layout is a best-effort refinement; scaling, typography and scientific objects are mandatory and retained",
            "Data geometry is transformed only by the global reference scaling; independent plot resizing is not enabled",
            "Unknown semantic objects are locked; unresolved visual conflicts are warnings, not export failures",
        ],
    )
    result["layout_v2"] = report
    result["layout_status"] = status
    result["layout_quality"] = layout_quality
    result["tick_adjustment"] = report["tick_adjustment"]
    result.setdefault("warnings", []).extend(layout_warnings)
    Path(svg).with_name("semantic_graph.json").write_text(json.dumps(graph.to_dict(), indent=2))
    Path(svg).with_name("layout-v2-report.json").write_text(json.dumps(report, indent=2))
    Path(svg).with_name("typography-only.svg").write_bytes(source)
    return report
