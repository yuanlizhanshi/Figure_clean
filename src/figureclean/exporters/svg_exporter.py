"""DOM reconstruction validated independently using a local Chromium renderer."""

import copy
import io
import math
import re

import pymupdf as fitz
from lxml import etree
from PIL import Image

from ..parsers.svg_parser import parse_svg, stats
from ..parsers.font_parser import available_font_families
from ..validation.rendering import render_pdf
from ..validation.browser import launch_chromium
from ..validation.visual import compare_images


def serialize(root):
    return etree.tostring(root, encoding="utf-8", xml_declaration=True)


def _render(browser, data, width, height, dpi):
    scale = dpi / 72
    page = browser.new_page(
        viewport={"width": math.ceil(width * scale), "height": math.ceil(height * scale)},
        device_scale_factor=1,
    )
    page.route("**/*", lambda route: route.abort())
    svg = data.decode().replace("<?xml version='1.0' encoding='utf-8'?>", "")
    page.set_content(
        "<html><head><style>html,body{margin:0;background:white}svg{display:block;width:100vw;height:100vh}</style></head><body>"
        + svg
        + "</body></html>"
    )
    page.evaluate("document.fonts.ready")
    page.evaluate(
        "([w,h])=>{const s=document.querySelector('svg');s.style.width=w+'px';s.style.height=h+'px'}",
        [width * scale, height * scale],
    )
    image = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
    page.close()
    return image


def _simplify_groups(root):
    count = 0
    for node in reversed(list(root.iter())):
        if not isinstance(node.tag, str) or etree.QName(node).localname != "g" or node.attrib:
            continue
        parent = node.getparent()
        if parent is None:
            continue
        index = parent.index(node)
        for child in list(node):
            parent.insert(index, child)
            index += 1
        parent.remove(node)
        count += 1
    return count


def _prune_defs(root):
    # Dependency-aware reachability; retain definitions referenced by other live definitions.
    defs = root.findall("{*}defs")
    ids = {node.get("id"): node for d in defs for node in d if node.get("id")}

    def refs(nodes):
        found = set()
        for node in nodes:
            for desc in node.iter():
                for value in desc.attrib.values():
                    if value.startswith("#") and value[1:] in ids:
                        found.add(value[1:])
                    found.update(ident for ident in re.findall(r"url\(#([^)]*)\)", value) if ident in ids)
        return found

    live = refs([n for n in root if n not in defs])
    while True:
        new = live | refs([ids[i] for i in live])
        if new == live:
            break
        live = new
    removed = 0
    for ident, node in ids.items():
        if ident not in live:
            node.getparent().remove(node)
            removed += 1
    return removed


def _merge_text(root):
    """Preserve positioned glyphs unless a complete run has compatible baseline/style."""
    count = 0
    for text in root.findall(".//{*}text"):
        children = list(text)
        for a, b in zip(children, children[1:]):
            if a.getparent() is None or b.getparent() is None:
                continue
            if etree.QName(a).localname != "tspan" or etree.QName(b).localname != "tspan":
                continue
            aa = {k: v for k, v in a.attrib.items() if k != "x"}
            bb = {k: v for k, v in b.attrib.items() if k != "x"}
            if aa == bb and a.get("x") and b.get("x") and not list(a) and not list(b):
                ax = a.get("x").split()
                bx = b.get("x").split()
                if len(ax) == len(a.text or "") and len(bx) == len(b.text or ""):
                    # Restrict merging to neighboring text, never separate tick/legend labels.
                    try:
                        size = float(a.get("font-size", text.get("font-size", "0")))
                        gap = float(bx[0]) - float(ax[-1])
                    except ValueError:
                        continue
                    if size > 0 and 0 < gap < size * 0.8:
                        b.set("x", " ".join(ax + bx))
                        b.text = (a.text or "") + (b.text or "")
                        text.remove(a)
                        count += 1
    return count


def _natural_text_positions(browser, root, width, height):
    """Remove per-glyph x lists only when browser glyph origins already agree."""
    page = browser.new_page(viewport={"width": max(1, math.ceil(width)), "height": max(1, math.ceil(height))})
    page.route("**/*", lambda route: route.abort())
    page.set_content(serialize(root).decode())
    page.evaluate("document.fonts.ready")
    result = page.evaluate("""() => {
      let count=0;
      const svg=document.querySelector('svg');
      for (const el of svg.querySelectorAll('tspan')) {
        if (el.children.length || el.x.baseVal.numberOfItems < 2) continue;
        const n=el.getNumberOfChars();
        if (n!==el.x.baseVal.numberOfItems || n<2) continue;
        const origins=Array.from({length:n},(_,i)=>el.getStartPositionOfChar(i));
        const old=el.getAttribute('x');
        el.setAttribute('x',String(el.x.baseVal.getItem(0).value));
        let valid=true;
        for (let i=0;i<n;i++) {
          const p=el.getStartPositionOfChar(i);
          if (Math.abs(p.x-origins[i].x)>.01 || Math.abs(p.y-origins[i].y)>.01) {valid=false;break;}
        }
        if (valid) count++; else el.setAttribute('x',old);
      }
      return {count,xml:new XMLSerializer().serializeToString(svg)};
    }""")
    page.close()
    return parse_svg(result["xml"]), result["count"]


