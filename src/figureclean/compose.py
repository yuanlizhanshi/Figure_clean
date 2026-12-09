"""Physical-size PDF panel composition through the existing native AI backend."""

from dataclasses import asdict, dataclass, field
import copy
import hashlib
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont
from lxml import etree
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pymupdf
import tinycss2

from .backends.proof_geometry import SVG, PX, set_properties
from .backends.proof_export import native_check
from .backends.proof_runtime import NativeRuntime

MM = 72 / 25.4
# Inkscape uses this historical URI for its document attributes.
INKSCAPE = "http://www.inkscape.org/namespaces/inkscape"
logger = logging.getLogger("figureclean.compose")
CACHE_VERSION = "compose-scene-2"


@dataclass
class ComposeConfig:
    spacing_mode: str = "natural"
    columns: int = 2
    gap_x_mm: float = 5
    gap_y_mm: float = 5
    margin_mm: float = 5
    trim: bool = False
    labels: bool = True
    label_font: str = "Arial"
    label_size: float = 8
    label_bold: bool = False
    label_italic: bool = False
    label_case: str = "lower"
    panels: list | None = None
    cleanup: dict = field(default_factory=dict)
    font_files: list | None = None

    def __post_init__(self):
        if self.spacing_mode not in {"natural", "preserve"}:
            raise ValueError("spacing_mode must be natural or preserve")
        if type(self.columns) is not int or not 1 <= self.columns <= 100:
            raise ValueError("columns must be an integer between 1 and 100")
        for name in ("gap_x_mm", "gap_y_mm", "margin_mm", "label_size"):
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, (float, int))
                or not math.isfinite(value)
                or value < 0
            ):
                raise ValueError(f"{name} must be finite and nonnegative")
        if not 0 < self.label_size <= 1296:
            raise ValueError("label_size must be between 0 and 1296 pt")
        if self.label_case not in ("lower", "upper"):
            raise ValueError("label_case must be lower or upper")
        for name in ("trim", "labels", "label_bold", "label_italic"):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f"{name} must be boolean")
        allowed = {
            "font",
            "min_font_size",
            "max_font_size",
            "remove_backgrounds",
            "remove_duplicates",
            "release_text_clipping",
        }
        if not isinstance(self.cleanup, dict) or set(self.cleanup) - allowed:
            raise ValueError("Unknown cleanup option")
        from .config import CleanConfig

        CleanConfig(
            global_font=self.cleanup.get("font"),
            min_font_size=self.cleanup.get("min_font_size"),
            max_font_size=self.cleanup.get("max_font_size"),
        )
        for name in allowed & {"remove_backgrounds", "remove_duplicates", "release_text_clipping"}:
            if name in self.cleanup and type(self.cleanup[name]) is not bool:
                raise ValueError(f"{name} must be boolean")
        if not isinstance(self.label_font, str) or not self.label_font.strip():
            raise ValueError("label_font must be a nonempty font family")


def config_value(config):
    return config if isinstance(config, ComposeConfig) else ComposeConfig(**(config or {}))


def panel_label(index, uppercase=False):
    result = ""
    index += 1
    while index:
        index, digit = divmod(index - 1, 26)
        result = chr(97 + digit) + result
    return result.upper() if uppercase else result


