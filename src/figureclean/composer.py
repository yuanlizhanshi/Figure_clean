"""Physical-unit freeform composition over the existing native scene pipeline."""

from dataclasses import asdict, dataclass, field
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import uuid
import zipfile

from lxml import etree
import pymupdf

from .compose import MM, INKSCAPE, namespace_svg, atomic_bytes
from .backends.proof_geometry import PX, SVG, FontCatalog
from .backends.proof_runtime import NativeRuntime
from .backends.proof_export import native_check, run
from .scaling import ScaleConfig, TypographyConfig, StrokeConfig, normalize_scene, validate_export
from .layout import LayoutConfig, optimize_scene
from .audit import StageAudit
from .fonts import FontResolutionConfig, installed_faces
from .pdf_validation import validate_pdf_resources
from .cache import cache_consumer, seal, valid, serialized_stage, source_font_names


@dataclass
class PanelInstance:
    id: str
    source_id: str
    x_pt: float
    y_pt: float
    width_pt: float
    height_pt: float
    name: str = "Panel"
    rotation_deg: float = 0
    z_index: int = 0
    locked: bool = False
    visible: bool = True
    mode: str = "proportional"
    formatting_width_pt: float | None = None
    typography_config: dict = field(default_factory=dict)
    stroke_config: dict = field(default_factory=dict)
    cleanup_config: dict = field(default_factory=dict)
    layout_config: dict = field(default_factory=dict)
    font_resolution: dict = field(default_factory=dict)
    # Normalized edges of the visible window in the full, formatted panel.
    crop: list[float] | None = None


