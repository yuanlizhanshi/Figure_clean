"""Export character geometry through Scientific Inkscape's existing parser API."""

import json
from pathlib import Path
import sys


def main():
    source, target, upstream = map(Path, sys.argv[1:4])
    sys.path.insert(0, str(upstream.resolve() / "scientific_inkscape"))
    # The extension initializes its pinned inkex implementation and font parser.
    import flatten_plots  # noqa: F401
    import inkex
    from inkex.text.parser import ParsedTextList

    root = inkex.load_svg(str(source)).getroot()
    elements = list(root.xpath('//*[local-name()="text"]'))
    root.make_char_table(elements)
    ParsedTextList(elements).precalcs()
    output = {}
    for element in elements:
        output[element.get("id")] = [
            dict(text=char.c, points_pt=[[x * 0.75, y * 0.75] for x, y in char.parsed_pts_t])
            for char in element.parsed_text.chrs
        ]
    target.write_text(json.dumps(output, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
