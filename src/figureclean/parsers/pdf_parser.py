"""Source-aware stream analysis. Unsupported semantics are explicit safety barriers."""

import copy
import io
import math
from dataclasses import dataclass, field

import pymupdf as fitz
import pikepdf

from ..models import (
    ClipObject,
    Document,
    GlyphObject,
    GroupObject,
    ImageObject,
    Page,
    PathObject,
    TextObject,
)
from .font_parser import inspect_fonts
from .graphics_state import bounds, multiply, point
from ..models import GraphicsState

PAINT = {"S", "s", "f", "F", "f*", "B", "B*", "b", "b*"}
PATH = {"m", "l", "c", "v", "y", "h", "re"}


@dataclass
class Record:
    index: int
    operator: str
    state: GraphicsState
    bbox: tuple | None
    commands: list = field(default_factory=list)
    path_indices: list = field(default_factory=list)
    rectangle: bool = False
    kind: str = "path"
    active_clips: tuple = ()
    object_id: str = ""
    geometry_bbox: tuple | None = None


@dataclass
class StreamAnalysis:
    instructions: list
    records: list
    clips: list
    warnings: list
    unknown_paint_bounds: list | None = None


def analyze_stream(
    stream, resources, page_index=0, prefix="", matrix=(1.0, 0.0, 0.0, 1.0, 0.0, 0.0), max_operators=2_000_000
):
    instructions = list(pikepdf.parse_content_stream(stream))
    if len(instructions) > max_operators:
        raise ValueError("PDF operator limit exceeded")
    state = GraphicsState(transform=matrix)
    stack, records, clips, warnings = [], [], [], []
    commands, pts, indices = [], [], []
    pending = None
    text_active = False
    for index, instruction in enumerate(instructions):
        if not hasattr(instruction, "operator"):
            records.append(
                Record(
                    index,
                    "INLINE IMAGE",
                    copy.deepcopy(state),
                    None,
                    kind="unknown",
                    active_clips=state.clip_ids,
                )
            )
            warnings.append("Inline image retained; clipping bounds unavailable")
            continue
        operands, operator = instruction.operands, str(instruction.operator)
        oid = f"p{page_index}:{prefix}op{index}"
        if operator == "q":
            stack.append(copy.deepcopy(state))
        elif operator == "Q":
            if stack:
                state = stack.pop()
            else:
                state.complex = True
                warnings.append("Unbalanced graphics state restore")
        elif operator == "cm":
            state.transform = multiply(state.transform, tuple(map(float, operands)))
        elif operator in {"w", "J", "j", "M"}:
            setattr(
                state,
                {"w": "stroke_width", "J": "line_cap", "j": "line_join", "M": "miter_limit"}[operator],
                float(operands[0]),
            )
        elif operator == "d":
            state.dash_pattern = (tuple(map(float, operands[0])), float(operands[1]))
        elif operator in {"rg", "g", "k", "RG", "G", "K"}:
            setattr(state, "fill" if operator.islower() else "stroke", tuple(map(float, operands)))
        elif operator in {"CS", "cs"}:
            space = str(operands[0])
            aliases = resources.get("/ColorSpace", {})
            if space not in {"/DeviceGray", "/DeviceRGB", "/DeviceCMYK"}:
                space = str(aliases.get(operands[0], operands[0]))
            setattr(state, "fill_colorspace" if operator == "cs" else "stroke_colorspace", space)
            defaults = {
                "/DeviceGray": (0.0,),
                "/DeviceRGB": (0.0, 0.0, 0.0),
                "/DeviceCMYK": (0.0, 0.0, 0.0, 1.0),
            }
            if space in defaults:
                setattr(state, "fill" if operator == "cs" else "stroke", defaults[space])
            else:
                state.complex = True
                warnings.append(f"Unsupported color space {space} preserved")
        elif operator in {"SC", "SCN", "sc", "scn"}:
            try:
                color = tuple(map(float, operands))
                setattr(state, "fill" if operator.islower() else "stroke", color)
            except (TypeError, ValueError):
                state.complex = True
                warnings.append("Pattern or non-numeric color operands preserved")
        elif operator == "gs":
            ext = resources.get("/ExtGState", {}).get(operands[0], {})
            state.fill_opacity = float(ext.get("/ca", state.fill_opacity))
            state.stroke_opacity = float(ext.get("/CA", state.stroke_opacity))
            if any(str(k) not in {"/ca", "/CA", "/Type"} for k in ext.keys()):
                state.complex = True
                warnings.append("ExtGState with blend, soft-mask or other advanced semantics retained")
        elif operator in PATH:
            values = tuple(float(x) for x in operands)
            commands.append((operator, values))
            indices.append(index)
            if operator == "re":
                x, y, w, h = values
                pts.extend(
                    point(state.transform, u, v) for u, v in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))
                )
            else:
                pts.extend(point(state.transform, values[j], values[j + 1]) for j in range(0, len(values), 2))
        elif operator in {"W", "W*"}:
            pending = (index, operator)
        elif operator in PAINT | {"n"}:
            bbox = bounds(pts)
            rectangle = (
                len(commands) == 1
                and commands[0][0] == "re"
                and abs(state.transform[1]) < 1e-10
                and abs(state.transform[2]) < 1e-10
            )
            # Recognize the four-segment axis-aligned rectangles emitted by Matplotlib.
            if (
                not rectangle
                and len(commands) in {4, 5}
                and commands[0][0] == "m"
                and all(c[0] == "l" for c in commands[1:4])
                and (len(commands) == 4 or commands[4][0] == "h")
            ):
                rectangle = (
                    len(pts) == 4
                    and len(set(round(p[0], 8) for p in pts)) == 2
                    and len(set(round(p[1], 8) for p in pts)) == 2
                    and all(
                        pts[j][0] == pts[(j + 1) % 4][0] or pts[j][1] == pts[(j + 1) % 4][1] for j in range(4)
                    )
                )
            if operator in PAINT:
                actual = bbox
                if bbox and operator in {"S", "s", "B", "B*", "b", "b*"}:
                    a, b, c, d, _, _ = state.transform
                    # Frobenius norm bounds the largest singular value; miter expansion is conservative.
                    expansion = (
                        max(state.stroke_width, 1.0)
                        * math.sqrt(a * a + b * b + c * c + d * d)
                        / 2
                        * (max(1, state.miter_limit) if state.line_join == 0 and len(commands) > 2 else 1)
                    )
                    actual = (
                        bbox[0] - expansion,
                        bbox[1] - expansion,
                        bbox[2] + expansion,
                        bbox[3] + expansion,
                    )
                records.append(
                    Record(
                        index,
                        operator,
                        copy.deepcopy(state),
                        actual,
                        list(commands),
                        list(indices),
                        rectangle,
                        geometry_bbox=bbox,
                        active_clips=state.clip_ids,
                        object_id=oid,
                    )
                )
            if pending:
                ci, co = pending
                clips.append(
                    Record(
                        ci,
                        co,
                        copy.deepcopy(state),
                        bbox,
                        list(commands),
                        list(indices),
                        rectangle,
                        kind="clip",
                        active_clips=state.clip_ids,
                        object_id=f"p{page_index}:{prefix}op{ci}",
                    )
                )
                state.clip_ids += (ci,)
            pending, commands, pts, indices = None, [], [], []
        elif operator in {"Tj", "TJ", "'", '"', "Do", "sh"}:
            # Text/Form/image paint bounds are deliberately unknown to stream-only rules.
            records.append(
                Record(
                    index,
                    operator,
                    copy.deepcopy(state),
                    None,
                    kind="text" if text_active else "external",
                    active_clips=state.clip_ids,
                    object_id=oid,
                )
            )
        elif operator == "BT":
            text_active = True
        elif operator == "ET":
            text_active = False
        elif operator not in {
            "Tf",
            "Tm",
            "Td",
            "TD",
            "T*",
            "Tc",
            "Tw",
            "Tz",
            "TL",
            "Ts",
            "Tr",
            "BMC",
            "BDC",
            "EMC",
            "MP",
            "DP",
            "BX",
            "EX",
            "ri",
            "i",
        }:
            state.complex = True
            warnings.append(f"Unsupported operator {operator} preserved")
    return StreamAnalysis(instructions, records, clips, sorted(set(warnings)))