def finite(value, name, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if positive and value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


CLEANUP_DEFAULTS = dict(
    remove_backgrounds=True,
    remove_duplicates=True,
    release_text_clipping=True,
)


def panel_cleanup(panel):
    """Resolve validated per-panel PDF cleanup switches (conservative defaults on)."""
    config = panel.get("cleanup_config", {})
    if not isinstance(config, dict) or set(config) - set(CLEANUP_DEFAULTS):
        raise ValueError("Unknown cleanup option")
    if any(type(value) is not bool for value in config.values()):
        raise ValueError("Cleanup options must be booleans")
    return {**CLEANUP_DEFAULTS, **config}


def crop_edges(panel):
    crop = panel.get("crop")
    if crop is None:
        return 0, 0, 1, 1
    if not isinstance(crop, list) or len(crop) != 4:
        raise ValueError("Crop must contain four normalized edges")
    left, top, right, bottom = [finite(v, "Crop edge") for v in crop]
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise ValueError("Crop must be a nonempty rectangle inside the panel")
    if min(right - left, bottom - top) < 1e-6:
        raise ValueError("Crop is too small")
    return left, top, right, bottom


class FigureComposer:
    """Store canonical coordinates in points; serialize scenes once on export."""

    def __init__(self, width_mm=183, height_mm=210, *, workspace=None):
        finite(width_mm, "width", True)
        finite(height_mm, "height", True)
        self.workspace = Path(workspace or tempfile.mkdtemp(prefix="composer-", dir=self._work())).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        (self.workspace / "assets").mkdir(exist_ok=True)
        self.project = dict(
            version=1,
            artboard=dict(width_pt=width_mm * MM, height_pt=height_mm * MM, margin_pt=5 * MM),
            sources={},
            panels=[],
            shapes=[],
            guides=[],
        )

    @staticmethod
    def _work():
        path = Path.cwd() / ".figureclean-work"
        path.mkdir(exist_ok=True)
        return path

    def import_pdf(self, path):
        """Copy source bytes and register each page as a reusable resource."""
        path = Path(path)
        data = path.read_bytes()
        if len(data) > 100 * 1024 * 1024:
            raise ValueError("PDF exceeds 100 MB")
        digest = hashlib.sha256(data).hexdigest()
        target = self.workspace / "assets" / (digest + ".pdf")
        sources = []
        try:
            document = pymupdf.open(stream=data, filetype="pdf")
        except pymupdf.FileDataError as exc:
            raise ValueError("INVALID_INPUT: invalid PDF") from exc
        with document as doc:
            if len(doc) == 0:
                raise ValueError("INVALID_INPUT: PDF has no pages")
            if doc.needs_pass or len(doc) > 200:
                raise ValueError("Use an unencrypted PDF with at most 200 pages")
            validate_pdf_resources(data)
            atomic_bytes(target, data)
            for index, page in enumerate(doc):
                sid = f"{digest[:24]}-{index + 1}"
                source = dict(
                    id=sid,
                    file=f"assets/{digest}.pdf",
                    name=path.name,
                    page=index + 1,
                    width_pt=page.rect.width,
                    height_pt=page.rect.height,
                )
                self.project["sources"][sid] = source
                sources.append(source)
        return sources

    def add_pdf(self, path, *, page=1, name=None, x_mm=5, y_mm=5, width_mm=None):
        sources = self.import_pdf(path)
        if not 1 <= page <= len(sources):
            raise ValueError("Invalid one-based page")
        return self.add_panel(sources[page - 1]["id"], name=name, x_mm=x_mm, y_mm=y_mm, width_mm=width_mm)

    def add_panel(self, source_id, *, name=None, x_mm=5, y_mm=5, width_mm=None):
        source = self.project["sources"][source_id]
        width = width_mm * MM if width_mm else source["width_pt"]
        panel = PanelInstance(
            uuid.uuid4().hex,
            source_id,
            x_mm * MM,
            y_mm * MM,
            width,
            width * source["height_pt"] / source["width_pt"],
            name or f"Panel {len(self.project['panels']) + 1}",
            z_index=len(self.project["panels"]),
        )
        self.project["panels"].append(asdict(panel))
        return self.project["panels"][-1]

    def set_typography(self, font_family=None, font_size_pt=None, **options):
        config = dict(options)
        if font_family:
            config["font_family"] = font_family
        if font_size_pt:
            config.update(mode="target", target_font_size_pt=font_size_pt)
        TypographyConfig(**config)
        for panel in self.project["panels"]:
            panel["mode"] = "scientific"
            left, _, right, _ = crop_edges(panel)
            panel["formatting_width_pt"] = panel["width_pt"] / (right - left)
            panel["typography_config"] = copy.deepcopy(config)

    def optimize_panel_layouts(self):
        for panel in self.project["panels"]:
            panel["mode"] = "scientific"
            panel["layout_config"] = dict(mode="flexible_height")

    def validate(self):
        try:
            return self._validate()
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"Malformed project: {exc}") from exc

    def _validate(self):
        p = self.project
        if p.get("version") != 1 or len(p["panels"]) > 100:
            raise ValueError("Unsupported project version or more than 100 panels")
        for key in ("width_pt", "height_pt"):
            value = finite(p["artboard"][key], key, True)
            if value > 14400:
                raise ValueError("Artboard exceeds 200 inches")
        if finite(p["artboard"].get("margin_pt", 0), "Margin") < 0:
            raise ValueError("Margin must be nonnegative")
        ids = []
        for panel in p["panels"]:
            PanelInstance(**panel)
            crop_edges(panel)
            ids.append(panel["id"])
            if panel["source_id"] not in p["sources"]:
                raise ValueError("Missing panel source")
            for key in ("x_pt", "y_pt", "width_pt", "height_pt", "rotation_deg"):
                finite(panel[key], key, key in ("width_pt", "height_pt"))
            if panel["mode"] not in ("proportional", "scientific"):
                raise ValueError("Unknown scaling mode")
            if panel.get("formatting_width_pt") is not None:
                finite(panel["formatting_width_pt"], "Formatting width", True)
            TypographyConfig(**panel["typography_config"])
            FontResolutionConfig(**panel.get("font_resolution", {}))
            StrokeConfig(**panel["stroke_config"])
            panel_cleanup(panel)
            if panel["layout_config"]:
                layout = dict(panel["layout_config"])
                if layout.pop("engine", "legacy") not in ("legacy", "v2"):
                    raise ValueError("Unknown layout engine")
                v2 = layout.pop("v2", {})
                if not isinstance(v2, dict):
                    raise ValueError("V2 options must be an object")
                LayoutConfig(**layout)
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate panel IDs")
        for shape in p["shapes"]:
            if shape.get("type") not in ("text", "line", "arrow", "rectangle", "ellipse", "bracket"):
                raise ValueError("Unknown auxiliary shape")
            for key in ("x_pt", "y_pt", "rotation_deg", "width_pt", "height_pt"):
                finite(shape.get(key, 0), key)
            finite(shape.get("font_size_pt", 8), "font size", True)
            finite(shape.get("stroke_width_pt", 0.5), "stroke width", True)
            if shape.get("panel_id") and shape["panel_id"] not in ids:
                raise ValueError("Label references a missing panel")
        for guide in p["guides"]:
            if guide["axis"] not in ("x", "y"):
                raise ValueError("Guide axis must be x or y")
            finite(guide["pt"], "Guide position")
        for source in p["sources"].values():
            path = (self.workspace / source["file"]).resolve()
            if not path.is_relative_to(self.workspace / "assets") or not path.is_file():
                raise ValueError("Invalid or missing source asset")
        return p

    def save_project(self, output):
        self.validate()
        import io

        data = io.BytesIO()
        with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("project.json", json.dumps(self.project, ensure_ascii=False))
            for path in sorted({s["file"] for s in self.project["sources"].values()}):
                archive.write(self.workspace / path, path)
        atomic_bytes(Path(output), data.getvalue())

    @classmethod
    def open_project(cls, path, *, workspace=None):
        try:
            return cls._open_project(path, workspace=workspace)
        except (zipfile.BadZipFile, KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"Invalid project archive: {exc}") from exc

    @classmethod
    def _open_project(cls, path, *, workspace=None):
        obj = cls(workspace=workspace)
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if sum(i.file_size for i in infos) > 500 * 1024 * 1024:
                raise ValueError("Project exceeds 500 MB")
            project = json.loads(archive.read("project.json"))
            for source in project["sources"].values():
                relative = Path(source["file"])
                target = (obj.workspace / relative).resolve()
                if relative.is_absolute() or not target.is_relative_to(obj.workspace / "assets"):
                    raise ValueError("Unsafe project asset path")
                target.parent.mkdir(parents=True, exist_ok=True)
                atomic_bytes(target, archive.read(str(relative)))
            obj.project = project
        obj.validate()
        return obj

    @cache_consumer
    @serialized_stage
    def prepare_panel(self, panel, runtime=None):
        """Recompute from a versioned original scene, never from a resized preview."""
        # Layout and typography always operate on the entire uncropped scene.
        left, top, right, bottom = crop_edges(panel)
        if panel.get("crop"):
            panel = dict(panel, width_pt=panel["width_pt"] / (right - left),
                         height_pt=panel["height_pt"] / (bottom - top))
        resolution = FontResolutionConfig(**panel.get("font_resolution", {}))
        requested_family = panel["typography_config"].get("font_family")
        runtime = runtime or NativeRuntime(font=requested_family or resolution.family)
        if resolution.family != "Arial":
            for path in NativeRuntime(font=resolution.family).fonts:
                if path not in runtime.fonts:
                    runtime.fonts.append(path)
        source = self.project["sources"][panel["source_id"]]
        data = (self.workspace / source["file"]).read_bytes()
        # Resolve exact PostScript faces, never accept fontconfig fallback aliases.
        needed = source_font_names(self.workspace / "cache", data, source["page"])
        catalog = FontCatalog(runtime.fonts, audit_cache=self.workspace / "cache")
        known = set(catalog.fonts)
        missing = needed - known
        if missing:
            discovered = installed_faces(missing, runtime.env)
            runtime.fonts.extend(discovered)
            if discovered:
                catalog.extend(discovered, audit_cache=self.workspace / "cache")
            # The local workflow explicitly permits Arial for unavailable faces.
            # The adapter verifies PDF style flags and coverage before substitution.
        source_fonts = [
            item["path"]
            for item in catalog.audit
            if item["postscript"] in needed
            or (
                catalog.fonts[item["postscript"]]["name"].getDebugName(16)
                or catalog.fonts[item["postscript"]]["name"].getDebugName(1)
            )
            in {"Arial", resolution.family}
        ]
        cleanup = panel_cleanup(panel)
        key = hashlib.sha256(
            data
            + json.dumps(panel.get("font_resolution", {}), sort_keys=True).encode()
            + json.dumps(cleanup, sort_keys=True).encode()
            + str(source["page"]).encode()
            + str(runtime.fingerprint(stage="geometry", font_files=source_fonts)).encode()
        ).hexdigest()
        base = self.workspace / "cache" / key
        base.mkdir(parents=True, exist_ok=True)
        cache = base / "scene.json"
        os.utime(base, None)
        base_files = [cache, base / "geometry.svg", base / "input.pdf"]
        if valid(base / "manifest.json", base_files):
            scene = json.loads(cache.read_text())
            geometry = base / "geometry.svg"
            single_data = None
        else:
            with pymupdf.open(stream=data, filetype="pdf") as doc, pymupdf.open() as single:
                single.insert_pdf(doc, from_page=source["page"] - 1, to_page=source["page"] - 1)
                single[0].remove_rotation()
                single_data = single.tobytes()
            geometry, scene = runtime.prepare(
                single_data,
                base,
                dict(
                    **cleanup,
                    fallback_font_family="Arial",
                    font_resolution=panel.get("font_resolution", {}),
                ),
            )
            atomic_bytes(cache, json.dumps(scene).encode())
            seal(base / "manifest.json", base_files)
        catalog.extend(scene.get("font_files", []), audit_cache=self.workspace / "cache")
        layout_options = dict(panel["layout_config"])
        layout_engine = layout_options.pop("engine", "legacy")
        v2_options = layout_options.pop("v2", {})
        if layout_engine not in ("legacy", "v2"):
            raise ValueError("Unknown layout engine")
        settings = {
            k: panel[k]
            for k in (
                "width_pt",
                "mode",
                "typography_config",
                "stroke_config",
                "layout_config",
                "cleanup_config",
            )
            if k in panel
        }
        settings["cleanup_config"] = cleanup
        settings["width_pt"] = round(settings["width_pt"], 9)
        settings["formatting_width_pt"] = (
            round(panel["formatting_width_pt"], 9) if panel.get("formatting_width_pt") else None
        )
        variant = hashlib.sha256(
            json.dumps(settings, sort_keys=True).encode()
            + Path(__file__).read_bytes()
            + Path(__file__).with_name("layout.py").read_bytes()
            + Path(__file__).with_name("layout_solver.py").read_bytes()
            + b"".join(p.read_bytes() for p in sorted(Path(__file__).with_name("layout_v2").rglob("*.py")))
            + Path(__file__).with_name("scaling.py").read_bytes()
            + Path(__file__).with_name("text").joinpath("spacing.py").read_bytes()
            + Path(__file__).with_name("annotations.py").read_bytes()
            + Path(__file__).with_name("annotation_adapter.py").read_bytes()
            + Path(__file__).with_name("title_wrap.py").read_bytes()
            + Path(__file__).with_name("legend_layout.py").read_bytes()
            + Path(__file__).with_name("tick_typography.py").read_bytes()
            + json.dumps([(f["postscript"], f["sha256"]) for f in catalog.audit]).encode()
        ).hexdigest()[:24]
        folder = base / variant
        folder.mkdir(exist_ok=True)
        target, report = folder / "scene.svg", folder / "report.json"
        if valid(folder / "manifest.json", [report, target]):
            return target, json.loads(report.read_text())
        scientific = panel["mode"] == "scientific"
        typography = panel["typography_config"] if scientific else {}
        stroke = panel["stroke_config"] if scientific else {}
        reference_width = (
            (panel.get("formatting_width_pt") or panel["width_pt"])
            if scientific and layout_engine == "legacy"
            else panel["width_pt"]
        )
        audit = StageAudit(folder / "stage-audit.json")
        previous_audit = base / "stage-audit.json"
        if previous_audit.exists():
            audit.report = json.loads(previous_audit.read_text())
        result = audit.run(
            "typography",
            normalize_scene,
            geometry,
            scene,
            target,
            ScaleConfig(target_width_mm=reference_width / MM),
            TypographyConfig(**typography),
            StrokeConfig(**stroke),
            catalog,
        )
        result["font_substitutions"] = scene.get("font_substitutions", [])
        if result["font_substitutions"]:
            result.setdefault("warnings", []).append(
                f"Explicit font resolution affected {len(result['font_substitutions'])} characters; "
                "see font_substitutions for source faces and replacement details."
            )
        replaced = {item["text_id"] for item in result["font_substitutions"]}
        for text in result["texts"]:
            if text["id"] in replaced:
                text["intentional_change"] = True
        atomic_bytes(folder / "typography.json", json.dumps(result).encode())
        if scientific and layout_options and layout_options.get("mode") != "fixed":
            if single_data is None:
                single_data = (base / "input.pdf").read_bytes()
            configuration = LayoutConfig(
                **({"unrecognized_layout": "preserve", "allow_size_expansion": False} | layout_options)
            )
            if layout_engine == "v2":
                from .layout_v2.engine import optimize

                # Layout refinement is best-effort: never let it discard the
                # mandated scaling/typography scene or block export.
                checkpoint = target.read_bytes()
                staged = copy.deepcopy(result)
                try:
                    audit.run(
                        "layout_optimizer",
                        optimize,
                        target,
                        scene,
                        result,
                        single_data,
                        configuration,
                        runtime,
                        v2_options,
                    )
                except Exception as exc:
                    target.write_bytes(checkpoint)
                    result.clear()
                    result.update(staged)
                    result["layout_status"] = "FALLBACK"
                    result["layout_quality"] = dict(
                        status="FALLBACK",
                        committed=False,
                        error=f"{type(exc).__name__}: {exc}",
                        warnings=[],
                    )
                    result.setdefault("warnings", []).append(
                        "Layout refinement was unavailable; the requested scaling and typography "
                        f"were retained and export continued ({type(exc).__name__}: {exc})."
                    )
            else:
                audit.run(
                    "layout_optimizer", optimize_scene, target, scene, result, single_data, configuration
                )
        result.setdefault("layout_status", "UNCHANGED")
        reconcile_panel_width(target, result, panel["width_pt"], reference_width)
        compliance = panel_compliance(result, panel, layout_engine)
        result.update(compliance)
        if result.get("warnings"):
            result["warnings"] = list(dict.fromkeys(result["warnings"]))
        hard_failure = not all(
            section.get("passed", True)
            for section in (
                compliance["scaling_compliance"],
                compliance["typography_compliance"],
                compliance["scientific_integrity"],
            )
        )
        if hard_failure:
            for name, section in (
                ("Scaling compliance", compliance["scaling_compliance"]),
                ("Typography compliance", compliance["typography_compliance"]),
                ("Scientific integrity", compliance["scientific_integrity"]),
            ):
                if not section.get("passed", True):
                    result.setdefault("warnings", []).extend(
                        f"{name}: {violation}" for violation in section.get("violations", [])
                    )
        result["quality_status"] = (
            "FAILED"
            if hard_failure
            else "PASS_WITH_WARNINGS"
            if result.get("warnings")
            else "PASS"
        )
        result["stage_audit"] = audit.report
        atomic_bytes(report, json.dumps(result).encode())
        seal(folder / "manifest.json", [report, target])
        return target, result

    @cache_consumer
    def export_ai(self, output):
        """Merge SVG scenes and regenerate all native resources with one writer call."""
        self.validate()
        output = Path(output).resolve()
        if output.suffix.lower() != ".ai":
            raise ValueError("Native output must end in .ai")
        runtime = NativeRuntime()
        families = {p["typography_config"].get("font_family") for p in self.project["panels"]}
        families.update(s.get("font_family") for s in self.project["shapes"])
        families.update(p.get("font_resolution", {}).get("family") for p in self.project["panels"])
        for family in families - {None, ""}:
            for font in NativeRuntime(font=family).fonts:
                if font not in runtime.fonts:
                    runtime.fonts.append(font)
        folder = Path(tempfile.mkdtemp(prefix="export-", dir=self.workspace))
        w, h = [self.project["artboard"][k] for k in ("width_pt", "height_pt")]
        root = etree.Element(
            f"{{{SVG}}}svg",
            nsmap={None: SVG, "inkscape": INKSCAPE},
            width=f"{w}pt",
            height=f"{h}pt",
            viewBox=f"0 0 {w * PX} {h * PX}",
        )
        reports, expected = [], 0
        prepared = {}
        crop_windows = {}
        combined = dict(texts=[], layout=dict(original_text_overlaps=[]), final_size_pt=[w, h])
        for index, panel in enumerate(sorted(self.project["panels"], key=lambda p: p["z_index"])):
            if not panel["visible"]:
                continue
            try:
                identity = json.dumps(
                    {
                        k: v
                        for k, v in panel.items()
                        if k
                        not in {"id", "x_pt", "y_pt", "rotation_deg", "z_index", "name", "locked", "visible"}
                    },
                    sort_keys=True,
                )
                if identity not in prepared:
                    prepared[identity] = self.prepare_panel(panel, runtime)
                geometry, result = prepared[identity]
            except Exception as exc:
                source = self.project["sources"][panel["source_id"]]
                error = ValueError(f"{panel['name']} ({source['name']}, page {source['page']}): {exc}")
                error.issues = getattr(exc, "issues", [])
                error.quality_status = getattr(exc, "quality_status", "FAILED")
                raise error from exc
            actual_w, actual_h = result["final_size_pt"]
            left, top, right, bottom = crop_edges(panel)
            visible_h = actual_h * (bottom - top)
            if abs(panel["height_pt"] - visible_h) > 0.05:
                raise ValueError(
                    f"{panel['name']}: height must be reconciled to {visible_h / MM:.4f} mm before export"
                )
            prefix = f"panel{index}_"
            angle = math.radians(panel["rotation_deg"])
            dx, dy = actual_w * left, actual_h * top
            origin_x = panel["x_pt"] - dx * math.cos(angle) + dy * math.sin(angle)
            origin_y = panel["y_pt"] - dx * math.sin(angle) - dy * math.cos(angle)
            if panel.get("crop"):
                crop_windows[prefix + "scope"] = (dx * PX, dy * PX, actual_w * (right - left) * PX, visible_h * PX)
            source = namespace_svg(etree.parse(str(geometry)).getroot(), prefix, prefix + "scope")
            group = etree.SubElement(root, f"{{{SVG}}}g", id=prefix + "scope")
            group.set(f"{{{INKSCAPE}}}groupmode", "layer")
            group.set(f"{{{INKSCAPE}}}label", panel["name"])
            group.set(
                "transform",
                f"translate({origin_x * PX},{origin_y * PX}) rotate({panel['rotation_deg']})",
            )
            # Preserve page clipping; cleanup removes it only when provably redundant.
            defs = etree.SubElement(group, f"{{{SVG}}}defs")
            clip = etree.SubElement(defs, f"{{{SVG}}}clipPath", id=prefix + "viewport")
            etree.SubElement(clip, f"{{{SVG}}}rect", width=str(actual_w * PX), height=str(actual_h * PX))
            body = etree.SubElement(group, f"{{{SVG}}}g", attrib={"clip-path": f"url(#{prefix}viewport)"})
            for child in source:
                if isinstance(child.tag, str) and etree.QName(child).localname not in (
                    "metadata",
                    "namedview",
                ):
                    body.append(child)
            expected += len(result["texts"])
            reports.append(dict(id=panel["id"], name=panel["name"], result=result))
            if panel.get("crop"):
                reports[-1]["crop"] = panel["crop"]
            for original in result["texts"]:
                text = copy.deepcopy(original)
                text["id"] = prefix + text["id"]
                for key in ("expected_origins_pt", "original_scaled_origins_pt"):
                    text[key] = [
                        [
                            origin_x + x * math.cos(angle) - y * math.sin(angle),
                            origin_y + x * math.sin(angle) + y * math.cos(angle),
                        ]
                        for x, y in text[key]
                    ]
                combined["texts"].append(text)
        auxiliary_layers = {}
        catalog = FontCatalog(runtime.fonts, audit_cache=self.workspace / "cache")
        for shape in self.project["shapes"]:
            if shape.get("visible", True):
                name = "Panel labels" if shape.get("panel_id") else "Annotations"
                if name not in auxiliary_layers:
                    layer = etree.SubElement(root, f"{{{SVG}}}g")
                    layer.set(f"{{{INKSCAPE}}}groupmode", "layer")
                    layer.set(f"{{{INKSCAPE}}}label", name)
                    auxiliary_layers[name] = layer
                expected += self._shape(auxiliary_layers[name], shape, catalog, combined)
        svg = folder / "figure.svg"
        svg.write_bytes(etree.tostring(root, xml_declaration=True, encoding="utf-8"))
        candidate = folder / "figure.ai"
        # V2 prioritizes complete editable text: a clipping boundary may not
        # delete characters from the native file.  Released clips are reported
        # as warnings; the legacy path keeps its stricter failure behavior.
        v2_panels = any(p["layout_config"].get("engine") == "v2" for p in self.project["panels"])
        visible_cleanup = [
            panel_cleanup(p) for p in self.project["panels"] if p["visible"]
        ]
        runtime.cleanup_options["remove_backgrounds"] = all(
            options["remove_backgrounds"] for options in visible_cleanup
        )
        runtime.cleanup_options["warn_page_text_clip"] = not v2_panels
        runtime.cleanup_options["retain_all_text_clips"] = v2_panels
        runtime.cleanup_options["crop_windows"] = crop_windows
        runtime.write(svg, candidate)
        checks = native_check(candidate, expected)
        with pymupdf.open(candidate) as doc:
            if len(doc) != 1 or max(abs(doc[0].rect.width - w), abs(doc[0].rect.height - h)) > 0.01 * MM:
                raise ValueError("Export artboard validation failed")
            validate_export(doc[0], combined, catalog)
            if not combined["glyph_validation"]["passed"]:
                outliers = combined["glyph_validation"].get("outliers", [])[:5]
                raise ValueError(
                    "Native export glyph displacement exceeds 0.05 pt "
                    f"(maximum {combined['glyph_validation']['maximum_displacement_pt']:.4f} pt; "
                    f"outliers {outliers})"
                )
            preview_dpi = min(300, max(1, int(72 * math.sqrt(30_000_000 / (w * h)))))
            doc[0].get_pixmap(dpi=preview_dpi).save(str(folder / "preview.png"))
        warnings = [f"{p['name']}: {warning}" for p in reports for warning in p["result"].get("warnings", [])]
        warnings.extend(
            change["warning"]
            for change in runtime.last_cleanup.get("flat_artwork", {}).get("changes", [])
            if change.get("warning")
        )
        overlaps = panel_overlap_warnings(self.project["panels"])
        warnings.extend(
            f"Panel bounds overlap: {entry['first']} / {entry['second']}. Review placement after size changes; export retained all objects."
            for entry in overlaps
        )
        def normalized_layout(status):
            return {
                "LAYOUT_PASS": "OPTIMIZED",
                "OPTIMIZED": "OPTIMIZED",
                "LAYOUT_PARTIAL": "PARTIALLY_OPTIMIZED",
                "PARTIALLY_OPTIMIZED": "PARTIALLY_OPTIMIZED",
                "LAYOUT_FALLBACK": "FALLBACK",
                "FALLBACK": "FALLBACK",
            }.get(status, "UNCHANGED")

        layout_statuses = [
            normalized_layout(p["result"].get("layout_status", "UNCHANGED")) for p in reports
        ]
        if any(status == "FALLBACK" for status in layout_statuses):
            layout_status = "FALLBACK"
        elif any(status == "PARTIALLY_OPTIMIZED" for status in layout_statuses):
            layout_status = "PARTIALLY_OPTIMIZED"
        elif any(status == "OPTIMIZED" for status in layout_statuses):
            layout_status = "OPTIMIZED"
        else:
            layout_status = "UNCHANGED"
        final_conflicts = combined["layout"].get("new_text_overlaps", [])
        final_overflow = combined["layout"].get("artboard_overflow", [])
        text_ids = [text["id"] for text in combined["texts"]]
        for first, second in final_conflicts:
            warnings.append(
                f"Exported glyph overlap: {text_ids[first]} / {text_ids[second]} "
                "(full-font outline measurement)."
            )
        for ident in final_overflow:
            warnings.append(f"Exported text lies outside the artboard: {ident}.")
        scaling_ok = all(
            (p["result"].get("scaling_compliance") or {}).get("passed", True) for p in reports
        )
        typography_ok = all(
            (p["result"].get("typography_compliance") or {}).get("passed", True) for p in reports
        )
        scientific_ok = all(
            (p["result"].get("scientific_integrity") or {}).get("passed", True) for p in reports
        )
        warnings = list(dict.fromkeys(warnings))
        panel_failed = any(p["result"].get("quality_status") == "FAILED" for p in reports)
        quality_status = (
            "FAILED"
            if panel_failed
            or not combined["glyph_validation"]["passed"]
            or not (scaling_ok and typography_ok and scientific_ok)
            else "PASS_WITH_WARNINGS"
            if warnings
            else "PASS"
        )
        report = dict(
            export_status="EXPORT_PASS",
            layout_status=layout_status,
            final_layout_validation=dict(
                new_text_overlaps=final_conflicts,
                artboard_overflow=final_overflow,
                measurement="exported glyph positions and full-font outlines",
            ),
            scaling_compliance=dict(
                passed=all(
                    (p["result"].get("scaling_compliance") or {}).get("passed", True)
                    for p in reports
                ),
                panels=[
                    p["result"].get("scaling_compliance") for p in reports
                ],
            ),
            typography_compliance=dict(
                passed=all(
                    (p["result"].get("typography_compliance") or {}).get("passed", True)
                    for p in reports
                ),
                panels=[
                    p["result"].get("typography_compliance") for p in reports
                ],
            ),
            scientific_integrity=dict(
                passed=all(
                    (p["result"].get("scientific_integrity") or {}).get("passed", True)
                    for p in reports
                ),
                panels=[
                    p["result"].get("scientific_integrity") for p in reports
                ],
            ),
            layout_quality=dict(
                status=layout_status,
                panels=[p["result"].get("layout_quality") for p in reports],
                residual_exported_glyph_conflicts=len(final_conflicts),
                residual_artboard_overflow=len(final_overflow),
            ),
            quality_status=quality_status,
            warnings=warnings,
            panel_overlaps=overlaps,
            native=checks,
            panels=reports,
            artboard=self.project["artboard"],
            preview_dpi=preview_dpi,
            adobe_runtime_required=False,
            preview_only_rasterization=True,
            expected_texts=combined["texts"],
            glyph_validation=combined["glyph_validation"],
        )
        atomic_bytes(output, candidate.read_bytes())
        atomic_bytes(output.with_suffix(".report.json"), json.dumps(report, indent=2).encode())
        atomic_bytes(output.with_suffix(".png"), (folder / "preview.png").read_bytes())
        return report

    def _shape(self, root, shape, catalog, combined):
        kind = shape["type"]
        x, y = shape.get("x_pt", 0), shape.get("y_pt", 0)
        bound = next((p for p in self.project["panels"] if p["id"] == shape.get("panel_id")), None)
        if bound:
            if not bound["visible"]:
                return 0
            x, y = x + bound["x_pt"], y + bound["y_pt"]
        group = etree.SubElement(
            root,
            f"{{{SVG}}}g",
            transform=f"translate({x * PX},{y * PX}) rotate({shape.get('rotation_deg', 0)})",
        )
        color = shape.get("color", "#000000")
        if kind == "text":
            family, size = shape.get("font_family", "Arial"), shape.get("font_size_pt", 8)
            text = etree.SubElement(group, f"{{{SVG}}}text", x="0", y="0")
            text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            text.set(
                "style",
                f"font-family:{family};font-size:{size * PX}px;fill:{color};stroke:none;font-feature-settings:'kern' 0;font-variant-ligatures:none",
            )
            record = dict(
                id=shape["id"],
                text="",
                fonts=[],
                sizes_pt=[],
                expected_origins_pt=[],
                original_scaled_origins_pt=[],
                intentional_change=True,
            )
            advance = 0
            angle = math.radians(shape.get("rotation_deg", 0))
            default_weight = shape.get("font_weight", "normal")
            default_style = shape.get("font_style", "normal")
            for part in shape.get("runs", [dict(text=shape.get("text", "A"))]):
                part_style = part.get("style", default_style) or "normal"
                part_weight = part.get("weight", default_weight) or "normal"
                style = (2 if part_style == "italic" else 0) | (1 if part_weight == "bold" else 0)
                faces = [
                    (ps, f)
                    for ps, f in catalog.fonts.items()
                    if (f["name"].getDebugName(16) or f["name"].getDebugName(1)) == family
                    and f["head"].macStyle & 3 == style
                ]
                if not faces:
                    raise ValueError(f"Missing exact auxiliary text font: {family}, style {style}")
                ps, face = faces[0]
                span = etree.SubElement(text, f"{{{SVG}}}tspan")
                span.text = part["text"]
                run_size = part.get("font_size_pt", size)
                shift = part.get("baseline_shift_pt", 0)
                finite(run_size, "Run font size", True)
                finite(shift, "Baseline shift")
                span.set(
                    "style",
                    f"font-style:{part_style};font-weight:{part_weight};font-size:{run_size * PX}px;baseline-shift:{shift * PX}px",
                )
                for char in part["text"]:
                    glyph = face.getBestCmap().get(ord(char))
                    if glyph is None:
                        raise ValueError(f"Missing character {char!r} in {ps}")
                    record["text"] += char
                    record["fonts"].append(ps)
                    record["sizes_pt"].append(run_size)
                    record["expected_origins_pt"].append(
                        [
                            x + advance * math.cos(angle) + shift * math.sin(angle),
                            y + advance * math.sin(angle) - shift * math.cos(angle),
                        ]
                    )
                    advance += face["hmtx"][glyph][0] / face["head"].unitsPerEm * run_size
            record["original_scaled_origins_pt"] = copy.deepcopy(record["expected_origins_pt"])
            combined["texts"].append(record)
            return 1
        w, h = shape.get("width_pt", 30) * PX, shape.get("height_pt", 20) * PX
        if kind == "rectangle":
            node = etree.SubElement(group, f"{{{SVG}}}rect", width=str(w), height=str(h))
        elif kind == "ellipse":
            node = etree.SubElement(
                group, f"{{{SVG}}}ellipse", cx=str(w / 2), cy=str(h / 2), rx=str(w / 2), ry=str(h / 2)
            )
        elif kind in ("line", "arrow", "bracket"):
            d = f"M0 0 L{w} {h}"
            if kind == "arrow":
                angle = math.atan2(h, w)
                for offset in (-0.45, 0.45):
                    d += f" M{w - 7 * math.cos(angle + offset)} {h - 7 * math.sin(angle + offset)} L{w} {h}"
            if kind == "bracket":
                d = f"M0 {h} L0 0 L{w} 0 L{w} {h}"
            node = etree.SubElement(group, f"{{{SVG}}}path", d=d)
        else:
            raise ValueError(f"Unsupported auxiliary shape: {kind}")
        node.set("style", f"fill:none;stroke:{color};stroke-width:{shape.get('stroke_width_pt', 0.5) * PX}")
        return 0

    @cache_consumer
    @serialized_stage
    def preview_panel(self, panel):
        geometry, report = self.prepare_panel(panel)
        png = geometry.with_suffix(".png")
        manifest = png.with_suffix(".png.manifest.json")
        if not valid(manifest, [png]):
            runtime = NativeRuntime()
            temporary = png.with_name("preview-" + uuid.uuid4().hex + ".png")
            run(
                [
                    runtime.inkscape,
                    str(geometry),
                    "--export-type=png",
                    "--export-dpi=150",
                    "--export-filename=" + str(temporary),
                ],
                runtime.env,
            )
            temporary.replace(png)
            seal(manifest, [png])
        return png, report


