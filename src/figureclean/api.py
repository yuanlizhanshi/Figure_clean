import json
from dataclasses import asdict
from pathlib import Path

from .config import CleanConfig
from .exporters.pdf_exporter import write_output
from .exporters.svg_exporter import export_svg
from .parsers.pdf_parser import parse_pdf
from .pipeline import run_pipeline
from .validation.rendering import render_pdf


class CleanResult:
    def __init__(self, data, original, config, source_path=None):
        self.config, self.source_path = config, source_path
        backend_report = None
        if config.backend == "scientific_inkscape":
            from .backends.scientific import clean

            self.data, backend_report = clean(data, config)
            self.changes, summaries, lineage = [], [], {}
            self.validation = backend_report["pages"]
            notes = ["Scientific Inkscape SVG grouping does not guarantee one Illustrator TextFrame"]
            if any(p["status"] == "rolled_back" for p in backend_report["pages"]):
                notes.append("Scientific Inkscape candidate failed fidelity checks; original page retained")
        else:
            self.data, self.changes, self.validation, notes, summaries, lineage = run_pipeline(data, config)
        typography_report = None
        if config.backend == "native" and (
            (config.merge_text and not config.optimize_text_encoding)
            or config.global_font
            or config.min_font_size is not None
            or config.max_font_size is not None
        ):
            from .exporters.typography import rewrite_text

            self.data, typography_report = rewrite_text(self.data, config)
            if typography_report["rewritten_pages"]:
                lineage = {}
        encoding_report = None
        if config.backend == "native" and config.optimize_text_encoding:
            from .text.pdf_rewriter import optimize_pdf

            self.data, encoding_report = optimize_pdf(self.data, config)
            if any(p["status"] == "accepted" for p in encoding_report["pages"]):
                lineage = {}
        self.document = parse_pdf(self.data, config)
        renamed = {}
        for obj in self.document.objects():
            ref = obj.source_reference
            pi = ref.get("page")
            idx = ref.get("operator_index")
            if ref.get("stream") == "page" and pi in lineage and idx is not None:
                origin = lineage[pi][idx]
                ref["original_operator_index"] = origin
                renamed[obj.id] = f"p{pi}:op{origin}"
                obj.id = renamed[obj.id]
        for obj in self.document.objects():
            obj.parent_id = renamed.get(obj.parent_id, obj.parent_id)
            obj.children = [renamed.get(child, child) for child in obj.children]
            obj.clip_ids = tuple(renamed.get(clip, clip) for clip in obj.clip_ids)

        self.original_stats = {**original.stats(), "file_size": len(data)}
        self.cleaned_stats = {**self.document.stats(), "file_size": len(self.data)}
        self.warnings = sorted(set(original.warnings + notes))
        self.report = dict(
            version="0.1.0",
            config=asdict(config),
            original_stats=self.original_stats,
            cleaned_stats=self.cleaned_stats,
            changes=self.changes,
            validation=self.validation,
            warnings=self.warnings,
            rules=summaries,
            rule_count_unit="content_stream_instructions",
            fonts=original.fonts,
            svg={},
            typography=typography_report,
            backend=backend_report,
            text_encoding=encoding_report,
            illustrator_import="Not tested; no Adobe application is invoked",
            source_mapping=(
                "External reconstruction: output IDs do not map to original PDF operators"
                if backend_report
                else "Text rewriting changes operator IDs; change records refer to pre-export PDF"
                if typography_report and typography_report["rewritten_pages"]
                else "Original operator IDs are retained for edited page streams; texttrace mappings are approximate"
            ),
        )
        self._svgs = {}

    @property
    def available_svg_pages(self):
        return tuple(sorted(self._svgs))

    def export_pdf(self, path=None):
        return write_output(self.data, path, self.source_path)

    def export_svg(self, path=None, page=0):
        if page not in self._svgs:
            self._svgs[page], self.report["svg"][str(page)] = export_svg(self.data, page, self.config)
        return write_output(self._svgs[page], path, self.source_path)

    def export_report(self, path=None):
        return write_output(
            json.dumps(self.report, ensure_ascii=False, indent=2).encode(), path, self.source_path
        )

    def render(self, page=0, dpi=150, background="white"):
        return render_pdf(self.data, page, dpi, background, self.config.max_render_pixels)


class FigureCleaner:
    def __init__(self, path, *, config=None):
        self.source_path = Path(path).resolve()
        self.config = config or CleanConfig()
        if self.source_path.stat().st_size > self.config.max_file_mb * 1024**2:
            raise ValueError("PDF exceeds file size limit")
        self._data = self.source_path.read_bytes()
        self._document = None
        self._result = None

    @classmethod
    def from_bytes(cls, pdf_bytes, *, config=None):
        self = cls.__new__(cls)
        self.source_path = None
        self.config = config or CleanConfig()
        self._data = bytes(pdf_bytes)
        self._document = None
        self._result = None
        if len(self._data) > self.config.max_file_mb * 1024**2:
            raise ValueError("PDF exceeds file size limit")
        return self

    @property
    def document(self):
        if self._document is None:
            self._document = parse_pdf(self._data, self.config)
        return self._document

    def analyze(self):
        doc = self.document
        return dict(
            stats={**doc.stats(), "file_size": len(self._data)}, fonts=doc.fonts, warnings=doc.warnings
        )

    def get_objects(self, page=None):
        return [o for o in self.document.objects() if page is None or o.page_index == page]

    def clean(self, config=None):
        selected = config or self.config
        # Recheck custom limits even if an analysis is already cached.
        original = self.document if selected == self.config else parse_pdf(self._data, selected)
        self._result = CleanResult(self._data, original, selected, self.source_path)
        return self._result

    def render(self, page=0, dpi=150, background="white"):
        return render_pdf(self._data, page, dpi, background, self.config.max_render_pixels)

    def reset(self):
        self._result = None