def parse_pdf(data, config=None):
    from ..config import CleanConfig

    config = config or CleanConfig()
    if len(data) > config.max_file_mb * 1024**2:
        raise ValueError("PDF exceeds file size limit")
    pages, warnings, operator_count = [], [], 0
    with fitz.open(stream=data, filetype="pdf") as high, pikepdf.open(io.BytesIO(data)) as low:
        if len(high) > config.max_pages:
            raise ValueError("PDF exceeds page count limit")
        fonts = inspect_fonts(high)
        for font in fonts:
            if font["type3"] or not font["has_to_unicode"]:
                warnings.append(f"Font {font['name']}: Type 3 or missing ToUnicode; no encoding substitution")
        for pi, page in enumerate(high):
            crop = tuple(map(float, low.pages[pi].cropbox))
            unit = float(low.pages[pi].get("/UserUnit", 1))
            unrotated_width = (crop[2] - crop[0]) * unit
            unrotated_height = (crop[3] - crop[1]) * unit
            # MuPDF's rotation/transformation helpers do not consistently include
            # UserUnit on rotated pages. Construct the two affine maps explicitly.
            rotation = {
                0: fitz.Matrix(1, 0, 0, 1, 0, 0),
                90: fitz.Matrix(0, 1, -1, 0, unrotated_height, 0),
                180: fitz.Matrix(-1, 0, 0, -1, unrotated_width, unrotated_height),
                270: fitz.Matrix(0, -1, 1, 0, 0, unrotated_width),
            }[page.rotation]
            pdf_to_display = fitz.Matrix(unit, 0, 0, -unit, -crop[0] * unit, crop[3] * unit) * rotation
            out = Page(
                pi,
                page.rect.width,
                page.rect.height,
                rotation=page.rotation,
                mediabox=tuple(page.mediabox),
                cropbox=tuple(page.cropbox),
            )

            def visit(stream, resources, prefix="", matrix=(1.0, 0.0, 0.0, 1.0, 0.0, 0.0), ancestry=()):
                nonlocal operator_count
                if len(ancestry) > 24:
                    warnings.append("Form nesting depth limit; deeper Forms preserved")
                    return
                analysis = analyze_stream(stream, resources, pi, prefix, matrix, config.max_operators)
                operator_count += len(analysis.instructions)
                if operator_count > config.max_operators:
                    raise ValueError("Document operator limit exceeded")
                warnings.extend(analysis.warnings)
                parents = {}
                scopes = []
                scope_matrix = matrix
                matrices = []
                for idx, instruction in enumerate(analysis.instructions):
                    parents[idx] = (
                        scopes[-1] if scopes else (f"p{pi}:{prefix.rstrip(chr(47))}" if prefix else None)
                    )
                    if not hasattr(instruction, "operator"):
                        continue
                    op = str(instruction.operator)
                    if op == "q":
                        group_id = f"p{pi}:{prefix}op{idx}"
                        out.objects.append(
                            GroupObject(
                                id=group_id,
                                object_type="group",
                                page_index=pi,
                                parent_id=parents[idx],
                                transform=scope_matrix,
                                z_order=idx,
                                source_reference={
                                    "page": pi,
                                    "operator_index": idx,
                                    "stream": prefix or "page",
                                },
                            )
                        )
                        scopes.append(group_id)
                        matrices.append(scope_matrix)
                    elif op == "Q" and scopes:
                        scopes.pop()
                        scope_matrix = matrices.pop()
                    elif op == "cm":
                        scope_matrix = multiply(scope_matrix, tuple(map(float, instruction.operands)))
                for r in analysis.records + analysis.clips:
                    if r.kind not in {"path", "clip"}:
                        continue
                    s = r.state
                    # Convert PDF user space through the page's crop/rotation transform.
                    pdfbbox = r.bbox
                    bbox = tuple(fitz.Rect(pdfbbox) * pdf_to_display) if pdfbbox else None
                    cls = ClipObject if r.kind == "clip" else PathObject
                    kwargs = dict(
                        id=r.object_id,
                        object_type=r.kind,
                        page_index=pi,
                        bbox=bbox,
                        parent_id=parents[r.index],
                        transform=s.transform,
                        z_order=r.index,
                        fill=s.fill if r.operator not in {"S", "s"} else None,
                        stroke=s.stroke if r.operator in {"S", "s", "B", "B*", "b", "b*"} else None,
                        stroke_width=s.stroke_width,
                        fill_opacity=s.fill_opacity,
                        stroke_opacity=s.stroke_opacity,
                        clip_ids=tuple(f"p{pi}:{prefix}op{x}" for x in r.active_clips),
                        source_reference={
                            "page": pi,
                            "operator_index": r.index,
                            "stream": prefix or "page",
                            "pdf_bbox": pdfbbox,
                            "rectangle": r.rectangle,
                            "complex_state": s.complex,
                        },
                        path_commands=r.commands,
                        fill_rule="evenodd" if "*" in r.operator else "nonzero",
                    )
                    if cls is PathObject:
                        kwargs.update(
                            line_cap=s.line_cap,
                            line_join=s.line_join,
                            miter_limit=s.miter_limit,
                            dash_pattern=s.dash_pattern,
                        )
                    out.objects.append(cls(**kwargs))
                for r in analysis.records:
                    if r.operator != "Do":
                        continue
                    name = analysis.instructions[r.index].operands[0]
                    xo = resources.get("/XObject", {}).get(name)
                    if xo is not None and xo.get("/Subtype") == pikepdf.Name.Form:
                        key = xo.objgen
                        if key in ancestry:
                            warnings.append("Cyclic Form reference preserved")
                            continue
                        child_prefix = f"{prefix}form{r.index}/"
                        out.objects.append(
                            GroupObject(
                                id=f"p{pi}:{child_prefix.rstrip(chr(47))}",
                                object_type="group",
                                page_index=pi,
                                transform=r.state.transform,
                                parent_id=parents[r.index],
                                source_reference={"xref": key, "instance_operator": r.index},
                            )
                        )
                        visit(
                            xo,
                            xo.get("/Resources", resources),
                            child_prefix,
                            multiply(
                                r.state.transform, tuple(map(float, xo.get("/Matrix", (1, 0, 0, 1, 0, 0))))
                            ),
                            ancestry + (key,),
                        )
                        warnings.append(
                            "Form instances analyzed recursively; content preserved to avoid shared-resource mutations"
                        )

            visit(low.pages[pi], low.pages[pi].get("/Resources", {}))
            # Text trace retains glyph IDs and drawing sequence, including rotated baselines.
            for ti, span in enumerate(page.get_texttrace()):
                glyphs = []
                for gi, (unicode, gid, origin, bbox) in enumerate(span["chars"]):
                    ch = chr(unicode) if 0 <= unicode <= 0x10FFFF else "\ufffd"
                    glyphs.append(
                        GlyphObject(
                            id=f"p{pi}:text{ti}:g{gi}",
                            object_type="glyph",
                            page_index=pi,
                            bbox=tuple(fitz.Rect(bbox) * rotation),
                            text=ch,
                            glyph_id=gid,
                            origin=tuple(fitz.Point(origin) * rotation),
                        )
                    )
                dx, dy = span["dir"]
                direction = (dx * rotation.a + dy * rotation.c, dx * rotation.b + dy * rotation.d)
                out.objects.append(
                    TextObject(
                        id=f"p{pi}:text{ti}",
                        object_type="text",
                        page_index=pi,
                        bbox=tuple(fitz.Rect(span["bbox"]) * rotation),
                        z_order=span["seqno"],
                        fill=span["color"],
                        fill_opacity=span["opacity"],
                        text="".join(g.text for g in glyphs),
                        font_family=span["font"],
                        font_size=span["size"],
                        rotation=math.degrees(math.atan2(direction[1], direction[0])),
                        baseline=tuple(direction),
                        glyphs=glyphs,
                        character_positions=[g.origin for g in glyphs],
                        source_reference={
                            "page": pi,
                            "texttrace_index": ti,
                            "seqno": span["seqno"],
                            "mapping": "high-level trace; not an exact operator mapping",
                        },
                    )
                )
            for ii, item in enumerate(page.get_image_info(xrefs=True)):
                out.objects.append(
                    ImageObject(
                        id=f"p{pi}:image{ii}",
                        object_type="image",
                        page_index=pi,
                        bbox=tuple(fitz.Rect(item["bbox"]) * rotation),
                        xref=item["xref"],
                        transform=tuple(fitz.Matrix(item["transform"]) * rotation),
                        source_reference={"xref": item["xref"]},
                    )
                )
            by_id = {obj.id: obj for obj in out.objects}
            for obj in out.objects:
                if obj.parent_id in by_id:
                    by_id[obj.parent_id].children.append(obj.id)
            pages.append(out)
    return Document(pages, sorted(set(warnings)), fonts, operator_count)
