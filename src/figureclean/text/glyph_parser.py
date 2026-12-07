"""Glyph geometry plus explicit source provenance; unsupported links stay unknown."""

from dataclasses import dataclass, field
import copy
import io
import math
import pikepdf
import pymupdf
from ..parsers.graphics_state import multiply, point
from .font_metrics import width_table, unicode_map

IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


@dataclass
class Glyph:
    id: int
    page: int
    unicode_text: str
    glyph_id: int
    font_name: str
    font_size: float
    origin: tuple
    bbox: tuple
    direction: tuple
    fill: tuple
    opacity: float
    draw_order: int
    advance_width: float | None = None
    source_operator_id: int | None = None
    source_stream_id: str | None = None
    encoded_hex: str | None = None
    resource_scope: str | None = None
    clip_context: tuple = ()
    ctm: tuple | None = None
    text_matrix: tuple | None = None
    text_state: dict = field(default_factory=dict)
    provenance_confidence: float = 0.0
    unicode_source: str | None = None


def source_glyphs(page):
    found = []

    def walk(stream, resources, scope, initial, ancestry=()):
        state = dict(
            ctm=initial,
            tm=IDENTITY,
            lm=IDENTITY,
            size=0.0,
            font=None,
            Tc=0.0,
            Tw=0.0,
            Tz=100.0,
            Ts=0.0,
            TL=0.0,
            clips=(),
        )
        stack = []
        for index, item in enumerate(pikepdf.parse_content_stream(stream)):
            if not hasattr(item, "operator"):
                continue
            op = str(item.operator)
            a = item.operands
            if op == "q":
                stack.append(copy.copy(state))
            elif op == "Q":
                if stack:
                    state = stack.pop()
            elif op == "cm":
                state["ctm"] = multiply(state["ctm"], tuple(map(float, a)))
            elif op == "BT":
                state["tm"] = state["lm"] = IDENTITY
            elif op == "Tf":
                state["font"] = str(a[0])
                state["size"] = float(a[1])
            elif op in ("Tc", "Tw", "Tz", "Ts", "TL"):
                state[op] = float(a[0])
            elif op == "Tm":
                state["tm"] = state["lm"] = tuple(map(float, a))
            elif op in ("Td", "TD", "T*", "'", '"'):
                if op in ("'", '"', "T*"):
                    dx, dy = 0.0, -state["TL"]
                else:
                    dx, dy = map(float, a)
                if op == "TD":
                    state["TL"] = -dy
                state["lm"] = multiply(state["lm"], (1, 0, 0, 1, dx, dy))
                state["tm"] = state["lm"]
                if op == '"':
                    state["Tw"], state["Tc"] = float(a[0]), float(a[1])
            elif op in ("W", "W*"):
                state["clips"] += ((scope, index),)
            elif op == "Do":
                obj = resources.get("/XObject", {}).get(a[0])
                if obj is not None and obj.get("/Subtype") == "/Form" and obj.objgen not in ancestry:
                    walk(
                        obj,
                        obj.get("/Resources", resources),
                        scope + "/" + str(a[0]),
                        multiply(state["ctm"], tuple(map(float, obj.get("/Matrix", IDENTITY)))),
                        ancestry + (obj.objgen,),
                    )
            if op not in ("Tj", "TJ", "'", '"'):
                continue
            font = resources.get("/Font", {}).get(state["font"])
            if font is None:
                continue
            metrics = width_table(font)
            if metrics is None:
                continue
            widths, default, step = metrics
            mapping = unicode_map(font)
            values = list(a[0]) if op == "TJ" else [a[-1]]
            for value in values:
                if not isinstance(value, pikepdf.String):
                    shift = -float(value) / 1000 * state["size"] * state["Tz"] / 100
                    state["tm"] = multiply(state["tm"], (1, 0, 0, 1, shift, 0))
                    continue
                raw = bytes(value)
                for j in range(0, len(raw), step):
                    code = int.from_bytes(raw[j : j + step], "big")
                    width = widths.get(code, default)
                    if width is None:
                        break
                    transform = multiply(state["ctm"], state["tm"])
                    origin = point(transform, 0, state["Ts"])
                    advance = width / 1000 * state["size"] * state["Tz"] / 100
                    text = mapping.get(code)
                    # Keep unmapped source glyphs: a later position-based pass
                    # can still recover provenance for CID fonts without ToUnicode.
                    found.append(
                        dict(
                            text=text,
                            origin=origin,
                            font=str(font.get("/BaseFont", "")).lstrip("/").split("+")[-1],
                            advance=advance * math.hypot(transform[0], transform[1]),
                            operator=index,
                            scope=scope,
                            encoded=raw[j : j + step].hex(),
                            state=copy.copy(state),
                        )
                    )
                    shift = (
                        (
                            width / 1000 * state["size"]
                            + state["Tc"]
                            + (state["Tw"] if step == 1 and code == 32 else 0)
                        )
                        * state["Tz"]
                        / 100
                    )
                    state["tm"] = multiply(state["tm"], (1, 0, 0, 1, shift, 0))

    walk(page, page.get("/Resources", {}), "page", IDENTITY)
    return found


