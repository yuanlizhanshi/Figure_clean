"""Exercise repeated panel preparation and isolated 20/50-panel native exports."""

import argparse
import hashlib
import json
from pathlib import Path
import time
import uuid

import pymupdf

from figureclean import FigureComposer
from figureclean.worker import run_operation


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    source = args.output / 'synthetic.pdf'
    document = pymupdf.open()
    page = document.new_page(width=100, height=80)
    font = '/mnt/c/Windows/Fonts/arial.ttf'
    if not Path(font).is_file():
        parser.error('This local fixture requires installed Arial; no font is distributed')
    page.insert_font(fontname='ArialFixture', fontfile=font)
    page.insert_text((8, 15), 'Editable text', fontname='ArialFixture', fontsize=6)
    page.draw_rect([10, 25, 90, 68], color=(0, 0, 0), width=.5)
    points = [(20 + i * 12, 35 + (i % 2) * 18) for i in range(6)]
    for center in points:
        page.draw_circle(center, 2, color=(.1, .3, .7), fill=(.1, .3, .7), width=.4)
    document.save(source)
    document.close()
    records = []
    for count in [20, 50]:
        fig = FigureComposer(workspace=args.output / f'panels-{count}')
        sid = fig.import_pdf(source)[0]['id']
        for index in range(count):
            fig.add_panel(sid, width_mm=30, x_mm=2 + index % 10 * 34, y_mm=2 + index // 10 * 28)
        fig.project['artboard'].update(width_pt=342 * 72 / 25.4,
                                      height_pt=(4 + count // 10 * 28) * 72 / 25.4)
        started = time.monotonic()
        name = uuid.uuid4().hex
        record = dict(panels=count, width_mm=30, source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                      source_points_pt=points, source_text='Editable text')
        try:
            run_operation(fig.workspace, fig.project, 'export', name=name)
            output = fig.workspace / (name + '.ai')
            report = json.loads(output.with_suffix('.report.json').read_text())
            record.update(status='PASS', output=str(output), output_bytes=output.stat().st_size,
                          native=report['native'], glyph_validation=report['glyph_validation'])
        except Exception as error:
            record.update(status='FAILED', error=str(error))
        record['seconds'] = time.monotonic() - started
        records.append(record)
        (args.output / 'report.json').write_text(json.dumps(dict(results=records,
            illustrator_reopen='NOT_RUN', full_object_fidelity='UNVERIFIED'), indent=2))
        print(count, record['status'], round(record['seconds'], 3), record.get('error', ''), flush=True)


if __name__ == '__main__':
    main()
