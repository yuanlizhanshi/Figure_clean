"""Build a before/after contact sheet from a bounded benchmark output."""

import argparse
import json
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageOps


def render_before(pdf, width=620):
    with pymupdf.open(pdf) as doc:
        page = doc[0]
        zoom = width / max(1.0, page.rect.width)
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)


def render_after(folder, width=620):
    candidates = sorted(folder.glob("*.png"), key=lambda path: path.stat().st_mtime)
    if not candidates:
        return None
    image = Image.open(candidates[-1]).convert("RGB")
    # Export previews include the full artboard; crop empty white margins so
    # the figure itself is comparable with the source page.
    gray = ImageOps.invert(image.convert("L"))
    box = gray.point(lambda value: 255 if value > 8 else 0).getbbox()
    if box:
        padded = (
            max(0, box[0] - 4),
            max(0, box[1] - 4),
            min(image.width, box[2] + 4),
            min(image.height, box[3] + 4),
        )
        image = image.crop(padded)
    ratio = width / image.width
    return image.resize((width, max(1, int(image.height * ratio))), Image.LANCZOS)


def fit(image, width, height, background=(255, 255, 255)):
    if image is None:
        return Image.new("RGB", (width, height), (245, 245, 245))
    ratio = min(width / image.width, height / image.height)
    resized = image.resize((max(1, int(image.width * ratio)), max(1, int(image.height * ratio))), Image.LANCZOS)
    canvas = Image.new("RGB", (width, height), background)
    canvas.paste(resized, ((width - resized.width) // 2, (height - resized.height) // 2))
    return canvas


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=str, default="")
    parser.add_argument("--sheet", type=Path, required=True)
    parser.add_argument("--cell-width", type=int, default=620)
    args = parser.parse_args()
    rows = [json.loads(line) for line in (args.output / "results.jsonl").read_text().splitlines()]
    indices = (
        [int(value) for value in args.samples.split(",")] if args.samples else list(range(min(6, len(rows))))
    )
    cell_w, cell_h = args.cell_width, 440
    columns = len(indices)
    margin, header = 12, 34
    sheet = Image.new(
        "RGB", (columns * (cell_w + margin) + margin, header + 2 * (cell_h + header) + margin), "white"
    )
    draw = ImageDraw.Draw(sheet)
    for column, index in enumerate(indices):
        row = rows[index]
        folder = args.output / f"sample-{index:03d}"
        report_path = next(iter(sorted(folder.glob("*.report.json"))), None)
        report = json.loads(report_path.read_text()) if report_path else {}
        x = margin + column * (cell_w + margin)
        draw.text((x, 6), f"#{index:03d} {Path(row['input']).name[:38]}", fill="black")
        draw.text(
            (x, header - 14),
            f"{report.get('export_status','?')} / {report.get('quality_status','?')} / "
            f"{report.get('layout_status','?')}",
            fill=(20, 90, 40) if report.get("quality_status") != "FAILED" else (160, 20, 20),
        )
        before = fit(render_before(Path(row["input"]), cell_w), cell_w, cell_h)
        after = fit(render_after(folder, cell_w), cell_w, cell_h)
        sheet.paste(before, (x, header + 20))
        sheet.paste(after, (x, header + 20 + cell_h + 18))
        draw.text((x, header + 6), "BEFORE", fill=(90, 90, 90))
        draw.text((x, header + 20 + cell_h + 4), "AFTER", fill=(20, 90, 40))
    args.sheet.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(args.sheet)
    print(args.sheet)


if __name__ == "__main__":
    main()
