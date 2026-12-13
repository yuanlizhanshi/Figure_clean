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
import os
from pathlib import Path
import re
import time

from fontTools.ttLib import TTFont
from lxml import etree
from PIL import Image, ImageChops
import pymupdf

from .native_ai import match_logical_svg, restore_text_continuity
from ..text.font_index import ALIAS_CANDIDATES, GENERIC_FALLBACKS
from ..text.glyph_parser import parse_glyphs
from ..text.standard_fonts import normalize_basefont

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


def font_family(font):
    return font["name"].getDebugName(16) or font["name"].getDebugName(1)


def font_style(font):
    return font["head"].macStyle & 3


class FontCatalog:
    """Explicit and discovered font files with per-character coverage checks."""

    def __init__(self, paths, *, audit_cache=None):
        self.fonts, self.audit = {}, []
        self.extend(paths, audit_cache=audit_cache)

    def extend(self, paths, *, audit_cache=None):
        """Load additional faces without reopening fonts already read for this panel."""
        from ..fonts import audited_font_metadata

        known = {item["path"] for item in self.audit}
        for path in paths:
            if str(path) in known:
                continue
            path = Path(path)
            try:
                data = path.read_bytes()
                font = TTFont(io.BytesIO(data))
            except (OSError, ValueError, KeyError):
                continue
            metadata = audited_font_metadata(font, path, data, audit_cache)
            ps = metadata["postscript"]
            if ps in self.fonts:
                continue
            self.fonts[ps] = font
            self.audit.append(metadata)

    def _covers(self, key, characters):
        cmap = self.fonts[key].getBestCmap() or {}
        return all(ord(character) in cmap for character in characters if character)

    def _keys(self, name):
        normalized = normalize_basefont(name)
        keys = [normalized]
        keys.extend(ALIAS_CANDIDATES.get(normalized, ()))
        keys.extend(ALIAS_CANDIDATES.get(name, ()))
        keys.extend(GENERIC_FALLBACKS)
        result = []
        for key in keys:
            if key in self.fonts and key not in result:
                result.append(key)
        return result

    def find_face(self, name, characters, style=None):
        """Return the first available face covering every character."""
        characters = [character for character in characters if character]
        for key in self._keys(name):
            if style is not None and font_style(self.fonts[key]) != style:
                continue
            if self._covers(key, characters):
                return key
        return None

    def character(self, glyph):
        characters = list(glyph.unicode_text or "")
        if not characters:
            raise ValueError("A source glyph must carry at least one character")
        font = self.fonts.get(glyph.font_name)
        if font is None:
            raise KeyError(f"Missing original font: {glyph.font_name}")
        cmap = font.getBestCmap() or {}
        if any(ord(character) not in cmap for character in characters):
            raise ValueError(f"Missing {glyph.unicode_text!r} in {glyph.font_name}")
        key = glyph.font_name
        # Use the full font cmap, never the PDF subset glyph index.
        names = [cmap[ord(character)] for character in characters]
        advance = sum(font["hmtx"][name][0] for name in names) / font["head"].unitsPerEm * glyph.font_size
        flags = font["head"].macStyle
        return dict(
            family=font_family(font),
            italic=bool(flags & 2),
            bold=bool(flags & 1),
            gid=font.getGlyphID(names[0]),
            advance=advance,
            face=key,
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
            source_key = (
                g.font_name
                if g.font_name in catalog.fonts
                else catalog.find_face(g.font_name, g.unicode_text)
            )
            source = catalog.fonts.get(source_key)
            if source is None:
                raise ValueError(f"Missing original font for style mapping: {g.font_name}")
            style = font_style(source)
            matches = sorted(
                ps
                for ps, f in catalog.fonts.items()
                if font_family(f).casefold() == family.casefold() and font_style(f) == style
            )
            if not matches:
                raise ValueError(f"Missing exact font family/style: {family}, style={style}")
            g.font_name = matches[0]
            run.font_name = g.font_name
    return changed


def resolve_missing_fonts(obj, catalog, family, styles, policy=None):
    """Resolve only unavailable faces, checking every character before writing."""
    from ..fonts import FontResolutionConfig

    policy = (
        FontResolutionConfig(**policy)
        if policy
        else FontResolutionConfig(
            strategy="character_level_fallback" if family else "strict_original", family=family or "Arial"
        )
    )
    family = policy.family
    changed = copy.deepcopy(obj)
    substitutions = []
    for glyph, run in zip(changed.glyphs, changed.runs):
        original = catalog.fonts.get(glyph.font_name)
        covered = original is not None and all(
            ord(char) in (original.getBestCmap() or {}) for char in glyph.unicode_text
        )
        if covered and policy.strategy != "user_selected_font":
            continue
        if policy.strategy == "strict_original":
            raise ValueError(f"Missing exact original font: {glyph.font_name}")
        if glyph.font_name not in styles:
            raise ValueError(f"Missing PDF style evidence for font: {glyph.font_name}")
        style = styles[glyph.font_name]
        characters = [char for char in glyph.unicode_text if char]

        def covers(face):
            cmap = face.getBestCmap() or {}
            return all(ord(char) in cmap for char in characters)

        family_faces = sorted(
            name
            for name, face in catalog.fonts.items()
            if font_family(face).casefold() == family.casefold()
            and font_style(face) == style
            and covers(face)
        )
        if policy.strategy == "user_selected_font":
            candidates = family_faces
        else:
            alias_faces = [
                name
                for name in catalog._keys(glyph.font_name)
                if font_style(catalog.fonts[name]) == style and covers(catalog.fonts[name])
            ]
            generic_faces = [
                name
                for name in GENERIC_FALLBACKS
                if name in catalog.fonts
                and font_style(catalog.fonts[name]) == style
                and covers(catalog.fonts[name])
            ]
            candidates = []
            for name in family_faces + alias_faces + generic_faces:
                if name not in candidates:
                    candidates.append(name)
        if not candidates:
            raise ValueError(f"No {family} face covers {glyph.unicode_text!r}, style={style}")
        chosen = candidates[0]
        face = catalog.fonts[chosen]
        cmap = face.getBestCmap()
        advance = sum(face["hmtx"][cmap[ord(char)]][0] for char in glyph.unicode_text)
        advance = advance / face["head"].unitsPerEm * glyph.font_size
        difference = None if glyph.advance_width is None else advance - glyph.advance_width
        if policy.strategy == "metric_compatible_substitution" and (
            difference is None or abs(difference) > policy.maximum_advance_difference_em * glyph.font_size
        ):
            raise ValueError(f"Font {chosen} has no verified compatible advance for {glyph.unicode_text!r}")
        if chosen == glyph.font_name:
            continue
        substitutions.append(
            dict(
                source_font=glyph.font_name,
                target_font=chosen,
                glyph_id=glyph.id,
                character=glyph.unicode_text,
                reason=(
                    "user-selected font"
                    if policy.strategy == "user_selected_font"
                    else "original face unavailable"
                    if original is None
                    else "original glyph unavailable"
                ),
                strategy=policy.strategy,
                advance_difference_pt=difference,
                target_glyph_ids=[face.getGlyphID(cmap[ord(char)]) for char in glyph.unicode_text],
            )
        )
        glyph.font_name = run.font_name = chosen
    return changed, substitutions


def text_rgb(fill):
    values = tuple(float(value) for value in fill)
    if len(values) == 1:
        return values * 3
    if len(values) == 3:
        return values
    if len(values) == 4:
        c, m, y, k = values
        return ((1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k))
    raise ValueError(f"Unsupported text color space with {len(values)} channels")


def inferred_style(name):
    lowered = str(name).casefold()
    bold = any(token in lowered for token in ("bold", "black", "heavy", "semibold", "demi"))
    italic = any(token in lowered for token in ("italic", "oblique"))
    return int(bold) | (int(italic) << 1)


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
        color = text_rgb(g.fill)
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
        if m.get("transform") or m.get("mask") or m.get("filter"):
            continue
        mask_style = dict(part.split(":", 1) for part in (m.get("style") or "").split(";") if ":" in part)
        if set(mask_style) - {"image-rendering"}:
            continue
        if any(
            mask.get(k, default) != image.get(k, default)
            for k, default in [("x", "0"), ("y", "0"), ("width", ""), ("height", "")]
        ):
            continue
        gray = decode_image(m)
        if gray.mode != "L":
            continue
        if gray.getextrema() == (255, 255):
            del image.attrib["mask"]
            changes.append(dict(id=image.get("id"), mask=mask.get("id"), kind="opaque_mask_dropped"))
            if not root.xpath("//*[@mask=$ref]", ref=ref):
                mask.getparent().remove(mask)
            continue
        rgb = decode_image(image)
        if rgb.size != gray.size:
            continue
        rgba = rgb.convert("RGBA")
        before = rgba.tobytes()
        alpha = ImageChops.multiply(rgba.getchannel("A"), gray)
        rgba.putalpha(alpha)
        buf = io.BytesIO()
        # PNG is lossless; a low compression level preserves pixels while
        # avoiding minutes of zlib work on multi-megapixel poster rasters.
        rgba.save(buf, format="PNG", compress_level=int(os.environ.get("FIGURECLEAN_PNG_COMPRESS", "1")))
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
        knockout = node.get("data-figureclean-pdf-knockout") == "true"
        group = etree.Element(
            f"{{{SVG}}}g",
            id=ident + "-paint",
            nsmap={"proof": "urn:x-proof:document:1"} if knockout else None,
        )
        group.set("opacity", p.get("opacity", "1"))
        if knockout:
            group.set("{urn:x-proof:document:1}knockout", "on")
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
        if float(p.get("opacity", 1)) == 1 and not knockout:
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
                knockout=knockout,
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
            if (
                p.get("stroke", "none") != "none"
                and source.get("width") is None
                and (
                    prior
                    or p.get("fill") != "#ffffff"
                    or p.get("stroke") != "#ffffff"
                    or source.get("seqno") != 0
                    or source.get("fill") not in ([1, 1, 1], (1, 1, 1))
                )
            ):
                # Unknown stroke extent must block background deletion, not be guessed.
                prior.append(None)
                continue
            pad = (source["width"] or 0) / 2 if p.get("stroke", "none") != "none" else 0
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
    fallback_font_family=None,
    font_resolution=None,
    timings=None,
):
    timings = {} if timings is None else timings
    started = time.perf_counter()
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    if len(doc) != 1:
        raise ValueError("This experimental adapter requires one page")
    page = doc[0]
    mark = time.perf_counter()
    glyphs = parse_glyphs(pdf_bytes)
    timings["parse_glyphs"] = round(time.perf_counter() - mark, 4)
    mark = time.perf_counter()
    objects, failures = match_logical_svg(logical_svg, glyphs)
    objects, logical_repairs = restore_text_continuity(objects, glyphs)
    timings["match_logical_svg"] = round(time.perf_counter() - mark, 4)
    membership = [g.id for obj in objects for g in obj.glyphs]
    used = set(membership)
    unmatched = [
        dict(id=g.id, text=g.unicode_text, origin=g.origin, font=g.font_name)
        for g in glyphs
        if g.id not in used
    ]
    unmatched_whitespace = [g for g in unmatched if g["text"].isspace()]
    unmatched = [g for g in unmatched if not g["text"].isspace()]
    if failures or unmatched or len(membership) != len(used):
        details = dict(
            failures=failures, unmatched=unmatched, duplicate_membership=len(membership) - len(used)
        )
        raise ValueError(f"Incomplete SI membership: {details}")
    root = etree.parse(str(logical_svg)).getroot()
    # Materialize source-verified splits before replacing SI text with native geometry.
    split_groups = {}
    for obj in objects:
        if len(obj.source_frame_ids) == 1 and obj.id != obj.source_frame_ids[0]:
            split_groups.setdefault(obj.source_frame_ids[0], []).append(obj)
    for ident, parts in split_groups.items():
        for node in root.xpath("//*[@id=$ident]", ident=ident):
            parent = node.getparent()
            index = parent.index(node)
            for offset, obj in enumerate(parts):
                placeholder = etree.Element(node.tag, attrib=dict(node.attrib))
                placeholder.set("id", obj.id)
                parent.insert(index + offset, placeholder)
            parent.remove(node)
        logical_repairs.append(
            dict(id=ident, members=[obj.id for obj in parts], kind="source_verified_si_span_split")
        )
    for repair in logical_repairs:
        if repair["kind"] == "source_verified_si_span_split":
            continue
        for ident in repair["members"][1:]:
            for node in root.xpath("//*[@id=$ident]", ident=ident):
                node.getparent().remove(node)
    mark = time.perf_counter()
    catalog = FontCatalog(font_paths)
    timings["font_catalog"] = round(time.perf_counter() - mark, 4)
    mark = time.perf_counter()
    votes, style_conflicts = {}, {}
    for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)[
        "blocks"
    ]:
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                style = int(bool(span["flags"] & 16)) | (int(bool(span["flags"] & 2)) << 1)
                counts = votes.setdefault(span["font"], {})
                counts[style] = counts.get(style, 0) + 1
    styles = {name: max(counts, key=counts.get) for name, counts in votes.items()}
    for name, counts in votes.items():
        if len(counts) > 1:
            style_conflicts[name] = dict(sorted(counts.items()))
    font_style_inferred = {}
    for obj in objects:
        for glyph in obj.glyphs:
            if glyph.font_name not in styles:
                styles[glyph.font_name] = inferred_style(glyph.font_name)
                font_style_inferred[glyph.font_name] = {
                    "style": styles[glyph.font_name],
                    "source": "font name heuristic",
                }
    timings["style_scan"] = round(time.perf_counter() - mark, 4)
    scene = dict(
        page_size=list(page.rect)[2:],
        source_pdf_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
        logical_svg_sha256=hashlib.sha256(Path(logical_svg).read_bytes()).hexdigest(),
        fonts=catalog.audit,
        texts=[],
        graphics=[],
        conversions=[],
        logical_repairs=logical_repairs,
        omitted_source_whitespace=unmatched_whitespace,
        font_substitutions=[],
        font_style_conflicts=style_conflicts,
        font_style_inferred=font_style_inferred,
        text_policy="vector_outline" if not glyphs else "native_text",
    )
    by_id = {o.id: o for o in objects}
    mark = time.perf_counter()
    drawings, transparency_groups = [], {}
    for drawing in page.get_drawings(extended=True):
        level = drawing.get("level", 0)
        transparency_groups = {depth: group for depth, group in transparency_groups.items() if depth < level}
        if drawing["type"] == "group":
            transparency_groups[level] = drawing
        elif drawing["type"] in ("f", "s", "fs"):
            closest = transparency_groups[max(transparency_groups)] if transparency_groups else {}
            drawing["atomic_knockout"] = drawing["type"] == "fs" and bool(closest.get("knockout"))
            drawings.append(drawing)
    images = page.get_image_info(xrefs=True)
    timings["drawings_images"] = round(time.perf_counter() - mark, 4)
    # Index all four bounds, not occupied area. Dense scatter markers otherwise
    # share a large bucket and force quadratic Python distance comparisons.
    from scipy.spatial import cKDTree

    bounds_index = cKDTree([tuple(d["rect"]) for d in drawings]) if drawings else None
    node_start = time.perf_counter()
    for z, node in enumerate(list(root)):
        ident = node.get("id")
        if node.tag == f"{{{SVG}}}text":
            obj = by_id[ident]
            resolved, substitutions = resolve_missing_fonts(
                obj, catalog, fallback_font_family, styles, font_resolution
            )
            scene["font_substitutions"].extend(dict(text_id=ident, **item) for item in substitutions)
            styled = configured_text(resolved, catalog, font, min_font_size, max_font_size)
            edited = any(
                a.font_name != b.font_name or a.font_size != b.font_size
                # Automatic fallback must not collapse source gaps reserved for
                # independently recovered scripts or formula components.
                for a, b in zip(resolved.glyphs, styled.glyphs)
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
                from ..layout import svg_bounds

                physical_bounds = svg_bounds(node)
                if physical_bounds:
                    x0, y0, x1, y1 = physical_bounds
                    tolerance = 0.002
                    candidates = (
                        bounds_index.query_ball_point(physical_bounds, tolerance, p=float("inf"))
                        if bounds_index is not None
                        else []
                    )
                    distances = [
                        (max(abs(a - b) for a, b in zip(physical_bounds, drawings[i]["rect"])), i)
                        for i in candidates
                    ]
                    matches = [(distance, i) for distance, i in distances if distance < tolerance]
                    if len(matches) == 1:
                        distance, index = matches[0]
                        d = drawings[index]
                        if d["atomic_knockout"]:
                            node.set("data-figureclean-pdf-knockout", "true")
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
                            bbox_error=distance,
                            atomic_knockout=d["atomic_knockout"],
                        )
                        # SVG import rounds RGB to eight-bit channels. Restore
                        # source precision only for an unambiguous matching path
                        # whose imported paint agrees within that quantization.
                        from PIL import ImageColor

                        for property_name, source_color in (("fill", d["fill"]), ("stroke", d["color"])):
                            imported_color = properties(node).get(property_name, "none")
                            if source_color is None or len(source_color) != 3:
                                continue
                            try:
                                imported_rgb = ImageColor.getrgb(imported_color)
                            except ValueError:
                                continue
                            if (
                                len(imported_rgb) == 3
                                and 1e-9
                                < max(abs(a / 255 - b) for a, b in zip(imported_rgb, source_color))
                                <= 1 / 255
                            ):
                                node.set(
                                    "data-figureclean-" + property_name + "-rgb",
                                    " ".join(f"{value:.12g}" for value in source_color),
                                )
                                scene["conversions"].append(
                                    dict(
                                        kind="source_rgb_precision_recorded",
                                        id=ident,
                                        paint=property_name,
                                        source_drawing=index,
                                    )
                                )
            elif len(images) == 1:
                item["pdf_source"] = {k: v for k, v in images[0].items() if k != "digest"}
            scene["graphics"].append(item)
    timings["nodes"] = round(time.perf_counter() - node_start, 4)
    mark = time.perf_counter()
    if remove_backgrounds:
        scene["conversions"] += remove_unoccluding_white_panels(root, scene)
    timings["white_panels"] = round(time.perf_counter() - mark, 4)
    for node in root:
        # PDF import rounds this uniform scale to six digits. Restore the unit conversion.
        if re.fullmatch(r"scale\(1\.33333(?:,?\s*1\.33333)?\)", node.get("transform", "")):
            node.set("transform", f"scale({PX:.15g})")
    root.set("width", f"{page.rect.width:.12g}pt")
    root.set("height", f"{page.rect.height:.12g}pt")
    root.set("viewBox", f"0 0 {page.rect.width * PX:.15g} {page.rect.height * PX:.15g}")
    mark = time.perf_counter()
    scene["conversions"] += fold_image_masks(root)
    timings["fold_image_masks"] = round(time.perf_counter() - mark, 4)
    mark = time.perf_counter()
    scene["conversions"] += split_paint_alpha(root)
    timings["split_paint_alpha"] = round(time.perf_counter() - mark, 4)
    width, height = canvas_width or page.rect.width, canvas_height or page.rect.height
    if width < page.rect.width or height < page.rect.height:
        raise ValueError("Canvas must not be smaller than the original page; cropping is not supported")
    root.set("width", f"{width:.12g}pt")
    root.set("height", f"{height:.12g}pt")
    root.set("viewBox", f"0 0 {width * PX:.15g} {height * PX:.15g}")
    scene["output_page_size"] = [width, height]
    mark = time.perf_counter()
    Path(output_svg).write_bytes(etree.tostring(root, xml_declaration=True, encoding="utf-8"))
    timings["write_svg"] = round(time.perf_counter() - mark, 4)
    scene["output_svg_sha256"] = hashlib.sha256(Path(output_svg).read_bytes()).hexdigest()
    timings["total"] = round(time.perf_counter() - started, 4)
    scene["timings"] = timings
    return scene