def panel_compliance(result, panel, engine):
    """Separate mandatory contractual checks from best-effort layout quality."""
    mode = panel.get("layout_config", {}).get("mode", "fixed_width")
    final_width, final_height = result.get("final_size_pt", [0, 0])
    scaling = dict(
        passed=abs(final_width - panel["width_pt"]) <= 0.01,
        requested_pt=[panel["width_pt"], panel["height_pt"]],
        final_pt=[final_width, final_height],
        mode=mode,
        violations=[],
    )
    if mode in ("strict_size", "fixed", "adaptive", "fixed_height"):
        if abs(final_height - panel["height_pt"]) > 0.01:
            scaling["passed"] = False
    if not scaling["passed"]:
        scaling["violations"].append(
            f"final size {final_width:.4f}×{final_height:.4f} pt does not satisfy "
            f"requested {panel['width_pt']:.4f}×{panel['height_pt']:.4f} pt ({mode})"
        )

    typography = panel.get("typography_config", {})
    texts = result.get("texts", [])
    non_tick = [
        (text.get("id"), text.get("final_body_size_pt"))
        for text in texts
        if text.get("role") != "tick_label" and text.get("final_body_size_pt")
    ]
    tick = [
        (text.get("id"), text.get("final_body_size_pt"))
        for text in texts
        if text.get("role") == "tick_label" and text.get("final_body_size_pt")
    ]
    configured_min = typography.get("min_font_size_pt")
    configured_tick_min = typography.get("min_tick_font_size_pt")
    preferred_tick = typography.get("preferred_tick_font_size_pt")
    violations = []
    if configured_min is not None:
        violations.extend(
            f"{ident} body {size:.3f} pt is below the requested minimum {configured_min:g} pt"
            for ident, size in non_tick
            if size < configured_min - 0.05
        )
    if configured_tick_min is not None and (configured_min is not None or preferred_tick is not None):
        violations.extend(
            f"{ident} tick body {size:.3f} pt is below the tick minimum {configured_tick_min:g} pt"
            for ident, size in tick
            if size < configured_tick_min - 0.05
        )
    if typography.get("mode") == "target" and not (
        configured_min is not None or preferred_tick is not None
    ):
        target = typography.get("target_font_size_pt")
        if target:
            violations.extend(
                f"{ident} body {size:.3f} pt differs from target {target:g} pt"
                for ident, size in non_tick + tick
                if abs(size - target) > 0.15
            )
    typography_result = dict(
        passed=not violations,
        mode=typography.get("mode", "proportional"),
        body_min_pt=min((size for _, size in non_tick), default=None),
        tick_min_pt=min((size for _, size in tick), default=None),
        configured_body_min_pt=configured_min,
        configured_tick_min_pt=configured_tick_min,
        preferred_tick_pt=preferred_tick,
        violations=violations,
    )

    layout = result.get("layout_v2") or {}
    validation = layout.get("validation") or {}
    characters = bool(validation.get("character_inventory_passed", True))
    graphics = bool(validation.get("graphic_payloads_unchanged", True))
    if result.get("annotation_layout") is not None:
        # Leader paths are the only authorized payload edits; anything else is
        # an unexplained scientific-object change.
        graphics = graphics or not validation.get("unexplained_graphic_changes")
    integrity_violations = []
    if not characters:
        integrity_violations.append("editable character inventory changed")
    if not graphics:
        integrity_violations.append("painted object payload changed without authorization")
    scientific = dict(
        passed=not integrity_violations,
        character_inventory=characters,
        graphic_payloads=graphics,
        engine=engine,
        violations=integrity_violations,
    )
    return dict(
        scaling_compliance=scaling,
        typography_compliance=typography_result,
        scientific_integrity=scientific,
    )


