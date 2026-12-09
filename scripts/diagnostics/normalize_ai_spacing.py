"""Development-only Illustrator spacing repair on an isolated AI copy.

Production FigureClean does not import this module or invoke Illustrator.
Preserve mathematical/style boundaries and normalize ordinary word interiors.
"""

import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import unicodedata
import pikepdf


def spacing_indices(characters):
    """Select ordinary adjacent characters without crossing rich-text boundaries."""

    def ordinary(text):
        return bool(text) and all(unicodedata.category(c)[0] in "LN" or c == " " for c in text)

    result = []
    for i, (a, b) in enumerate(zip(characters, characters[1:])):
        if not a.get("tracking"):
            continue
        if not ordinary(a["text"]) or not ordinary(b["text"]):
            continue
        if a.get("font") != b.get("font"):
            continue
        if any(abs(a[k] - b[k]) > 0.001 for k in ("size", "baseline", "horizontalScale")):
            continue
        if a.get("autoKern") == "AutoKernType.OPTICAL" and a.get("tracking") == 0:
            continue
        result.append(i)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("--work", required=True, type=Path)
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    spec = importlib.util.spec_from_file_location(
        "bridge",
        Path(__file__).resolve().parents[2]
        / "archive/2026-12-04/benchmarks/illustrator_pdf_import/illustrator_bridge.py",
    )
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    observer = Path(bridge.ROOT / "inspect_document.jsx").read_text()
    helpers = observer[observer.index("    function stringify") : observer.index("    // Never reuse")]
    copied = work / "latest_before.ai"
    shutil.copy2(args.input, copied)
    target = work / "spacing_normalized.ai"
    with pikepdf.open(copied) as pdf:
        embed_profile = any(
            isinstance(obj, pikepdf.Stream)
            and obj.get("/N") in (1, 3, 4)
            and obj.read_bytes()[36:40] == b"acsp"
            for obj in pdf.objects
        )

    snapshot = """function snapshot(d){var r={frames:[],paths:d.pathItems.length,groups:d.groupItems.length,rasters:d.rasterItems.length};
    for(var f=0;f<d.textFrames.length;f++){var tf=d.textFrames[f];var row={index:f,contents:tf.contents,bounds:tf.geometricBounds,characters:[]};
    for(var i=0;i<tf.characters.length;i++){var c=tf.characters[i],a=c.characterAttributes;row.characters.push({text:c.contents,font:a.textFont.name,size:a.size,baseline:a.baselineShift,horizontalScale:a.horizontalScale,tracking:a.tracking,autoKern:String(a.kerningMethod)});}r.frames.push(row);}return r;}
    function write(name,r){var f=File(WORK+'/'+name);f.encoding='UTF-8';if(!f.open('w'))throw Error('Cannot write report');f.write(stringify(r));f.close();}
    """
    common = "(function(){" + helpers + "var WORK=" + json.dumps(bridge.windows_path(work)) + ";" + snapshot
    # The development safety rule requires saved user documents before opening copies.
    safety = "for(var i=0;i<app.documents.length;i++)if(!app.documents[i].saved)throw Error('UNSAVED_USER_DOCUMENT');"
    preflight = (
        common
        + safety
        + "var d=null;try{d=app.open(File("
        + json.dumps(bridge.windows_path(copied))
        + "));write('before.json',snapshot(d));}finally{if(d)d.close(SaveOptions.DONOTSAVECHANGES);}return 'observed';})();"
    )
    evaluator = bridge.IllustratorEvaluator()

    def execute(script, timeout):
        wrapper = (
            "(function(){var level=app.userInteractionLevel;try{"
            "app.userInteractionLevel=UserInteractionLevel.DONTDISPLAYALERTS;return "
            + script
            + "}finally{app.userInteractionLevel=level;}})();"
        )
        return evaluator._execute(wrapper, timeout)

    print(execute(preflight, 120), flush=True)
    before = json.loads((work / "before.json").read_text(encoding="utf-8-sig"))
    plan = [
        {"index": f["index"], "contents": f["contents"], "indices": spacing_indices(f["characters"])}
        for f in before["frames"]
    ]
    (work / "plan.json").write_text(json.dumps(plan))
    if not any(row["indices"] for row in plan):
        shutil.copy2(copied, target)
        summary = dict(
            frames=len(before["frames"]),
            tracking_changes=0,
            output=str(target),
            unchanged=True,
            native_open_verified=True,
            production_adobe_dependency=False,
            development_repair_used_illustrator=True,
        )
        (work / "summary.json").write_text(json.dumps(summary, indent=2))
        print(summary, flush=True)
        return

    script = (
        common
        + safety
        + "var plan="
        + json.dumps(plan, ensure_ascii=True)
        + """;var d=null;
    try{d=app.open(File("""
        + json.dumps(bridge.windows_path(copied))
        + """));
    for(var f=0;f<plan.length;f++){var p=plan[f],tf=d.textFrames[p.index];if(tf.contents!==p.contents)throw Error('Frame mismatch');
    for(var j=0;j<p.indices.length;j++){var a=tf.characters[p.indices[j]].characterAttributes;a.tracking=0;a.kerningMethod=AutoKernType.METRICSROMANONLY;}}
    app.redraw();write('after.json',snapshot(d));
    var options=new IllustratorSaveOptions();options.pdfCompatible=true;options.compressed=true;options.embedICCProfile=EMBED_PROFILE;
    d.saveAs(File("""
        + json.dumps(bridge.windows_path(target))
        + """),options);
    }finally{if(d)d.close(SaveOptions.DONOTSAVECHANGES);}
    try{d=app.open(File("""
        + json.dumps(bridge.windows_path(target))
        + """));write('reopened.json',snapshot(d));}finally{if(d)d.close(SaveOptions.DONOTSAVECHANGES);}
    return 'saved and reopened';})();"""
    )
    script = script.replace("EMBED_PROFILE", "true" if embed_profile else "false")
    print(execute(script, 240), flush=True)
    after = json.loads((work / "reopened.json").read_text(encoding="utf-8-sig"))
    assert len(before["frames"]) == len(after["frames"])
    changed = 0
    for f, g, p in zip(before["frames"], after["frames"], plan):
        assert f["contents"] == g["contents"]
        for i, (a, b) in enumerate(zip(f["characters"], g["characters"])):
            for key in ("text", "font", "size", "baseline", "horizontalScale"):
                assert a[key] == b[key], (f["index"], i, key)
            if i in p["indices"]:
                assert b["tracking"] == 0
            else:
                assert a["tracking"] == b["tracking"], (f["index"], i, "boundary changed")
            changed += a["tracking"] != b["tracking"]
    for key in ("paths", "groups", "rasters"):
        assert before[key] == after[key]
    summary = dict(
        frames=len(after["frames"]),
        tracking_changes=changed,
        output=str(target),
        production_adobe_dependency=False,
        development_repair_used_illustrator=True,
    )
    (work / "summary.json").write_text(json.dumps(summary, indent=2))
    print(summary)


if __name__ == "__main__":
    main()
