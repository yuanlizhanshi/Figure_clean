"""Development-only safe reopening of validated native AI test copies."""

import argparse
import importlib.util
import json
from pathlib import Path
import shutil


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('inputs', nargs='+', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    bridge_root = Path('archive/2026-12-04/benchmarks/illustrator_pdf_import').resolve()
    spec = importlib.util.spec_from_file_location('development_illustrator_bridge', bridge_root / 'illustrator_bridge.py')
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    tasks = []
    for index, source in enumerate(args.inputs):
        report = json.loads(source.with_suffix('.report.json').read_text())
        if not report['glyph_validation']['passed']:
            raise ValueError(f'Native glyph validation did not pass: {source}')
        target = output / f'input-{index:03d}.ai'
        shutil.copyfile(source, target)
        tasks.append(dict(case_id=f'case{index:04d}', variant='observed', path=target.name,
                          source=str(source.resolve())))
    (output / 'import_tasks.json').write_text(json.dumps(tasks))
    script = (bridge_root / 'inspect_document.jsx').read_text()
    script = script.replace('var base = File($.fileName).parent;',
                            'var base = Folder(' + json.dumps(bridge.windows_path(output)) + ');')
    script = script.replace('var task=tasks[j], d=null;', '''
            for(var safe=0;safe<app.documents.length;safe++) {
                if(!app.documents[safe].saved) throw Error('UNSAVED_USER_DOCUMENT');
            }
            var task=tasks[j], d=null;''')
    script = script.replace('r.text_frame_count=d.textFrames.length;', '''
                r.artboard_count=d.artboards.length;
                r.artboards=[];for(var ab=0;ab<d.artboards.length;ab++)r.artboards.push(d.artboards[ab].artboardRect);
                r.raster_image_count=d.rasterItems.length;
                r.text_frame_count=d.textFrames.length;''')
    script = script.replace('output.write(stringify(r));output.close();',
                            "output.write(stringify(r));output.close();if(r.status==='error')break;")
    evaluator = bridge.IllustratorEvaluator()
    try:
        evaluator._execute(script, timeout=240)
    finally:
        results = []
        for task in tasks:
            path = output / 'import_results' / (task['case_id'] + '_observed.json')
            observation = json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else dict(status='NOT_RUN')
            observation['source'] = task['source']
            results.append(observation)
        (output / 'report.json').write_text(json.dumps(results, indent=2))
        for result in results:
            print(Path(result['source']).parent.name, result['status'], result.get('text_frame_count'), result.get('artboard_count'), flush=True)


if __name__ == '__main__':
    main()