def panel_overlap_warnings(panels):
    """Report panel footprint overlap, without inferring data occlusion."""
    from shapely.geometry import Polygon

    footprints = []
    for p in panels:
        if not p.get("visible", True):
            continue
        angle = math.radians(p.get("rotation_deg", 0))
        corners = [(0, 0), (p["width_pt"], 0), (p["width_pt"], p["height_pt"]), (0, p["height_pt"])]
        shape = Polygon(
            [
                (
                    p["x_pt"] + x * math.cos(angle) - y * math.sin(angle),
                    p["y_pt"] + x * math.sin(angle) + y * math.cos(angle),
                )
                for x, y in corners
            ]
        )
        footprints.append((p, shape))
    result = []
    for i, (a, first) in enumerate(footprints):
        for b, second in footprints[i + 1 :]:
            area = first.intersection(second).area
            if area > 0.01:
                result.append(
                    dict(first=a.get("name", a["id"]), second=b.get("name", b["id"]), area_pt2=area)
                )
    return result


def reconcile_panel_width(target, result, requested_width, reference_width):
    """Retain automatic width expansion on initial preparation and reconciliation."""
    factor = (
        1.0 if abs(requested_width - reference_width) < 1e-7 else requested_width / result["final_size_pt"][0]
    )
    scale_formatted_panel(target, result, factor)


