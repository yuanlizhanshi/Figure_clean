import argparse
import json
import logging
import uuid
from pathlib import Path

from . import CleanConfig, FigureCleaner


def main():
    parser = argparse.ArgumentParser(description="Local structural cleaning of scientific PDFs")
    sub = parser.add_subparsers(dest="command", required=True)
    web = sub.add_parser("web", help="Start the packaged local website")
    web.add_argument("--host", default="127.0.0.1")
    web.add_argument("--port", type=int, default=8501)
    analyze = sub.add_parser("analyze")
    analyze.add_argument("input", type=Path)
    analyze.add_argument("--report", type=Path)
    for name in ("clean", "batch"):
        p = sub.add_parser(name)
        p.add_argument("input", type=Path)
        p.add_argument("--output" if name == "clean" else "--output-dir", type=Path, required=True)
        p.add_argument("--backend", choices=["native", "scientific_inkscape"], default="native")
        p.add_argument("--mode", choices=["safe", "standard", "custom"], default="safe")
        p.add_argument("--pages", help="Comma-separated zero-based page indices")
        p.add_argument("--report", type=Path)
        p.add_argument("--font", help="Installed global font, e.g. Arial")
        p.add_argument("--min-font-size", type=float)
        p.add_argument("--max-font-size", type=float)
        p.add_argument("--format", choices=["pdf", "svg"], default="pdf")
        for flag in (
            "remove-backgrounds",
            "merge-text",
            "simplify-clipping",
            "release-text-clipping",
            "remove-duplicates",
        ):
            p.add_argument("--" + flag, action=argparse.BooleanOptionalAction, default=True)
    native = sub.add_parser("export-ai", help="Export structured native AI without Adobe")
    native.add_argument("input", type=Path)
    native.add_argument("--output", type=Path, required=True)
    native.add_argument("--report", type=Path)
    native.add_argument("--pages", help="Comma-separated one-based page numbers; default all")
    native.add_argument("--font-file", action="append", help="Exact original font file; repeatable")
    native.add_argument("--font", help="Global font family, preserving bold/italic")
    native.add_argument("--min-font-size", type=float)
    native.add_argument("--max-font-size", type=float)
    native.add_argument("--log", type=Path, help="Persistent diagnostic log")
    for flag in ("remove-backgrounds", "remove-duplicates", "release-text-clipping"):
        native.add_argument("--" + flag, action=argparse.BooleanOptionalAction, default=True)
    native.add_argument("--canvas-width", type=float, help="Canvas width in pt, without scaling content")
    native.add_argument("--canvas-height", type=float, help="Canvas height in pt, without scaling content")
    compose = sub.add_parser("compose-ai", help="Compose multiple PDF panels into one native AI artboard")
    compose.add_argument("--job", type=Path, required=True)
    compose.add_argument("--output", type=Path, required=True)
    compose.add_argument("--report", type=Path)
    compose.add_argument("--log", type=Path)
    compose.add_argument("--cache-dir", type=Path)
    args = parser.parse_args()
    if args.command == "export-ai":
        log_path = args.log or Path("logs") / ("export-ai-" + uuid.uuid4().hex + ".log")
        log_path = log_path.resolve()
        if log_path in {p.resolve() for p in (args.input, args.output, args.report) if p}:
            parser.exit(1, "Log must not overwrite input, output or report\n")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            filename=log_path,
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
            force=True,
        )
        print(f"Log: {log_path}", flush=True)
    try:
        if args.command == "compose-ai":
            from .compose import compose_ai

            job = json.loads(args.job.read_text(encoding="utf-8"))
            if (
                not isinstance(job, dict)
                or set(job) - {"inputs", "config"}
                or not isinstance(job.get("inputs"), list)
            ):
                raise ValueError("Job requires inputs and optional config")
            inputs = [(args.job.resolve().parent / p).resolve() for p in job["inputs"]]
            log_path = (args.log or Path("logs") / ("compose-ai-" + uuid.uuid4().hex + ".log")).resolve()
            protected = inputs + [args.job.resolve()]
            outputs = [p.resolve() for p in (args.output, args.report, log_path) if p]
            if any(p in protected for p in outputs) or len(set(outputs)) != len(outputs):
                raise ValueError("Output, report and log must be distinct and must not overwrite inputs/job")
            log_path.parent.mkdir(parents=True, exist_ok=True)
            logging.basicConfig(
                filename=log_path,
                level=logging.INFO,
                format="%(asctime)s %(levelname)s %(name)s %(message)s",
                force=True,
            )
            logging.getLogger("figureclean.compose").info("Job %s", args.job)
            print(f"Log: {log_path}", flush=True)
            compose_ai(inputs, args.output, job.get("config"), report=args.report, cache_dir=args.cache_dir)
            print(f"{len(inputs)} PDFs -> {args.output}")
            return
        if args.command == "web":
            from .web.launcher import launch

            raise SystemExit(launch(args.host, args.port))
        if args.command == "export-ai":
            from .backends.proof_export import export_ai

            export_ai(
                args.input,
                args.output,
                report=args.report,
                font_files=args.font_file,
                remove_backgrounds=args.remove_backgrounds,
                remove_duplicates=args.remove_duplicates,
                release_text_clipping=args.release_text_clipping,
                canvas_width=args.canvas_width,
                canvas_height=args.canvas_height,
                font=args.font,
                min_font_size=args.min_font_size,
                max_font_size=args.max_font_size,
                pages=list(map(int, args.pages.split(","))) if args.pages else None,
            )
            print(f"{args.input} -> {args.output}")
            return
        if args.command == "analyze":
            report = FigureCleaner(args.input).analyze()
            text = json.dumps(report, indent=2, ensure_ascii=False)
            if args.report:
                if args.report.resolve() == args.input.resolve():
                    raise ValueError("Refusing to overwrite original")
                args.report.write_text(text)
            print(text)
            return
        config = CleanConfig(
            mode=args.mode,
            backend=args.backend,
            global_font=args.font,
            min_font_size=args.min_font_size,
            max_font_size=args.max_font_size,
            pages=list(map(int, args.pages.split(","))) if args.pages else None,
            remove_backgrounds=args.remove_backgrounds,
            merge_text=args.merge_text,
            simplify_clipping=args.simplify_clipping,
            release_text_clipping=args.release_text_clipping,
            remove_duplicates=args.remove_duplicates,
        )
        inputs = sorted(args.input.glob("*.pdf")) if args.command == "batch" else [args.input]
        if not inputs:
            raise ValueError("No PDF files found")
        failures = []
        for source in inputs:
            try:
                result = FigureCleaner(source).clean(config)
                target = (
                    args.output
                    if args.command == "clean"
                    else args.output_dir / (source.stem + "_clean." + args.format)
                )
                if target.suffix.lower() not in {".svg", ".pdf"}:
                    raise ValueError("Output extension must be .pdf or .svg")
                if target.suffix.lower() == ".svg":
                    pages = (
                        config.pages
                        if config.pages is not None
                        else list(range(result.cleaned_stats["pages"]))
                    )
                    for pi in pages:
                        result.export_svg(
                            target if len(pages) == 1 else target.with_name(f"{target.stem}_p{pi + 1}.svg"),
                            page=pi,
                        )
                else:
                    result.export_pdf(target)
                report_path = (
                    args.report
                    if args.command == "clean" and args.report
                    else target.with_name(target.stem + "_report.json")
                )
                result.export_report(report_path)
                print(f"{source} -> {target}")
            except Exception as exc:
                failures.append(f"{source}: {exc}")
        if failures:
            parser.exit(1, "\n".join(failures) + "\n")
    except Exception as exc:
        logging.getLogger("figureclean.export_ai").exception("Conversion failed")
        parser.exit(1, f"figureclean: {exc}\n")


if __name__ == "__main__":
    main()
