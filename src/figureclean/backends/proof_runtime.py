"""Shared native page preparation and PROOF writing, without Adobe runtime calls."""

import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from .errors import ExportError
from .proof_geometry import adapt
from ..audit import StageAudit
from ..text.font_index import FontIndex, pdf_font_names


def _file_digest(path, size=None, mtime_ns=None, ctime_ns=None):
    """Hash contents even when a filesystem coalesces same-size write timestamps."""
    return hashlib.sha256(Path(path).read_bytes()).digest()


def _installed_si_digest(directory, revision=None, version=None):
    """Hash actual dependency bytes, including in-place edits within one process."""
    digest = hashlib.sha256()
    for path in sorted(Path(directory).rglob("*.py")):
        digest.update(str(path).encode())
        digest.update(path.read_bytes())
    return digest.digest()


class NativeRuntime:
    def __init__(
        self,
        font_files=None,
        font=None,
        *,
        font_discovery=True,
        fallback_font="Arial",
        repair_resources="off",
    ):
        root = Path(os.environ.get("FIGURECLEAN_ROOT", Path.cwd()))
        inkscape = os.environ.get(
            "FIGURECLEAN_INKSCAPE", str(Path.home() / ".local/opt/figureclean/squashfs-root/AppRun")
        )
        si = Path(os.environ.get("FIGURECLEAN_SI_PATH", root / "third_party/Scientific-Inkscape")).resolve()
        proof = os.environ.get("FIGURECLEAN_PROOF")
        env = os.environ.copy()
        env["INKSCAPE_COMMAND"] = inkscape
        config = Path.home() / ".local/opt/figureclean/fonts.conf"
        if config.exists():
            env.setdefault("FONTCONFIG_FILE", str(config))
        fonts = (
            list(font_files)
            if font_files
            else [p for p in os.environ.get("FIGURECLEAN_FONT_FILES", "").split(os.pathsep) if p]
        )
        if not fonts:
            fonts = [str(p) for p in Path("/mnt/c/Windows/Fonts").glob("arial*.ttf")]
        if font:
            # Fontconfig locates installed faces; configured_text verifies the exact family/style.
            for style in ("Regular", "Bold", "Italic", "Bold Italic"):
                matched = subprocess.run(
                    ["fc-match", "-f", "%{file}", f"{font}:style={style}"],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                candidate = matched.stdout.strip()
                if matched.returncode == 0 and Path(candidate).is_file() and candidate not in fonts:
                    fonts.append(candidate)
        if not si.joinpath("scientific_inkscape/flatten_plots.py").exists():
            raise ValueError("Configure FIGURECLEAN_SI_PATH with Scientific Inkscape")
        work = Path(os.environ.get("FIGURECLEAN_WORKDIR", root / ".figureclean-work")).resolve()
        work.mkdir(parents=True, exist_ok=True)
        self.root, self.inkscape, self.si = root.resolve(), inkscape, si
        self.proof, self.env, self.fonts, self.work = proof, env, fonts, work
        self.font = font
        self.font_discovery = font_discovery
        self.fallback_font = fallback_font
        self.repair_resources = repair_resources
        self.index = FontIndex(fonts, env=env) if font_discovery else None
        self.resource_repairs = []
        self._preflight = False
        self.cleanup_options = {}

    def preflight(self):
        """Fail with an actionable message before any per-page work starts."""
        if self._preflight:
            return
        inkscape = Path(self.inkscape)
        if not (inkscape.is_file() or shutil.which(self.inkscape)):
            raise ExportError(
                "ENV_MISSING",
                "preflight",
                f"Inkscape not found at {self.inkscape}; set FIGURECLEAN_INKSCAPE",
            )
        if self.proof:
            if not (Path(self.proof).is_file() or shutil.which(self.proof)):
                raise ExportError("ENV_MISSING", "preflight", f"PROOF writer not found: {self.proof}")
        elif not shutil.which("docker"):
            raise ExportError(
                "ENV_MISSING",
                "preflight",
                "Docker is required for the PROOF writer; install Docker or set FIGURECLEAN_PROOF",
            )
        if self.font and not shutil.which("fc-match"):
            raise ExportError(
                "ENV_MISSING", "preflight", f"fc-match is required to resolve font family {self.font!r}"
            )
        self._preflight = True

    def measure_command(self, args):
        """Read-only query through the persistent build container.

        The disposable isolated writer is required for untrusted AI output, but
        spawning one container per `--query-all` measurement makes bounded
        multi-candidate layout prohibitively slow.  Query-all only reads the
        mounted scene, so the shared build container is used here.
        """
        if self.proof:
            return [self.proof, *args]
        mapped = [a.replace(str(self.root), "/project") for a in args]
        return [
            "docker",
            "exec",
            "-e",
            "LD_LIBRARY_PATH=/opt/proof-deps/lib:/opt/proof-deps/lib/x86_64-linux-gnu:/work/build/lib",
            "-e",
            "FONTCONFIG_FILE=/work/fonts.conf",
            "-e",
            "INKSCAPE_DATADIR=/work/PROOF-vector-workspace/share",
            "figureclean-proof-build",
            "/work/build/bin/inkscape",
            *mapped,
        ]

    def command(self, args):
        if self.proof:
            return [self.proof, *args]
        mapped = [a.replace(str(self.root), "/project") for a in args]
        if os.environ.get("FIGURECLEAN_WORKER_CONTAINER"):
            from .proof_container import isolated_command

            return isolated_command(self.root, mapped)
        return [
            "docker",
            "exec",
            "-e",
            "LD_LIBRARY_PATH=/opt/proof-deps/lib:/opt/proof-deps/lib/x86_64-linux-gnu:/work/build/lib",
            "-e",
            "FONTCONFIG_FILE=/work/fonts.conf",
            "-e",
            "INKSCAPE_DATADIR=/work/PROOF-vector-workspace/share",
            "figureclean-proof-build",
            "/work/build/bin/inkscape",
            *mapped,
        ]

    def prepare(self, pdf_bytes, folder, options):
        from .proof_export import run, logger

        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        original, imported, flat, geometry = [
            folder / n for n in ("input.pdf", "import.svg", "flat.svg", "geometry.svg")
        ]
        self.cleanup_options = dict(options)
        audit = StageAudit(folder / "stage-audit.json")
        self.audit = audit
        source_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
        with audit.stage("original_pdf") as entry:
            from ..pdf_validation import repair_undefined_fonts, validate_pdf_resources

            repairs = []
            if options.get("repair_resources", self.repair_resources) != "off":
                pdf_bytes, repairs = repair_undefined_fonts(pdf_bytes)
            self.resource_repairs = repairs
            validate_pdf_resources(pdf_bytes)
            original.write_bytes(pdf_bytes)
            entry.update(
                sha256=hashlib.sha256(pdf_bytes).hexdigest(),
                source_sha256=source_sha256,
                bytes=len(pdf_bytes),
                resource_repairs=repairs,
            )
        font_paths = list(self.fonts)
        if self.fallback_font == "none":
            font_policy = dict(strategy="strict_original")
        else:
            font_policy = dict(
                strategy="character_level_fallback",
                family=self.fallback_font or "Arial",
            )
        if self.font_discovery and self.index is not None:
            names = pdf_font_names(pdf_bytes)
            font_paths.extend(self.index.paths_for(names))
            font_paths.extend(self.index.paths_for(["Helvetica", "DejaVuSans", "Symbol"]))
            if self.fallback_font not in (None, "none"):
                font_paths.extend(self.index.paths_for([self.fallback_font]))
        seen_fonts = set()
        font_paths = [path for path in font_paths if not (path in seen_fonts or seen_fonts.add(path))]
        self.stage = "PDF import"
        logger.info("Stage: %s", self.stage)
        audit.run(
            "scientific_inkscape_import",
            run,
            [
                self.inkscape,
                str(original),
                "--pdf-font-strategy=keep",
                "--export-type=svg",
                "--export-filename=" + str(imported),
            ],
            self.env,
        )
        self.stage = "logical text restoration"
        logger.info("Stage: %s", self.stage)
        audit.run(
            "scientific_inkscape_import",
            run,
            [
                sys.executable,
                str(Path(__file__).with_name("scientific_worker.py")),
                str(imported),
                str(flat),
                str(self.si),
                json.dumps(
                    dict(
                        fixtext=True,
                        deepungroup=True,
                        removerectw=options.get("remove_backgrounds", True),
                        removeduppaths=options.get("remove_duplicates", True),
                        removetextclips=options.get("release_text_clipping", True),
                    )
                ),
            ],
            self.env,
        )
        self.stage = "original glyph geometry adaptation"
        logger.info("Stage: %s", self.stage)
        geometry_options = {
            k: v
            for k, v in options.items()
            if k
            in (
                "font",
                "min_font_size",
                "max_font_size",
                "remove_backgrounds",
                "canvas_width",
                "canvas_height",
                "fallback_font_family",
                "font_resolution",
            )
        }
        font_policy = options.get("font_resolution") or font_policy
        geometry_options["font_resolution"] = font_policy
        geometry_timings = {}
        geometry_options["timings"] = geometry_timings
        try:
            scene = audit.run(
                "geometry_adapter", adapt, pdf_bytes, flat, geometry, font_paths, **geometry_options
            )
        except ValueError as exc:
            if not str(exc).startswith("Incomplete SI membership"):
                raise
            audit.run(
                "scientific_inkscape_import",
                run,
                [
                    sys.executable,
                    str(Path(__file__).with_name("scientific_positions_worker.py")),
                    str(flat),
                    str(flat) + ".positions.json",
                    str(self.si),
                ],
                self.env,
            )
            scene = audit.run(
                "geometry_adapter", adapt, pdf_bytes, flat, geometry, font_paths, **geometry_options
            )
        except KeyError as exc:
            raise ExportError(
                "FONT_UNRESOLVED",
                "geometry_adapter",
                f"missing original font or text resource: {exc}. Supply --font-file or enable font discovery.",
            ) from exc
        audit.timings("geometry_adapter", geometry_timings)
        scene["resource_repairs"] = self.resource_repairs
        scene["font_policy"] = font_policy
        scene["font_files"] = font_paths
        self.fonts = list(dict.fromkeys([*self.fonts, *font_paths]))
        audit.check(
            "geometry_adapter",
            "source_glyph_membership",
            "PASS",
            {
                "logical_objects": len(scene["texts"]),
                "characters": sum(len(text["logical"]["glyphs"]) for text in scene["texts"]),
                "scope": "Visible source glyph membership; omitted whitespace is audited separately; graphics and native import are unverified",
            },
        )
        # Flattener may center text as an internal representation. It is not
        # evidence that the original PDF intended centered resizing.
        from lxml import etree
        from .proof_geometry import properties

        imported_root = etree.parse(str(imported))
        by_id = {n.get("id"): n for n in imported_root.xpath('//*[local-name()="text"]')}
        for record in scene["texts"]:
            node = by_id.get(record["id"])
            record["source_text_anchor"] = properties(node).get("text-anchor") if node is not None else None
            record["alignment_provenance"] = (
                "pre-Flattener PDF import; unspecified alignment needs geometry inference"
            )
        # Remove proven redundant paints before assigning graphics to layout
        # cells. A page background is not owned by an individual data frame.
        from .native_cleanup import clean_svg

        cleaned = folder / "geometry-clean.svg"
        cleanup_timings = {}
        cleanup = audit.run(
            "geometry_adapter",
            clean_svg,
            geometry,
            cleaned,
            self.inkscape,
            self.env,
            remove_backgrounds=options.get("remove_backgrounds", True),
            promote_text_opacity=bool(options.get("single_cleanup")),
            timings=cleanup_timings,
        )
        audit.timings(
            "geometry_adapter", {f"preclean_{name}": value for name, value in cleanup_timings.items()}
        )
        cleaned.replace(geometry)
        self.prepared_cleanup = cleanup
        self.cleaned_sha = hashlib.sha256(geometry.read_bytes()).hexdigest()
        removed = {
            change["id"]
            for change in cleanup["changes"]
            if change["kind"] == "unoccluding_white_rectangle_removed"
        }
        scene["pre_layout_cleanup"] = cleanup
        scene["removed_background_graphics"] = [
            graphic for graphic in scene["graphics"] if graphic["id"] in removed
        ]
        scene["graphics"] = [graphic for graphic in scene["graphics"] if graphic["id"] not in removed]
        return geometry, scene

    def write(self, geometry, output, *, cleanup=True):
        from .proof_export import run, logger
        from .proof_colors import prepare_writer_colors

        geometry, output = Path(geometry).resolve(), Path(output).resolve()
        writer_started = time.perf_counter()

        if not self.proof and not Path(geometry).resolve().is_relative_to(self.root):
            raise ValueError("Docker PROOF requires temporary files inside FIGURECLEAN_ROOT")
        reuse_cleanup = (
            cleanup
            and bool(self.cleanup_options.get("single_cleanup"))
            and getattr(self, "cleaned_sha", None) == hashlib.sha256(geometry.read_bytes()).hexdigest()
        )
        if cleanup and not reuse_cleanup:
            from .native_cleanup import clean_svg

            logger.info("Stage: final background and clipping cleanup")
            cleaned = Path(output).with_suffix(".clean.svg")
            self.last_cleanup = clean_svg(
                geometry,
                cleaned,
                self.inkscape,
                self.env,
                remove_backgrounds=self.cleanup_options.get("remove_backgrounds", True),
            )
            Path(output).with_suffix(".cleanup.json").write_text(json.dumps(self.last_cleanup, indent=2))
            logger.info(
                "Final cleanup: %d changes; %d necessary/unsupported clips retained",
                len(self.last_cleanup["changes"]),
                self.last_cleanup["remaining_clip_count"],
            )
            geometry = cleaned
            if hasattr(self, "audit"):
                self.audit.timings(
                    "proof_native_writer", {"cleanup": round(time.perf_counter() - writer_started, 4)}
                )
        elif cleanup:
            self.last_cleanup = copy.deepcopy(self.prepared_cleanup)
            logger.info("Final cleanup reused from the prepared geometry")
            if hasattr(self, "audit"):
                self.audit.timings("proof_native_writer", {"cleanup_reused": 1.0})
        if cleanup:
            from .flat_artwork import flatten_artwork

            flat = output.with_suffix(".flat.svg")
            logger.info("Stage: resolving clips and flattening final artwork")
            try:
                flat_report = flatten_artwork(
                    geometry,
                    flat,
                    self.inkscape,
                    self.env,
                    warn_page_text_clip=self.cleanup_options.get("warn_page_text_clip", False),
                    crop_windows=self.cleanup_options.get("crop_windows"),
                    retain_all_text_clips=self.cleanup_options.get("retain_all_text_clips", False),
                )
            except Exception as exc:
                raise ExportError("ANIM_OUTPUT", "flat artwork", str(exc)) from exc
            self.last_cleanup["flat_artwork"] = flat_report
            self.last_cleanup["pre_flat_remaining_clips"] = self.last_cleanup.get("remaining_clips", [])
            self.last_cleanup["remaining_clips"] = flat_report["crop_masks"]
            self.last_cleanup["remaining_clip_count"] = flat_report["remaining_clip_count"]
            geometry = flat
        base_geometry = geometry
        color_started = time.perf_counter()
        writer_svg = output.with_suffix(".writer.svg")
        color_changes = prepare_writer_colors(geometry, writer_svg)
        if hasattr(self, "audit"):
            self.audit.timings(
                "proof_native_writer",
                {
                    "color_prep": round(time.perf_counter() - color_started, 4),
                    "writer": round(time.perf_counter() - writer_started, 4),
                },
            )
        if cleanup:
            self.last_cleanup["changes"].extend(color_changes)
            output.with_suffix(".cleanup.json").write_text(json.dumps(self.last_cleanup, indent=2))
        geometry = writer_svg
        logger.info("Stage: native AI serialization")
        try:
            run(
                self.command(
                    [
                        str(geometry),
                        "--export-extension=org.inkscape.output.ai.native",
                        "--export-filename=" + str(output),
                    ]
                ),
                self.env,
                stage="native AI serialization",
            )
        except ExportError as error:
            if error.code != "ANIM_OUTPUT" or "stretched or skewed" not in str(error).casefold():
                raise
            from lxml import etree

            from .native_cleanup import stroke_to_path, stretched_stroke_ids

            identifiers = stretched_stroke_ids(etree.parse(str(base_geometry)).getroot())
            if not identifiers:
                raise
            converted = output.with_suffix(".strokes.svg")
            stroke_started = time.perf_counter()
            try:
                stroke_to_path(base_geometry, converted, identifiers, self.inkscape, self.env)
            except Exception as exc:
                raise ExportError("ANIM_OUTPUT", "stroke-to-path", str(exc)[:2000]) from exc
            writer_svg = output.with_suffix(".writer-strokes.svg")
            extra = prepare_writer_colors(converted, writer_svg)
            if cleanup:
                self.last_cleanup.setdefault("changes", []).append(
                    dict(
                        kind="stretched_strokes_converted_to_paths",
                        ids=identifiers,
                        count=len(identifiers),
                    )
                )
                self.last_cleanup["changes"].extend(extra)
                output.with_suffix(".cleanup.json").write_text(json.dumps(self.last_cleanup, indent=2))
            logger.warning(
                "Writer rejected stretched strokes; converted %d stroke objects to filled paths",
                len(identifiers),
            )
            run(
                self.command(
                    [
                        str(writer_svg),
                        "--export-extension=org.inkscape.output.ai.native",
                        "--export-filename=" + str(output),
                    ]
                ),
                self.env,
                stage="native AI serialization",
            )
            if hasattr(self, "audit"):
                self.audit.timings(
                    "proof_native_writer",
                    {"stroke_to_path": round(time.perf_counter() - stroke_started, 4)},
                )
        if cleanup:
            from .proof_export import native_structure

            structure = native_structure(output)
            self.last_cleanup["native_structure"] = structure
            output.with_suffix(".cleanup.json").write_text(json.dumps(self.last_cleanup, indent=2))
            # Require exactly one intentional mask per cropped panel and no
            # residual source masks, opacity masks or ordinary groups.
            expected_masks = len(self.cleanup_options.get("crop_windows", {}))
            if structure != dict(group_count=0, clipping_mask_count=expected_masks, opacity_mask_count=0):
                output.unlink(missing_ok=True)
                raise ExportError("ANIM_OUTPUT", "flat artwork validation", str(structure))
        if hasattr(self, "audit"):
            self.audit.timings(
                "proof_native_writer", {"writer_total": round(time.perf_counter() - writer_started, 4)}
            )

    def plot_area_evidence(self, geometry, optimization, folder):
        """Reuse SI's plot detector as an independent structural cross-check."""
        from .proof_export import run

        folder = Path(folder)
        request, target = folder / "layout-request.json", folder / "layout-si.json"
        request.write_text(json.dumps(optimization))
        run(
            [
                sys.executable,
                str(Path(__file__).with_name("scientific_layout_worker.py")),
                str(geometry),
                str(request),
                str(target),
                str(self.si),
            ],
            self.env,
        )
        return json.loads(target.read_text())

    def fingerprint(self, stage="all", font_files=None):
        """Include actual engine, adapter, SI source and font identities in cache keys."""
        digest = hashlib.sha256()
        # SI identity comes from its actual source bytes, including uncommitted edits.
        digest.update(_installed_si_digest(self.si))
        import uharfbuzz

        digest.update(uharfbuzz.__version__.encode())
        # Parser, metrics and audit changes are dependencies too; omitting them
        # can reuse a scene produced by a different algorithm implementation.
        package = Path(__file__).resolve().parents[1]
        if stage == "geometry":
            sources = list((package / "text").rglob("*.py"))
            sources += list((package / "parsers").rglob("*.py"))
            sources += [
                Path(__file__).with_name(name)
                for name in (
                    "native_ai.py",
                    "proof_geometry.py",
                    "proof_runtime.py",
                    "native_cleanup.py",
                    "scientific_worker.py",
                    "scientific_positions_worker.py",
                )
            ]
            sources.extend([package / "audit.py", package / "fonts.py", package / "pdf_validation.py"])
        elif stage == "all":
            sources = list(package.rglob("*.py"))
        else:
            raise ValueError("Unknown fingerprint stage")
        sources += [Path(p) for p in (self.fonts if font_files is None else font_files)]
        for path in sorted(sources):
            digest.update(str(path).encode())
            digest.update(_file_digest(path))
        if stage == "all":
            if self.proof:
                digest.update(Path(self.proof).read_bytes())
                cmd = self.command(["--version"])
            else:
                cmd = ["docker", "exec", "figureclean-proof-build", "sha256sum", "/work/build/bin/inkscape"]
            identity = subprocess.run(cmd, env=self.env, capture_output=True, timeout=60, check=True)
            digest.update(identity.stdout)
        from importlib.metadata import version

        for dependency in ("PyMuPDF", "fonttools", "lxml", "numpy", "scipy", "pikepdf"):
            digest.update(f"{dependency}:{version(dependency)}".encode())
        digest.update(os.environ.get("FIGURECLEAN_BACKEND_VERSION", "").encode())
        importer = subprocess.run(
            [self.inkscape, "--version"], env=self.env, capture_output=True, timeout=30, check=True
        )
        digest.update(importer.stdout)
        return digest.hexdigest()
