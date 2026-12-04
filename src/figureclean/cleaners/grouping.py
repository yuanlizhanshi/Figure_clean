def propose(analysis, pagebox, config):
    changes = {}
    # Empty q/Q pairs only. Nonempty save/restore scopes carry state semantics.
    for i in range(len(analysis.instructions) - 1):
        a, b = analysis.instructions[i : i + 2]
        if (
            hasattr(a, "operator")
            and hasattr(b, "operator")
            and str(a.operator) == "q"
            and str(b.operator) == "Q"
        ):
            changes[i] = (None, "Empty graphics state scope")
            changes[i + 1] = (None, "Empty graphics state scope")
    return changes
