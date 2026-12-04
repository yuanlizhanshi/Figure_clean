"""Experimental geometry adapter: SI membership, original PDF glyph geometry.

No Adobe dependency. This deliberately accepts a narrow, checked subset of SVG;
unknown masks/paint effects are retained for the writer to reject, never erased.
PROOF and Scientific Inkscape remain the writer and logical text parser.
"""

import base64
import copy
from dataclasses import asdict
import hashlib
import io
from pathlib import Path
import re

from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib.path import parse_path
from fontTools.ttLib import TTFont
from lxml import etree
from PIL import Image, ImageChops
import pymupdf

from .native_ai import match_logical_svg
from ..text.glyph_parser import parse_glyphs

SVG = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
PX = 4 / 3


def properties(node):
    result = dict(node.attrib)
    result.update(dict(part.split(":", 1) for part in node.get("style", "").split(";") if ":" in part))
    return result


def set_properties(node, **values):
    style = dict(part.split(":", 1) for part in node.get("style", "").split(";") if ":" in part)
    for key, value in values.items():
        key = key.replace("_", "-")
        node.attrib.pop(key, None)
        style[key] = str(value)
    node.set("style", ";".join(f"{k}:{v}" for k, v in style.items()))


class FontCatalog:
    """Explicit font files only: a missing PostScript face is a hard error."""

    def __init__(self, paths):
        self.fonts, self.audit = {}, []
        for path in paths:
            path = Path(path)
            font = TTFont(path)
            ps = font["name"].getDebugName(6)
            self.fonts[ps] = font
            self.audit.append(
                dict(
                    postscript=ps,
                    path=str(path),
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    version=font["name"].getDebugName(5),
                    upem=font["head"].unitsPerEm,
                    glyphs=font["maxp"].numGlyphs,
                )
            )

    def character(self, glyph):
        font = self.fonts[glyph.font_name]
        if len(glyph.unicode_text) != 1:
            raise ValueError("One source character per shaped glyph is required by this adapter")
        name = font.getBestCmap().get(ord(glyph.unicode_text))
        if name is None:
            raise ValueError(f"Missing {glyph.unicode_text!r} in {glyph.font_name}")
        # Use the full font cmap, never the PDF subset glyph index.
        advance = font["hmtx"][name][0] / font["head"].unitsPerEm * glyph.font_size
        family = font["name"].getDebugName(16) or font["name"].getDebugName(1)
        flags = font["head"].macStyle
        return dict(
            family=family,
            italic=bool(flags & 2),
            bold=bool(flags & 1),
            gid=font.getGlyphID(name),
            advance=advance,
        )


def configured_text(obj, catalog, family=None, minimum=None, maximum=None):
    """Adjust body runs; scripts retain their ratio to the nearest body run."""
    changed = copy.deepcopy(obj)
    body = [i for i, r in enumerate(obj.runs) if abs(r.baseline_shift) < 0.01]
    if not body:
        body = [max(range(len(obj.glyphs)), key=lambda i: obj.glyphs[i].font_size)]
    for i, (g, run) in enumerate(zip(changed.glyphs, changed.runs)):
        anchor = i if i in body else min(body, key=lambda j: abs(j - i))
        base = obj.glyphs[anchor].font_size
        target = max(minimum or base, base) if minimum else base
        target = min(maximum, target) if maximum else target
        ratio = target / base
        g.font_size *= ratio
        run.font_size = g.font_size
        run.baseline_shift *= ratio
        if family:
            source = catalog.fonts.get(g.font_name)
            if source is None:
                raise ValueError(f"Missing original font for style mapping: {g.font_name}")
            style = source["head"].macStyle & 3
            matches = [
                ps
                for ps, f in catalog.fonts.items()
                if (f["name"].getDebugName(16) or f["name"].getDebugName(1)).casefold() == family.casefold()
                and f["head"].macStyle & 3 == style
            ]
            if not matches:
                raise ValueError(f"Missing exact font family/style: {family}, style={style}")
            g.font_name = matches[0]
            run.font_name = g.font_name
    return changed