def inputs_info(inputs, config):
    if not inputs:
        raise ValueError("At least one PDF is required")
    paths, info = [Path(p).resolve() for p in inputs], []
    for source_index, path in enumerate(paths):
        try:
            if path.stat().st_size > 50 * 1024 * 1024:
                raise ValueError("Input exceeds 50 MB")
            with pymupdf.open(path) as doc:
                if not doc.is_pdf or doc.needs_pass:
                    raise ValueError("An unencrypted PDF is required")
                info.extend(
                    dict(source=source_index, page=i + 1, name=path.name, size=[p.rect.width, p.rect.height])
                    for i, p in enumerate(doc)
                )
        except Exception as exc:
            raise ValueError(f"{path.name}: PDF inspection failed: {exc}") from exc
    by_page = {(p["source"], p["page"]): p for p in info}
    panels = (
        config.panels
        if config.panels is not None
        else [dict(source=p["source"], page=p["page"]) for p in info]
    )
    if not panels or len(panels) > 100:
        raise ValueError("Select between 1 and 100 panels")
    selected = []
    for item in panels:
        if (
            not isinstance(item, dict)
            or set(item) != {"source", "page"}
            or any(type(v) is not int for v in item.values())
        ):
            raise ValueError("Each panel requires integer source (zero-based) and page (one-based)")
        key = (item["source"], item["page"])
        if key not in by_page:
            raise ValueError(f"Unknown panel: {item}")
        selected.append(copy.deepcopy(by_page[key]))
    return paths, selected


def trim_bounds(page, enabled):
    """Detect white borders conservatively; uncertain graphics keep the page extent."""
    full = page.rect
    scale = min(2, (8_000_000 / (full.width * full.height)) ** 0.5)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False, colorspace=pymupdf.csRGB)
    pixels = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
    ink = np.any(pixels < 254, axis=2)
    if not ink.any():
        return list(full), ["Blank page retained; remove it from the panel list if unwanted"]
    if not enabled:
        return list(full), []
    yy, xx = np.nonzero(ink)
    bound = pymupdf.Rect(xx.min() / scale, yy.min() / scale, (xx.max() + 1) / scale, (yy.max() + 1) / scale)
    try:
        transform = page.rotation_matrix
        for trace in page.get_texttrace():
            bound |= pymupdf.Rect(trace["bbox"]) * transform
        for image in page.get_image_info():
            bound |= pymupdf.Rect(image["bbox"]) * transform
        for drawing in page.get_drawings():
            # Ignore invisible white backplates, but protect all other path extents.
            white_fill = drawing.get("fill") in ((1, 1, 1), (1,))
            white_stroke = drawing.get("color") in (None, (1, 1, 1), (1,))
            if white_fill and white_stroke:
                continue
            rect = pymupdf.Rect(drawing["rect"]) * transform
            if drawing.get("color") is not None:
                if drawing.get("width") is None:
                    return list(full), ["Unknown stroke extent: original page boundary retained"]
                pad = float(drawing["width"]) * 5
                rect += (-pad, -pad, pad, pad)
            bound |= rect
    except Exception:
        return list(full), ["Uncertain object bounds: original page boundary retained"]
    bound += (-MM, -MM, MM, MM)
    bound &= full
    return list(bound), []


