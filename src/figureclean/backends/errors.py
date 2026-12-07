"""Actionable export failures shared by the CLI, harness and integrations."""

CODES = frozenset(
    {
        "ENV_MISSING",
        "INVALID_INPUT",
        "FONT_UNRESOLVED",
        "SI_MEMBERSHIP",
        "GEOMETRY",
        "ANIM_OUTPUT",
        "OUTLINE_TEXT",
        "TIMEOUT",
        "COMMAND_FAILED",
        "UNKNOWN",
    }
)


class ExportError(RuntimeError):
    """A classified failure with a short hint for the user."""

    def __init__(self, code, stage, hint=""):
        if code not in CODES:
            raise ValueError(f"Unknown export error code: {code}")
        self.code = code
        self.stage = stage
        self.hint = hint
        detail = f"{code} [{stage}]"
        if hint:
            detail += f": {hint}"
        super().__init__(detail)