def text_node(obj, catalog, reflow=False):
    node = etree.Element(f"{{{SVG}}}text", id=obj.id)
    first = obj.glyphs[0]
    node.set(
        "transform",
        f"translate({first.origin[0] * PX:.12g},{first.origin[1] * PX:.12g}) rotate({-obj.rotation:.12g})",
    )
    node.set("x", "0")
    node.set("y", "0")
    node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    node.set(
        "style", "text-anchor:start;font-variant-ligatures:none;font-feature-settings:'kern' 0;stroke:none"
    )
    dx, dy = first.direction
    predicted = 0.0
    audit = []
    for i, (g, run) in enumerate(zip(obj.glyphs, obj.runs)):
        font = catalog.character(g)
        target = (g.origin[0] - first.origin[0]) * dx + (g.origin[1] - first.origin[1]) * dy
        if not reflow and i + 1 < len(obj.glyphs):
            nxt = obj.glyphs[i + 1]
            next_target = (nxt.origin[0] - first.origin[0]) * dx + (nxt.origin[1] - first.origin[1]) * dy
            tracking = round((next_target - predicted - font["advance"]) / g.font_size * 1000)
        else:
            tracking = 0
        if not -1000 <= tracking <= 10000:
            raise ValueError(f"Tracking out of writer range: {obj.id} character {i}")
        span = etree.SubElement(node, f"{{{SVG}}}tspan")
        span.text = g.unicode_text
        color = g.fill if len(g.fill) == 3 else g.fill * 3
        if len(color) != 3:
            raise ValueError("Only explicit RGB/gray source text colors are accepted")
        set_properties(
            span,
            font_family=font["family"],
            font_size=f"{g.font_size * PX:.12g}px",
            font_style="italic" if font["italic"] else "normal",
            font_weight="bold" if font["bold"] else "normal",
            fill="rgb(" + ",".join(f"{c * 100:.9g}%" for c in color) + ")",
            opacity=f"{g.opacity:.12g}",
            baseline_shift=f"{run.baseline_shift * PX:.12g}px",
            letter_spacing=f"{tracking * g.font_size / 1000 * PX:.12g}px",
        )
        audit.append(
            dict(
                source_glyph=g.id,
                character=g.unicode_text,
                full_font_gid=font["gid"],
                subset_gid=g.glyph_id,
                source_origin=g.origin,
                font=g.font_name,
                size=g.font_size,
                baseline_shift=run.baseline_shift,
                tracking=tracking,
                predicted_origin_error=predicted - target,
            )
        )
        predicted += font["advance"] + tracking * g.font_size / 1000
    return node, audit


def decode_image(node):
    href = node.get(f"{{{XLINK}}}href") or node.get("href", "")
    if not href.startswith("data:image/png;base64,"):
        raise ValueError("Only embedded PNG mask/image pairs can be combined")
    return Image.open(io.BytesIO(base64.b64decode(href.split(",", 1)[1])))


