import pikepdf


def propose(analysis, pagebox, config):
    """Concatenate consecutive show operations without changing bytes, kerning or state."""
    changes = {}
    ins = analysis.instructions
    i = 0
    while i < len(ins):
        if not hasattr(ins[i], "operator") or str(ins[i].operator) not in {"Tj", "TJ"}:
            i += 1
            continue
        end, items = i, []
        while end < len(ins) and hasattr(ins[end], "operator") and str(ins[end].operator) in {"Tj", "TJ"}:
            op = ins[end]
            items.extend(list(op.operands[0]) if str(op.operator) == "TJ" else [op.operands[0]])
            end += 1
        if end - i > 1:
            merged = []
            for value in items:
                if merged and isinstance(value, pikepdf.String) and isinstance(merged[-1], pikepdf.String):
                    merged[-1] = pikepdf.String(bytes(merged[-1]) + bytes(value))
                else:
                    merged.append(value)
            changes[i] = (
                pikepdf.ContentStreamInstruction([pikepdf.Array(merged)], pikepdf.Operator("TJ")),
                "Compatible adjacent text operators merged without recoding glyphs",
            )
            for j in range(i + 1, end):
                changes[j] = (None, "Merged into preceding text run")
        i = end
    return changes


def _font_widths(font):
    """Widths in glyph units for explicitly encoded single-byte fonts only."""
    if str(font.get("/Subtype")) not in {"/TrueType", "/Type1"}:
        return None
    widths = font.get("/Widths")
    if widths is not None:
        start = int(font.get("/FirstChar", 0))
        return {start + i: float(w) for i, w in enumerate(widths)}
    # Do not guess metrics or Unicode for built-in fonts without an explicit width table.
    return None


def positioned_runs(analysis, resources):
    """Merge Tj, horizontal Td, Tj using original encoded widths and TJ kerning.

    Restrict to zero character/word spacing, normal horizontal scale, horizontal
    line moves and simple single-byte fonts. Tm, mixed fonts, scripts and all
    unsupported state transitions form hard boundaries.
    """
    ins = analysis.instructions
    edits = {}
    widths = None
    size = 0.0
    safe = True
    active = False
    i = 0
    while i < len(ins):
        instruction = ins[i]
        if not hasattr(instruction, "operator"):
            i += 1
            continue
        op = str(instruction.operator)
        args = instruction.operands
        if op == "BT":
            active = True
        elif op == "ET":
            active = False
        elif op == "Tf":
            font = resources.get("/Font", {}).get(args[0], {})
            widths = _font_widths(font)
            size = float(args[1])
        elif op in {"Tc", "Tw", "Tz", "Tr"}:
            # Once incompatible state is seen, preserve the rest of this stream.
            safe &= float(args[0]) == (100 if op == "Tz" else 0)
        elif op in {"q", "Q", "gs"}:
            widths = None
        if op == "Tj" and active and safe and widths and size > 0:
            first = bytes(args[0])
            items = [pikepdf.String(first)]
            end = i
            current = first
            while end + 2 < len(ins):
                move, show = ins[end + 1 : end + 3]
                if not hasattr(move, "operator") or not hasattr(show, "operator"):
                    break
                if str(move.operator) != "Td" or str(show.operator) != "Tj" or float(move.operands[1]) != 0:
                    break
                following = bytes(show.operands[0])
                if not current or not following or any(ch not in widths for ch in current + following):
                    break
                advance = sum(widths[ch] for ch in current) * size / 1000
                offset = float(move.operands[0])
                gap = offset - advance
                # Large gaps and backwards moves represent separate labels.
                if not -size * 0.08 <= gap <= size * 0.2:
                    break
                items.extend([-gap * 1000 / size, pikepdf.String(following)])
                end += 2
                current = following
            if end > i:
                # Td also changes the text-line matrix. Restore its net horizontal
                # translation after the merged run so later T*/Td preserve meaning.
                # This would reset the text matrix and require further compensation;
                # only accept runs immediately followed by ET, which discards both.
                if (
                    end + 1 < len(ins)
                    and hasattr(ins[end + 1], "operator")
                    and str(ins[end + 1].operator) == "ET"
                ):
                    edits[i] = (
                        pikepdf.ContentStreamInstruction([pikepdf.Array(items)], pikepdf.Operator("TJ")),
                        "Geometry-compatible positioned glyphs merged using embedded width table",
                    )
                    for j in range(i + 1, end + 1):
                        edits[j] = (None, "Merged positioned glyph run")
                    i = end
        i += 1
    return edits
