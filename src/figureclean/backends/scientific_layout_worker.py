"""Call Scientific Inkscape's unmodified plot-area detector in isolation."""

import json
from pathlib import Path
import sys

source, request, target, upstream = map(Path, sys.argv[1:5])
sys.path.insert(0, str(upstream.resolve() / "scientific_inkscape"))
from scale_plots import find_plot_area, PATHLIKE_TAGS  # noqa: E402
import inkex  # noqa: E402

root = inkex.load_svg(str(source)).getroot()
data = json.loads(request.read_text())
results = []
for panel in data["panels"]:
    bounds = {}
    for graphic in data["graphics"]:
        if graphic["panel"] != panel["id"]:
            continue
        node = root.getElementById(graphic["id"])
        if node is not None and node.tag in PATHLIKE_TAGS:
            x0, y0, x1, y1 = graphic["bounds"]
            bounds[node] = [x0 * 4 / 3, y0 * 4 / 3, (x1 - x0) * 4 / 3, (y1 - y0) * 4 / 3]
    _, _, vertical, horizontal = find_plot_area(list(bounds), bounds)
    results.append(
        dict(
            panel=panel["id"],
            vertical=vertical.get_id() if vertical is not None else None,
            horizontal=horizontal.get_id() if horizontal is not None else None,
            bounds={n.get_id(): b for n, b in bounds.items() if n is vertical or n is horizontal},
        )
    )
target.write_text(json.dumps(results, indent=2))
