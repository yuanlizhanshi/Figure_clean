"""Invoke the unmodified GPL-2.0-or-later Scientific Inkscape extension API."""

import sys
import json
from pathlib import Path
from lxml import etree

source, target, upstream = map(Path, sys.argv[1:4])
sys.path.insert(0, str(upstream.resolve() / "scientific_inkscape"))
from flatten_plots import FlattenPlots  # noqa: E402

root = etree.parse(str(source)).getroot()
args = [str(source), "--reversions=false", "--revertpaths=false", "--setreplacement=false"]
for element in root:
    if etree.QName(element).localname in {
        "g",
        "text",
        "path",
        "rect",
        "image",
        "use",
        "circle",
        "ellipse",
        "line",
        "polygon",
        "polyline",
    }:
        if element.get("id"):
            args.append("--id=" + element.get("id"))
if len(sys.argv) > 4:
    args.extend("--" + k + "=" + str(v).lower() for k, v in json.loads(sys.argv[4]).items())
with target.open("wb") as output:
    FlattenPlots().run(args=args, output=output)
