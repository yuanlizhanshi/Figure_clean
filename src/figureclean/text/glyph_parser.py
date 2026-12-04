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
                    if text:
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


def parse_glyphs(data):
    result = []
    with pymupdf.open(stream=data, filetype="pdf") as doc, pikepdf.open(io.BytesIO(data)) as pdf:
        for pi, page in enumerate(doc):
            sources = source_glyphs(pdf.pages[pi])
            used = set()
            for source in sources:
                # PyMuPDF texttrace uses unrotated page space.
                source["position"] = tuple(pymupdf.Point(*source["origin"]) * page.transformation_matrix)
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
                    candidates = [
                        (math.dist(g.origin, s["position"]), i, s)
                        for i, s in enumerate(sources)
                        if i not in used and s["text"] == g.unicode_text and s["font"] == g.font_name
                    ]
                    candidates.sort(key=lambda a: a[0])
                    if (
                        candidates
                        and candidates[0][0] < 0.03
                        and (len(candidates) == 1 or candidates[1][0] - candidates[0][0] > 0.005)
                    ):
                        _, i, s = candidates[0]
                        used.add(i)
                        st = s["state"]
                        g.advance_width = s["advance"]
                        g.source_operator_id = s["operator"]
                        g.source_stream_id = s["scope"]
                        g.encoded_hex = s["encoded"]
                        g.resource_scope = s["scope"]
                        g.clip_context = st["clips"]
                        g.ctm = st["ctm"]
                        g.text_matrix = st["tm"]
                        g.text_state = {k: st[k] for k in ("size", "font", "Tc", "Tw", "Tz", "Ts", "TL")}
                        g.provenance_confidence = 1.0
                    result.append(g)
    return result