def scale_formatted_panel(target, result, factor):
    """Scale an already formatted scene without reflowing its text or geometry."""
    if abs(factor - 1) < 1e-12:
        return
    root = etree.parse(str(target)).getroot()
    group = etree.Element(f"{{{SVG}}}g", transform=f"scale({factor:.15g})")
    for child in list(root):
        if isinstance(child.tag, str) and etree.QName(child).localname not in (
            "defs",
            "metadata",
            "namedview",
        ):
            group.append(child)
    root.append(group)

    def multiply(value):
        if isinstance(value, list):
            return [multiply(v) for v in value]
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value * factor
        return value

    annotation_seen = set()

    def annotation_dimensions(value):
        if id(value) in annotation_seen:
            return
        annotation_seen.add(id(value))
        for key in ("moves", "final_boxes"):
            if key in value:
                value[key] = {k: multiply(v) for k, v in value[key].items()}
        for record in value.get("graph", []):
            for key in ("bbox", "reference_bbox", "panel_bounds", "target", "leader_points", "data_offset"):
                if record.get(key) is not None:
                    record[key] = multiply(record[key])
            record["data_scale"] *= factor
        for key in ("before", "after", "annotation_conflicts_before", "annotation_conflicts_after"):
            for row in value.get(key, []):
                for area_key in ("reference_area_pt2", "area_pt2", "excess_area_pt2"):
                    if area_key in row:
                        row[area_key] *= factor**2
        for key in ("before_excess_area_pt2", "after_excess_area_pt2"):
            if key in value:
                value[key] *= factor**2
        for key in ("mean_displacement_pt", "max_displacement_pt", "data_endpoint_error_pt"):
            if key in value:
                value[key] *= factor
        for record in value.get("updated_leaders", {}).values():
            for key in ("data_endpoint", "text_endpoint"):
                record[key] = multiply(record[key])

    def dimensions(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in ("configs", "original_size_pt", "original_body_size_pt"):
                    continue
                if key == "annotation_layout":
                    annotation_dimensions(item)
                    continue
                if key.endswith("_pt") or key in ("data_bounds", "text_bounds"):
                    value[key] = multiply(item)
                else:
                    dimensions(item)
        elif isinstance(value, list):
            for item in value:
                dimensions(item)

    dimensions(result)
    width, height = result["final_size_pt"]
    root.set("width", f"{width}pt")
    root.set("height", f"{height}pt")
    root.set("viewBox", f"0 0 {width * PX} {height * PX}")
    result["post_format_scale"] = factor
    etree.ElementTree(root).write(str(target), encoding="utf-8", xml_declaration=True)