def fold_image_masks(root):
    """Exact pointwise alpha multiplication for aligned, equal-size gray masks.

    The existing raster's pixels are retained; no vector object is rasterized.
    A mismatched transform, colored mask, or composite mask is left untouched.
    """
    changes = []
    for image in root.xpath("./svg:image[@mask]", namespaces={"svg": SVG}):
        ref = image.get("mask")
        if not ref.startswith("url(#"):
            continue
        masks = root.xpath("//*[@id=$id]", id=ref[5:-1])
        if len(masks) != 1:
            continue
        mask = masks[0]
        children = list(mask)
        if (
            mask.tag != f"{{{SVG}}}mask"
            or len(children) != 1
            or children[0].tag != f"{{{SVG}}}image"
            or mask.get("maskUnits") != "userSpaceOnUse"
        ):
            continue
        m = children[0]
        if any(
            m.get(k, default) != image.get(k, default)
            for k, default in [("x", "0"), ("y", "0"), ("width", ""), ("height", "")]
        ):
            continue
        if m.get("transform") or m.get("mask") or m.get("filter") or m.get("style"):
            continue
        if any(
            mask.get(k, default) != image.get(k, default)
            for k, default in [("x", "0"), ("y", "0"), ("width", ""), ("height", "")]
        ):
            continue
        rgb, gray = decode_image(image), decode_image(m)
        if rgb.size != gray.size or gray.mode != "L":
            continue
        rgba = rgb.convert("RGBA")
        before = rgba.tobytes()
        alpha = ImageChops.multiply(rgba.getchannel("A"), gray)
        rgba.putalpha(alpha)
        buf = io.BytesIO()
        rgba.save(buf, format="PNG")
        image.set(f"{{{XLINK}}}href", "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode())
        del image.attrib["mask"]
        changes.append(
            dict(
                id=image.get("id"),
                mask=mask.get("id"),
                kind="aligned_gray_mask_into_existing_raster_alpha",
                width=rgb.width,
                height=rgb.height,
                before_sha256=hashlib.sha256(before).hexdigest(),
                after_sha256=hashlib.sha256(rgba.tobytes()).hexdigest(),
                alpha_sha256=hashlib.sha256(alpha.tobytes()).hexdigest(),
                rgb_unchanged=True,
            )
        )
        # Unused definition only; never remove a mask still referenced elsewhere.
        if not root.xpath("//*[@mask=$ref]", ref=ref):
            mask.getparent().remove(mask)
    return changes


def split_paint_alpha(root):
    changes = []
    for index, node in enumerate(list(root.xpath('//*[local-name()="path"]'))):
        p = properties(node)
        fill, stroke = float(p.get("fill-opacity", 1)), float(p.get("stroke-opacity", 1))
        if fill == stroke == 1:
            continue
        if p.get("fill", "black") == "none" or p.get("stroke", "none") == "none":
            # Single paint can use object alpha without changing compositing.
            alpha = stroke if p.get("fill") == "none" else fill
            set_properties(node, opacity=float(p.get("opacity", 1)) * alpha, fill_opacity=1, stroke_opacity=1)
            changes.append(dict(id=node.get("id"), kind="single_paint_alpha", alpha=alpha))
            continue
        if p.get("paint-order", "normal") not in ("normal", "fill stroke markers") or p.get("filter"):
            continue
        ident = node.get("id", f"paint-{index}")
        group = etree.Element(f"{{{SVG}}}g", id=ident + "-paint")
        group.set("opacity", p.get("opacity", "1"))
        for suffix, alpha in [("fill", fill), ("stroke", stroke)]:
            part = copy.deepcopy(node)
            part.set("id", ident + "-" + suffix)
            set_properties(
                part,
                opacity=alpha,
                fill_opacity=1,
                stroke_opacity=1,
                **({"stroke": "none"} if suffix == "fill" else {"fill": "none"}),
            )
            group.append(part)
        parent = node.getparent()
        if float(p.get("opacity", 1)) == 1:
            # At unit opacity the wrapper has no compositing role.
            at = parent.index(node)
            parent.remove(node)
            for offset, part in enumerate(list(group)):
                parent.insert(at + offset, part)
        else:
            parent.replace(node, group)
        changes.append(
            dict(
                id=node.get("id"),
                kind="separate_fill_stroke_paints",
                fill_alpha=fill,
                stroke_alpha=stroke,
                original=dict(node.attrib),
                equivalent_order=["fill", "stroke"],
            )
        )
    return changes


def remove_unoccluding_white_panels(root, scene):
    """Remove white backplates only when no preceding nonwhite ink intersects.

    Bounds are conservative (including strokes and glyph metrics). This is the
    explicit white-canvas cleanup policy, not equivalence on arbitrary colored
    canvases. Unknown transforms/objects block removal.
    """
    graphics = {g["id"]: g for g in scene["graphics"]}
    texts = {t["id"]: t for t in scene["texts"]}
    prior, changes = [], []
    for node in list(root):
        ident = node.get("id")
        p = properties(node)
        if ident in texts:
            prior.extend(tuple(g["bbox"]) for g in texts[ident]["logical"]["glyphs"])
            continue
        item = graphics.get(ident)
        if item is None:
            if etree.QName(node).localname not in ("defs", "namedview", "metadata"):
                prior.append(None)
            continue
        source = item.get("pdf_source")
        if source and re.fullmatch(r"scale\(1\.33333(?:,?\s*1\.33333)?\)", node.get("transform", "")):
            if p.get("stroke", "none") != "none" and source.get("width") is None:
                # Unknown stroke extent must block background deletion, not be guessed.
                prior.append(None)
                continue
            pad = source["width"] / 2 if p.get("stroke", "none") != "none" else 0
            b = source["bounds"]
            bounds = (b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad)
            white = (
                p.get("fill") == "#ffffff"
                and p.get("stroke", "none") in ("none", "#ffffff")
                and float(p.get("opacity", 1)) == float(p.get("fill-opacity", 1)) == 1
            )
            overlap = any(
                a is None or (a[0] < bounds[2] and a[2] > bounds[0] and a[1] < bounds[3] and a[3] > bounds[1])
                for a in prior
            )
            if white and not overlap:
                root.remove(node)
                changes.append(
                    dict(
                        id=ident,
                        kind="unoccluding_white_panel_removed",
                        bounds=bounds,
                        reason="No preceding nonwhite ink overlaps conservative bounds; white-canvas cleanup",
                        source_drawing=source["drawing"],
                    )
                )
                continue
            prior.append(bounds)
        elif item["type"] == "image":
            # Image provenance populated from the original PDF, in page points.
            prior.append(tuple(item["pdf_source"]["bbox"]) if source else None)
        else:
            prior.append(None)
    return changes


def adapt(
    pdf_bytes,
    logical_svg,
    output_svg,
    font_paths,
    *,
    font=None,
    min_font_size=None,
    max_font_size=None,
    remove_backgrounds=True,
    canvas_width=None,
    canvas_height=None,
):
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    if len(doc) != 1:
        raise ValueError("This experimental adapter requires one page")
    page = doc[0]
    glyphs = parse_glyphs(pdf_bytes)
    objects, failures = match_logical_svg(logical_svg, glyphs)
    if failures or sum(len(o.glyphs) for o in objects) != len(glyphs):
        raise ValueError(f"Incomplete SI membership: {failures}")
    root = etree.parse(str(logical_svg)).getroot()
    catalog = FontCatalog(font_paths)
    scene = dict(
        page_size=list(page.rect)[2:],
        source_pdf_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
        logical_svg_sha256=hashlib.sha256(Path(logical_svg).read_bytes()).hexdigest(),
        fonts=catalog.audit,
        texts=[],
        graphics=[],
        conversions=[],
    )
    by_id = {o.id: o for o in objects}
    drawings = page.get_drawings()
    images = page.get_image_info(xrefs=True)
    for z, node in enumerate(list(root)):
        ident = node.get("id")
        if node.tag == f"{{{SVG}}}text":
            obj = by_id[ident]
            styled = configured_text(obj, catalog, font, min_font_size, max_font_size)
            edited = any(
                a.font_name != b.font_name or a.font_size != b.font_size
                for a, b in zip(obj.glyphs, styled.glyphs)
            )
            replacement, audit = text_node(styled, catalog, reflow=edited)
            root.replace(node, replacement)
            scene["texts"].append(
                dict(
                    id=ident,
                    draw_order=z,
                    logical=asdict(obj),
                    geometry=audit,
                    original_svg_attributes=dict(node.attrib),
                )
            )
        elif node.tag in (f"{{{SVG}}}path", f"{{{SVG}}}image"):
            item = dict(
                id=ident,
                draw_order=z,
                type=etree.QName(node).localname,
                attributes={k: v for k, v in node.attrib.items() if not k.endswith("href")},
            )
            if node.tag == f"{{{SVG}}}path":
                pen = BoundsPen(None)
                parse_path(node.get("d"), pen)
                if pen.bounds:
                    distances = [max(abs(a - b) for a, b in zip(pen.bounds, d["rect"])) for d in drawings]
                    index = min(range(len(distances)), key=distances.__getitem__)
                    if distances[index] < 0.002:
                        d = drawings[index]
                        item["pdf_source"] = dict(
                            drawing=index,
                            seqno=d["seqno"],
                            bounds=list(d["rect"]),
                            fill=d["fill"],
                            stroke=d["color"],
                            width=d["width"],
                            fill_opacity=d["fill_opacity"],
                            stroke_opacity=d["stroke_opacity"],
                            geometry=str(d["items"]),
                            bbox_error=distances[index],
                        )
            elif len(images) == 1:
                item["pdf_source"] = {k: v for k, v in images[0].items() if k != "digest"}
            scene["graphics"].append(item)
    if remove_backgrounds:
        scene["conversions"] += remove_unoccluding_white_panels(root, scene)
    for node in root:
        # PDF import rounds this uniform scale to six digits. Restore the unit conversion.
        if re.fullmatch(r"scale\(1\.33333(?:,?\s*1\.33333)?\)", node.get("transform", "")):
            node.set("transform", f"scale({PX:.15g})")
    root.set("width", f"{page.rect.width:.12g}pt")
    root.set("height", f"{page.rect.height:.12g}pt")
    root.set("viewBox", f"0 0 {page.rect.width * PX:.15g} {page.rect.height * PX:.15g}")
    scene["conversions"] += fold_image_masks(root)
    scene["conversions"] += split_paint_alpha(root)
    width, height = canvas_width or page.rect.width, canvas_height or page.rect.height
    if width < page.rect.width or height < page.rect.height:
        raise ValueError("Canvas must not be smaller than the original page; cropping is not supported")
    root.set("width", f"{width:.12g}pt")
    root.set("height", f"{height:.12g}pt")
    root.set("viewBox", f"0 0 {width * PX:.15g} {height * PX:.15g}")
    scene["output_page_size"] = [width, height]
    Path(output_svg).write_bytes(etree.tostring(root, xml_declaration=True, encoding="utf-8"))
    scene["output_svg_sha256"] = hashlib.sha256(Path(output_svg).read_bytes()).hexdigest()
    return scene
