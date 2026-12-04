"""Continuous SVG text with editable styled tspans and self-contained fonts."""

import base64
import io
from dataclasses import replace

import pymupdf
from fontTools.ttLib import TTFont
from lxml import etree

from .typography import layout_groups, resolve_font

NS = "http://www.w3.org/2000/svg"


def prepare(data, page_index, config):
    with pymupdf.open(stream=data, filetype="pdf") as source:
        doc = pymupdf.open()
        doc.insert_pdf(source, from_page=page_index, to_page=page_index)
        rotation = doc[0].rotation
        doc[0].set_rotation(0)
        blob = doc.tobytes()
        embedded = {}
        for font in doc[0].get_fonts(full=True):
            content = doc.extract_font(font[0])[3]
            if content:
                embedded[font[3].split("+")[-1]] = content
    groups, _ = layout_groups(blob, replace(config, global_font=None, min_font_size=None, max_font_size=None))
    faces = {}
    for group in groups:
        for char in group["chars"]:
            name = char["font"]
            if name in faces:
                continue
            font = resolve_font(None, name, embedded)
            try:
                with TTFont(io.BytesIO(font.buffer)) as tt:
                    family = tt["name"].getDebugName(1) or font.name
            except Exception:
                family = font.name
            faces[name] = dict(
                family=family,
                style="italic" if font.is_italic else "normal",
                weight="700" if font.is_bold else "400",
                data=font.buffer,
            )
    return groups, faces, rotation, doc[0].rect.width, doc[0].rect.height


def embed_fonts(root, faces):
    style = etree.SubElement(root, "{" + NS + "}style")
    style.text = "\n".join(
        '@font-face{font-family:"'
        + f["family"].replace('"', "")
        + '";font-style:'
        + f["style"]
        + ";font-weight:"
        + f["weight"]
        + ";src:url(data:font/ttf;base64,"
        + base64.b64encode(f["data"]).decode()
        + ")}"
        for f in faces.values()
    )


def merge_semantic(root, groups, faces, rotation, width, height):
    # Move the original tspans rather than recomputing coordinates: browsers
    # round glyph transforms differently when the translation is factored out.
    import re

    texts = list(root.findall(".//{*}text"))
    count = 0
    for group in groups:
        if group["kind"] == "text":
            continue
        content = "".join(c["text"] for c in group["chars"])
        first = group["chars"][0]
        for i, node in enumerate(texts):
            if node.getparent() is None or not len(node):
                continue
            span = node[0]
            values = re.findall(r"[-+]?(?:[0-9]*[.])?[0-9]+(?:[eE][-+]?[0-9]+)?", node.get("transform", ""))
            if len(values) != 6:
                continue
            point = pymupdf.Point(
                float(span.get("x", "0").split()[0]), float(span.get("y", "0").split()[0])
            ) * pymupdf.Matrix(*map(float, values))
            if abs(point.x - first["x"]) > 0.02 or abs(point.y - first["y"]) > 0.02:
                continue
            members = []
            joined = ""
            for item in texts[i:]:
                if item.getparent() is not node.getparent() or item.get("transform") != node.get("transform"):
                    break
                joined += "".join(item.itertext())
                members.append(item)
                if joined == content:
                    break
                if not content.startswith(joined):
                    break
            if joined != content or len(members) < 2:
                continue
            for item in members:
                for child in list(item):
                    for key in ("font-family", "font-size", "fill", "stroke", "opacity"):
                        if key in item.attrib:
                            child.set(key, item.get(key))
                    child.set("font-style", item.get("font-style", "normal"))
                    child.set("font-weight", item.get("font-weight", "normal"))
                    if item is not node:
                        node.append(child)
                if item is not node:
                    item.getparent().remove(item)
            node.set("data-figureclean-kind", group["kind"])
            count += 1
            break
    return count