def _map_fonts(root, mapping, warnings, changes):
    installed = available_font_families()
    verified = {}
    for source, target in mapping.items():
        if target.casefold() not in installed:
            warnings.append(f"Font mapping skipped: target font {target!r} not verified on this machine")
        else:
            verified[source.casefold()] = target
    count = 0
    for node in root.iter():
        family = node.get("font-family")
        if not family:
            continue
        source = family.split(",")[0].strip("\"'")
        source = source.split("+", 1)[-1] if "+" in source else source
        aliases = {"nimbus sans": "helvetica", "nimbus roman": "times-roman", "nimbus mono ps": "courier"}
        target = verified.get(source.casefold()) or verified.get(aliases.get(source.casefold(), ""))
        if target:
            node.set("font-family", target)
            changes.append(
                {
                    "source_font": family,
                    "target_font": target,
                    "text": "".join(node.itertext()),
                    "intentional": True,
                }
            )
            count += 1
    return count


def export_svg(data, page_index, config):
    with fitz.open(stream=data, filetype="pdf") as doc:
        page = doc[page_index]
        root = parse_svg(page.get_svg_image(text_as_path=False))
        width, height = page.rect.width, page.rect.height
    # Preserve physical PDF dimensions explicitly; viewBox remains in points.
    root.set("width", f"{width}pt")
    root.set("height", f"{height}pt")
    semantic = None
    if config.merge_text:
        from .semantic_svg import prepare, embed_fonts, merge_semantic

        try:
            semantic = prepare(data, page_index, config)
            embed_fonts(root, semantic[1])
        except (ValueError, RuntimeError):
            semantic = None
    baseline = serialize(root)
    report = {
        "page": page_index,
        "original_stats": stats(root),
        "rules": [],
        "intentional_changes": [],
        "warnings": [
            "SVG uses editable text and local fonts; missing fonts may change direct PDF-to-SVG appearance. Illustrator import is not verified."
        ],
    }
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = launch_chromium(pw)
            for name, enabled, func in [
                ("semantic_text", semantic is not None, lambda tree: merge_semantic(tree, *semantic)),
                ("groups", config.simplify_groups, _simplify_groups),
                ("text", config.merge_text, _merge_text),
                ("natural_text_positions", config.merge_text, None),
                ("unused_defs", True, _prune_defs),
                (
                    "font_mapping",
                    bool(config.font_mapping),
                    lambda tree: _map_fonts(
                        tree, config.font_mapping, report["warnings"], report["intentional_changes"]
                    ),
                ),
            ]:
                if not enabled:
                    continue
                candidate = copy.deepcopy(root)
                if func is None:
                    candidate, count = _natural_text_positions(browser, candidate, width, height)
                else:
                    count = func(candidate)
                if not count:
                    report["rules"].append(dict(rule=name, proposed=0, modified=0))
                    continue
                checks = []
                for dpi in config.validation_dpis:
                    if math.ceil(width * dpi / 72) * math.ceil(height * dpi / 72) > config.max_render_pixels:
                        raise ValueError("SVG render pixel limit exceeded")
                    metrics = compare_images(
                        _render(browser, serialize(root), width, height, dpi),
                        _render(browser, serialize(candidate), width, height, dpi),
                    )
                    checks.append(dict(dpi=dpi, **metrics))
                passed = all(
                    m["ssim"] >= config.min_ssim
                    and m["changed_pixel_fraction"] <= config.max_changed_fraction
                    and m["max_pixel_difference"] <= config.max_pixel_difference
                    for m in checks
                )
                if name == "semantic_text":
                    passed = all(
                        m["ssim"] >= config.min_ssim
                        and m["max_pixel_difference"] <= config.max_pixel_difference
                        for m in checks
                    )
                if name == "font_mapping":
                    # Only explicitly requested font-family attributes were modified.
                    # Glyph content remains identical; visual changes are intentional.
                    passed = "".join(root.itertext()) == "".join(candidate.itertext())
                    for check in checks:
                        check["intentional"] = True
                if passed:
                    root = candidate
                report["rules"].append(
                    dict(
                        rule=name,
                        proposed=count,
                        modified=count if passed else 0,
                        rolled_back=0 if passed else count,
                        visual=checks,
                    )
                )
            report["pdf_to_svg_visual"] = []
            for dpi in config.validation_dpis:
                report["pdf_to_svg_visual"].append(
                    dict(
                        dpi=dpi,
                        **compare_images(
                            render_pdf(data, page_index, dpi, "white", config.max_render_pixels),
                            _render(browser, serialize(root), width, height, dpi),
                        ),
                    )
                )
            report["validated"] = True
            browser.close()
    except Exception as exc:
        root = parse_svg(baseline)
        report["validated"] = False
        report["rules"] = []
        report["intentional_changes"] = []
        report["warnings"].append(
            f"SVG DOM edits skipped because local Chromium validation unavailable: {exc}"
        )
    report["cleaned_stats"] = stats(root)
    return serialize(root), report
