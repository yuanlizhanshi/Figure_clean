"""Local geometric text grouping, with no external application integration."""

import math
import pymupdf


def clamp_size(size, minimum=None, maximum=None):
    return min(
        max(size, minimum if minimum is not None else size), maximum if maximum is not None else math.inf
    )


def scientific_runs(data):
    """Recognize horizontal base-10 labels with smaller, raised numeric exponents."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if len(doc) != 1 or doc[0].rotation:
            raise ValueError("Text layout analysis expects one normalized, unrotated page")
        page = doc[0]
        spans = page.get_texttrace()
        result = []
        for base in spans:
            if "".join(chr(c[0]) for c in base["chars"]) != "10" or tuple(base["dir"]) != (1, 0):
                continue
            x, y = base["chars"][0][2]
            size = base["size"]
            pieces = []
            for span in spans:
                text = "".join(chr(c[0]) for c in span["chars"])
                if not text or any(c not in "0123456789−-+" for c in text):
                    continue
                sx, sy = span["chars"][0][2]
                if (
                    tuple(span["dir"]) == (1, 0)
                    and 0.35 * size < span["size"] < 0.9 * size
                    and 0.15 * size < y - sy < 1.2 * size
                    and 0.65 * size < sx - x < 3.5 * size
                ):
                    pieces.append(span)
            pieces.sort(key=lambda s: s["chars"][0][2][0])
            if not pieces:
                continue
            baseline = pieces[0]["chars"][0][2][1]
            pieces = [s for s in pieces if abs(s["chars"][0][2][1] - baseline) < 0.05 * size]
            text = "".join(chr(c[0]) for s in pieces for c in s["chars"])
            if not text.lstrip("−-+").isdigit():
                continue
            result.append(
                dict(
                    base=[x, page.rect.height - y],
                    size=size,
                    base_tracking=[
                        round(
                            (
                                (base["chars"][i + 1][2][0] if i == 0 else pieces[0]["chars"][0][2][0])
                                - base["chars"][i][2][0]
                                - (base["chars"][i][3][2] - base["chars"][i][3][0])
                            )
                            / size
                            * 1000
                        )
                        for i in range(2)
                    ],
                    font=base["font"],
                    color=list(base["color"]) if isinstance(base["color"], tuple) else [base["color"]],
                    exponent=text,
                    parts=[
                        dict(
                            text="".join(chr(c[0]) for c in s["chars"]),
                            anchor=[s["chars"][0][2][0], page.rect.height - s["chars"][0][2][1]],
                            size=s["size"],
                        )
                        for s in pieces
                    ],
                )
            )
        return result


def script_size(size, base_size, minimum=None, maximum=None):
    """Clamp the base, retaining the script's relative typographic scale."""
    return size * clamp_size(base_size, minimum, maximum) / base_size


def script_relations(data, targets):
    relations = [
        dict(part, base=run["base"], base_size=run["size"]) for run in targets for part in run["parts"]
    ]
    # Standalone symbol labels also commonly have small, offset subscripts.
    # Use baseline direction so rotated axis labels behave identically.
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = doc[0]
        spans = page.get_texttrace()
        for base in spans:
            text = "".join(chr(c[0]) for c in base["chars"])
            if len(text) != 1 or not text.isalpha():
                continue
            x, y = base["chars"][0][2]
            dx, dy = base["dir"]
            size = base["size"]
            for part in spans:
                text = "".join(chr(c[0]) for c in part["chars"])
                if not text or any(not (c.isalnum() or c in ",+-−") for c in text):
                    continue
                sx, sy = part["chars"][0][2]
                along = (sx - x) * dx + (sy - y) * dy
                rise = (sx - x) * dy - (sy - y) * dx
                if (
                    tuple(part["dir"]) == tuple(base["dir"])
                    and 0.35 * size < part["size"] < 0.9 * size
                    and 0.4 * size < along < 1.5 * size
                    and 0.12 * size < abs(rise) < 0.8 * size
                ):
                    relation = dict(
                        text=text,
                        anchor=[sx, page.rect.height - sy],
                        size=part["size"],
                        base=[x, page.rect.height - y],
                        base_size=size,
                    )
                    if not any(r["anchor"] == relation["anchor"] for r in relations):
                        relations.append(relation)
    return relations


def expected_sizes(data, config, relations):
    from collections import Counter

    overrides = {
        (tuple(r["anchor"]), r["text"]): script_size(
            r["size"], r["base_size"], config.min_font_size, config.max_font_size
        )
        for r in relations
    }
    expected = Counter()
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for page in doc:
            for span in page.get_texttrace():
                text = "".join(chr(c[0]) for c in span["chars"])
                x, y = span["chars"][0][2]
                size = overrides.get(
                    ((x, page.rect.height - y), text),
                    clamp_size(span["size"], config.min_font_size, config.max_font_size),
                )
                expected.update((c, round(size, 2)) for c in text if not c.isspace())
    return expected


def inline_runs(data, relations=()):
    """Conservative same-baseline runs; retain per-character fonts and spacing."""
    excluded = {(tuple(r["anchor"]), r["text"]) for r in relations}
    result = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = doc[0]
        spans = [
            s
            for s in page.get_texttrace()
            if s["chars"]
            and tuple(s["dir"]) == (1, 0)
            and (
                (s["chars"][0][2][0], page.rect.height - s["chars"][0][2][1]),
                "".join(chr(c[0]) for c in s["chars"]),
            )
            not in excluded
        ]
        spans.sort(key=lambda s: (s["chars"][0][2][1], s["chars"][0][2][0]))
        groups = []
        for span in spans:
            if groups:
                prev = groups[-1][-1]
                gap = span["chars"][0][2][0] - prev["chars"][-1][3][2]
                if (
                    abs(span["chars"][0][2][1] - prev["chars"][0][2][1]) < 0.01
                    and abs(span["size"] - prev["size"]) < 0.001
                    and span["color"] == prev["color"]
                    and -0.15 * prev["size"] <= gap <= 0.6 * prev["size"]
                ):
                    groups[-1].append(span)
                    continue
            groups.append([span])
        for group in groups:
            if len(group) < 2:
                continue
            chars = [(c, span) for span in group for c in span["chars"]]
            base = group[0]
            styles = []
            for i, (char, span) in enumerate(chars):
                tracking = (
                    round(
                        (chars[i + 1][0][2][0] - char[2][0] - (char[3][2] - char[3][0])) / span["size"] * 1000
                    )
                    if i + 1 < len(chars)
                    else 0
                )
                styles.append(dict(font=span["font"], size=span["size"], tracking=tracking))
            result.append(
                dict(
                    text="".join(chr(c[0]) for c, _ in chars),
                    anchor=[base["chars"][0][2][0], page.rect.height - base["chars"][0][2][1]],
                    end=chars[-1][0][3][2],
                    color=list(base["color"]) if isinstance(base["color"], tuple) else [base["color"]],
                    styles=styles,
                )
            )
    return result