def label_face(config):
    candidates = list(config.font_files or [])
    candidates += [p for p in os.environ.get("FIGURECLEAN_FONT_FILES", "").split(os.pathsep) if p]
    candidates += [str(p) for p in Path("/mnt/c/Windows/Fonts").glob("arial*.ttf")]
    env = os.environ.copy()
    conf = Path.home() / ".local/opt/figureclean/fonts.conf"
    if conf.exists():
        env.setdefault("FONTCONFIG_FILE", str(conf))
    style = (
        " ".join(
            s for s, enabled in (("Bold", config.label_bold), ("Italic", config.label_italic)) if enabled
        )
        or "Regular"
    )
    if shutil.which("fc-match"):
        match = subprocess.run(
            ["fc-match", "-f", "%{file}", f"{config.label_font}:style={style}"],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        candidates.append(match.stdout.strip())
    wanted = int(config.label_bold) | (int(config.label_italic) << 1)
    for candidate in dict.fromkeys(candidates):
        if not Path(candidate).is_file():
            continue
        try:
            font = TTFont(candidate)
            family = font["name"].getDebugName(16) or font["name"].getDebugName(1)
            if family.casefold() == config.label_font.casefold() and font["head"].macStyle & 3 == wanted:
                return Path(candidate), font
            font.close()
        except Exception:
            continue
    raise ValueError(
        f"Missing exact label font: {config.label_font}, bold={config.label_bold}, italic={config.label_italic}"
    )


def text_bounds(text, font, size):
    glyphset = font.getGlyphSet()
    cmap = font.getBestCmap()
    x, boxes = 0, []
    for char in text:
        if ord(char) not in cmap:
            raise ValueError(f"Missing label character: {char}")
        name = cmap[ord(char)]
        pen = BoundsPen(glyphset)
        glyphset[name].draw(pen)
        if pen.bounds:
            a, b, c, d = pen.bounds
            boxes.append((a + x, b, c + x, d))
        x += font["hmtx"][name][0]
    factor = size / font["head"].unitsPerEm
    return [
        v * factor
        for v in (
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        )
    ]


def layout(panels, config, label_boxes=None):
    """Compute row/column geometry in points, using translation only."""
    count = len(panels)
    columns = min(config.columns, count)
    if not count:
        raise ValueError("No panels")
    label_boxes = label_boxes or [[0, 0, 0, 0] for _ in panels]
    label_height = max(b[3] - b[1] for b in label_boxes) if config.labels else 0
    header = label_height + 2 * MM if config.labels else 0
    widths = [0.0] * columns
    heights = [0.0] * math.ceil(count / columns)
    for i, panel in enumerate(panels):
        b = panel["bounds"]
        widths[i % columns] = max(widths[i % columns], b[2] - b[0], label_boxes[i][2] - label_boxes[i][0])
        heights[i // columns] = max(heights[i // columns], b[3] - b[1] + header)
    positions = []
    for i, panel in enumerate(panels):
        col, row = i % columns, i // columns
        positions.append(
            dict(
                **panel,
                x=config.margin_mm * MM + sum(widths[:col]) + col * config.gap_x_mm * MM,
                y=config.margin_mm * MM + sum(heights[:row]) + row * config.gap_y_mm * MM,
                header=header,
                label=panel_label(i, config.label_case == "upper") if config.labels else "",
                label_bounds=label_boxes[i],
            )
        )
    return dict(
        width=sum(widths) + (columns - 1) * config.gap_x_mm * MM + 2 * config.margin_mm * MM,
        height=sum(heights) + (len(heights) - 1) * config.gap_y_mm * MM + 2 * config.margin_mm * MM,
        panels=positions,
    )


def plan_composition(inputs, config=None):
    config = config_value(config)
    paths, panels = inputs_info(inputs, config)
    for panel in panels:
        with pymupdf.open(paths[panel["source"]]) as doc:
            modified = any(config.cleanup.get(k) for k in ("font", "min_font_size", "max_font_size"))
            panel["bounds"], panel["warnings"] = trim_bounds(
                doc[panel["page"] - 1], config.trim and not modified
            )
            if config.trim and modified:
                panel["warnings"].append(
                    "Typography changed: original page retained to protect newly sized text"
                )
    boxes = None
    if config.labels:
        _, font = label_face(config)
        try:
            boxes = [
                text_bounds(panel_label(i, config.label_case == "upper"), font, config.label_size)
                for i in range(len(panels))
            ]
        finally:
            font.close()
    return layout(panels, config, boxes)


def preview_composition(inputs, config=None):
    """Render a layout draft only; never invoke SI or the native writer."""
    config = config_value(config)
    plan = plan_composition(inputs, config)
    scale = min(1.5, 1600 / plan["width"], 1600 / plan["height"])
    image = Image.new(
        "RGB", (max(1, math.ceil(plan["width"] * scale)), max(1, math.ceil(plan["height"] * scale))), "white"
    )
    draw = ImageDraw.Draw(image)
    label_pil = None
    if config.labels:
        font_path, font = label_face(config)
        font.close()
        label_pil = ImageFont.truetype(str(font_path), size=max(1, round(config.label_size * scale)))
    for panel in plan["panels"]:
        with pymupdf.open(inputs[panel["source"]]) as doc:
            pix = doc[panel["page"] - 1].get_pixmap(
                matrix=pymupdf.Matrix(scale, scale), clip=pymupdf.Rect(panel["bounds"]), alpha=False
            )
        tile = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
        x, y = round(panel["x"] * scale), round((panel["y"] + panel["header"]) * scale)
        image.paste(tile, (x, y))
        if config.labels:
            draw.text(
                (x, round(panel["y"] * scale)), panel["label"], font=label_pil, fill="black", anchor="lt"
            )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue(), plan


def namespace_svg(root, prefix, scope_id=None):
    """Rewrite document IDs, URL references and stylesheet selectors structurally."""
    for node in list(root.iter()):
        if not isinstance(node.tag, str) and node.getparent() is not None:
            node.getparent().remove(node)
    ids = {e.get("id"): prefix + e.get("id") for e in root.iter() if e.get("id")}
    if len(ids) != sum(1 for e in root.iter() if e.get("id")):
        raise ValueError("Duplicate IDs within a source SVG")
    url_pattern = re.compile(r"url\(\s*[\"\']?#([^\s)\"\']+)[\"\']?\s*\)")

    def reference(value):
        if value not in ids:
            raise ValueError(f"Unresolved SVG resource reference: {value}")
        return ids[value]

    def urls(value):
        return url_pattern.sub(lambda m: "url(#" + reference(m[1]) + ")", value)

    for element in root.iter():
        if element.get("id"):
            element.set("id", ids[element.get("id")])
        for key, value in list(element.attrib.items()):
            if etree.QName(key).localname == "href" and value.startswith("#"):
                element.set(key, "#" + reference(value[1:]))
            else:
                element.set(key, urls(value))
        if etree.QName(element).localname == "style" and element.text:
            rules = tinycss2.parse_stylesheet(element.text, skip_comments=True, skip_whitespace=True)
            for rule in rules:
                if rule.type != "qualified-rule":
                    raise ValueError("Unsupported global SVG stylesheet rule")
                selectors = tinycss2.serialize(rule.prelude)
                for old, new in ids.items():
                    selectors = re.sub(r"#" + re.escape(old) + r"(?![\w-])", "#" + new, selectors)
                # Scope class/tag selectors so one panel cannot style another.
                scoped = ",".join(
                    "#" + (scope_id or prefix + "scope") + " " + part.strip() for part in selectors.split(",")
                )
                rule.prelude = tinycss2.parse_component_value_list(scoped)
                rule.content = tinycss2.parse_component_value_list(urls(tinycss2.serialize(rule.content)))
            element.text = tinycss2.serialize(rules)
    return root


def merge_scenes(geometries, plan, config, output):
    root = etree.Element(f"{{{SVG}}}svg", nsmap={None: SVG, "inkscape": INKSCAPE})
    root.set("width", f"{plan['width']:.12g}pt")
    root.set("height", f"{plan['height']:.12g}pt")
    root.set("viewBox", f"0 0 {plan['width'] * PX:.12g} {plan['height'] * PX:.12g}")
    defs = etree.SubElement(root, f"{{{SVG}}}defs")
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    for i, (geometry, panel) in enumerate(zip(geometries, plan["panels"])):
        prefix = f"panel{i + 1}_"
        source = namespace_svg(
            etree.parse(str(geometry), parser).getroot(), prefix + "source_", prefix + "scope"
        )
        group = etree.SubElement(root, f"{{{SVG}}}g", id=prefix + "scope")
        group.set(f"{{{INKSCAPE}}}label", f"Panel {i + 1}: {panel['name']} / {panel['page']}")
        group.set("transform", f"translate({panel['x'] * PX:.12g},{panel['y'] * PX:.12g})")
        if config.labels:
            text = etree.SubElement(group, f"{{{SVG}}}text", id=prefix + "label")
            b = panel["label_bounds"]
            text.set("x", f"{-b[0] * PX:.12g}")
            text.set("y", f"{b[3] * PX:.12g}")
            set_properties(
                text,
                font_family=config.label_font,
                font_size=f"{config.label_size * PX:.12g}px",
                font_weight="bold" if config.label_bold else "normal",
                font_style="italic" if config.label_italic else "normal",
                fill="#000000",
                stroke="none",
            )
            text.text = panel["label"]
        x0, y0, x1, y1 = panel["bounds"]
        clip = etree.SubElement(
            defs, f"{{{SVG}}}clipPath", id=prefix + "viewport", clipPathUnits="userSpaceOnUse"
        )
        etree.SubElement(
            clip,
            f"{{{SVG}}}rect",
            x="0",
            y="0",
            width=f"{(x1 - x0) * PX:.12g}",
            height=f"{(y1 - y0) * PX:.12g}",
        )
        body = etree.SubElement(group, f"{{{SVG}}}g", transform=f"translate(0,{panel['header'] * PX:.12g})")
        body.set("clip-path", f"url(#{prefix}viewport)")
        content = etree.SubElement(
            body, f"{{{SVG}}}g", transform=f"translate({-x0 * PX:.12g},{-y0 * PX:.12g})"
        )
        for key, value in source.attrib.items():
            if key not in (
                "width",
                "height",
                "viewBox",
                "version",
                "preserveAspectRatio",
            ) and not key.startswith("{"):
                content.set(key, value)
        for child in source:
            if etree.QName(child).localname not in ("metadata", "namedview"):
                content.append(child)
    Path(output).write_bytes(etree.tostring(root, xml_declaration=True, encoding="utf-8"))


def atomic_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(data)
        temporary.replace(path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def compose_ai(inputs, output, config=None, *, report=None, cache_dir=None):
    """Compose selected PDF pages into one native AI artboard; never omit failed panels."""
    config = config_value(config)
    output = Path(output).resolve()
    report = Path(report).resolve() if report else None
    paths, panels = inputs_info(inputs, config)
    if (
        output.suffix.lower() != ".ai"
        or output in paths
        or (report and (report in paths or report == output))
    ):
        raise ValueError("Use a distinct .ai output and report; originals cannot be overwritten")
    runtime = NativeRuntime(config.font_files, config.cleanup.get("font"))
    runtime.cleanup_options = dict(config.cleanup)
    if config.labels:
        label_path, font = label_face(config)
        font.close()
        if str(label_path) not in runtime.fonts:
            runtime.fonts.append(str(label_path))
    plan = plan_composition(paths, config)
    signature = runtime.fingerprint()
    hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
    with tempfile.TemporaryDirectory(prefix="compose-", dir=runtime.work) as directory:
        directory = Path(directory)
        cache = Path(cache_dir).resolve() if cache_dir else directory / "cache"
        if not runtime.proof and not cache.is_relative_to(runtime.root):
            raise ValueError("Docker cache must be inside FIGURECLEAN_ROOT")
        cache.mkdir(parents=True, exist_ok=True)
        geometries, scenes = [], []
        for index, panel in enumerate(plan["panels"]):
            stage = "prepare"
            try:
                key = hashlib.sha256(
                    json.dumps(
                        dict(
                            version=CACHE_VERSION,
                            backend=signature,
                            source=hashes[panel["source"]],
                            page=panel["page"],
                            options=config.cleanup,
                            spacing_mode=config.spacing_mode,
                        ),
                        sort_keys=True,
                    ).encode()
                ).hexdigest()
                folder = cache / key
                folder.mkdir(exist_ok=True)
                marker = folder / "scene.json"
                geometry = folder / "geometry.svg"
                cached = False
                if marker.exists() and geometry.exists():
                    try:
                        saved = json.loads(marker.read_text())
                        if saved["svg_sha256"] == hashlib.sha256(geometry.read_bytes()).hexdigest():
                            scene = saved["scene"]
                            cached = True
                    except (ValueError, KeyError, OSError):
                        logger.warning("Invalid cache entry; preparing page again: %s", folder)
                if not cached:
                    with pymupdf.open(paths[panel["source"]]) as doc, pymupdf.open() as single:
                        single.insert_pdf(doc, from_page=panel["page"] - 1, to_page=panel["page"] - 1)
                        # Bake page rotation into the copied content coordinates, preserving its appearance.
                        if single[0].rotation:
                            single[0].remove_rotation()
                        data = single.tobytes()
                    geometry, scene = runtime.prepare(data, folder, config.cleanup)
                    if scene["texts"]:
                        from .scaling import normalize_scene, ScaleConfig, TypographyConfig, StrokeConfig
                        from .backends.proof_geometry import FontCatalog

                        scene["typography"] = normalize_scene(
                            geometry,
                            scene,
                            folder / "typography.svg",
                            ScaleConfig(),
                            TypographyConfig(spacing_mode=config.spacing_mode),
                            StrokeConfig(),
                            FontCatalog([item["path"] for item in scene["fonts"]]),
                        )
                        (folder / "typography.svg").replace(geometry)

                    atomic_bytes(
                        marker,
                        json.dumps(
                            dict(scene=scene, svg_sha256=hashlib.sha256(geometry.read_bytes()).hexdigest())
                        ).encode(),
                    )
                logger.info(
                    "Panel %d %s page %s ready, cache=%s", index + 1, panel["name"], panel["page"], cached
                )
                panel["cached"] = cached
                panel["source_sha256"] = hashes[panel["source"]]
                geometries.append(geometry)
                scenes.append(scene)
            except Exception as exc:
                stage = getattr(runtime, "stage", stage)
                logger.exception("Panel %d failed at %s", index + 1, stage)
                raise RuntimeError(
                    f"Panel {index + 1}: {panel['name']}, page {panel['page']}, stage {stage}: {exc}"
                ) from exc
        combined = directory / "composed.svg"
        ai = directory / "composed.ai"
        merge_scenes(geometries, plan, config, combined)
        try:
            runtime.write(combined, ai)
        except Exception as exc:
            # Identify unsupported panels with bounded per-page diagnostics on failure only.
            for index, geometry in enumerate(geometries):
                try:
                    runtime.write(geometry, directory / f"diagnostic-{index}.ai")
                except Exception as panel_exc:
                    p = plan["panels"][index]
                    raise RuntimeError(
                        f"Panel {index + 1}: {p['name']}, page {p['page']}, "
                        f"stage native AI serialization: {panel_exc}"
                    ) from exc
            raise RuntimeError(f"Stage combined native AI serialization: {exc}") from exc
        expected = sum(len(s["texts"]) for s in scenes) + (len(scenes) if config.labels else 0)
        checks = native_check(ai, expected)
        with pymupdf.open(ai) as doc:
            if (
                len(doc) != 1
                or abs(doc[0].rect.width - plan["width"]) > 0.05
                or abs(doc[0].rect.height - plan["height"]) > 0.05
            ):
                raise ValueError("Native AI page size/count mismatch")
        result = dict(
            config=asdict(config),
            layout=plan,
            scenes=scenes,
            checks=checks,
            backend_signature=signature,
            logical_texts=expected,
            adobe_runtime_required=False,
            typography_modified=bool(
                config.cleanup.get("font")
                or config.cleanup.get("min_font_size")
                or config.cleanup.get("max_font_size")
            ),
        )
        payload = ai.read_bytes()
        result["output_sha256"] = hashlib.sha256(payload).hexdigest()
        if report:
            atomic_bytes(report, json.dumps(result, ensure_ascii=False, indent=2).encode())
        atomic_bytes(output, payload)
        return result


def expire_jobs(root, age=86400):
    """Clean inactive owned web jobs only; never follow directory symlinks."""
    root = Path(root)
    if not root.exists():
        return
    for job in root.glob("compose-job-*"):
        marker = job / "owned.json"
        if (
            job.is_dir()
            and not job.is_symlink()
            and marker.is_file()
            and time.time() - marker.stat().st_mtime > age
        ):
            shutil.rmtree(job)