def _nearest(candidates, origin, used):
    """Closest unused source; ambiguous near-ties are rejected like before."""
    best = second = None
    for index, source in candidates:
        if index in used:
            continue
        distance = math.dist(origin, source["position"])
        if best is None or distance < best[0]:
            second, best = best, (distance, index, source)
        elif second is None or distance < second[0]:
            second = (distance, index, source)
    if best is None or best[0] >= 0.03:
        return None
    if second is not None and second[0] - best[0] <= 0.005:
        return None
    return best


def _attach(glyph, source, confidence, unicode_source):
    state = source["state"]
    glyph.advance_width = source["advance"]
    glyph.source_operator_id = source["operator"]
    glyph.source_stream_id = source["scope"]
    glyph.encoded_hex = source["encoded"]
    glyph.resource_scope = source["scope"]
    glyph.clip_context = state["clips"]
    glyph.ctm = state["ctm"]
    glyph.text_matrix = state["tm"]
    glyph.text_state = {k: state[k] for k in ("size", "font", "Tc", "Tw", "Tz", "Ts", "TL")}
    glyph.provenance_confidence = confidence
    glyph.unicode_source = unicode_source


def parse_glyphs(data):
    result = []
    with pymupdf.open(stream=data, filetype="pdf") as doc, pikepdf.open(io.BytesIO(data)) as pdf:
        for pi, page in enumerate(doc):
            sources = source_glyphs(pdf.pages[pi])
            typed, untyped = {}, {}
            for index, source in enumerate(sources):
                # PyMuPDF texttrace uses unrotated page space.
                source["position"] = tuple(pymupdf.Point(*source["origin"]) * page.transformation_matrix)
                if source["text"] is None:
                    untyped.setdefault(source["font"], []).append((index, source))
                else:
                    typed.setdefault((source["text"], source["font"]), []).append((index, source))
            used = set()
            pending = []
            for span in page.get_texttrace():
                for char in span["chars"]:
                    g = Glyph(
                        len(result),
                        pi,
                        chr(char[0]),
                        char[1],
                        span["font"],
                        span["size"],
                        tuple(char[2]),
                        tuple(char[3]),
                        tuple(span["dir"]),
                        tuple(span["color"]) if isinstance(span["color"], tuple) else (span["color"],),
                        span["opacity"],
                        span["seqno"],
                    )
                    match = _nearest(typed.get((g.unicode_text, g.font_name), ()), g.origin, used)
                    if match:
                        distance, index, source = match
                        used.add(index)
                        _attach(g, source, 1.0, "parsed")
                    else:
                        pending.append(g)
                    result.append(g)
            # CID fonts without ToUnicode still have exact positions; recover
            # paint/encoding provenance without inventing a Unicode mapping.
            for g in pending:
                match = _nearest(untyped.get(g.font_name, ()), g.origin, used)
                if match:
                    distance, index, source = match
                    used.add(index)
                    _attach(g, source, 0.5, "trace")
    return result
