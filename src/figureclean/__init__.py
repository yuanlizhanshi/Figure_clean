"""Public FigureClean API with lazy imports for the native export path."""

from importlib import import_module

from .config import CleanConfig

__version__ = "0.2.0"

__all__ = [
    "CleanConfig",
    "CleanResult",
    "FigureCleaner",
    "export_ai",
    "compose_ai",
    "ScaleConfig",
    "TypographyConfig",
    "StrokeConfig",
    "scale_ai",
    "LayoutConfig",
    "AnnotationConfig",
    "LayoutInfeasible",
    "FigureComposer",
    "PanelInstance",
]

_LAZY = {
    "CleanResult": (".api", "CleanResult"),
    "FigureCleaner": (".api", "FigureCleaner"),
    "ScaleConfig": (".scaling", "ScaleConfig"),
    "TypographyConfig": (".scaling", "TypographyConfig"),
    "StrokeConfig": (".scaling", "StrokeConfig"),
    "scale_ai": (".scaling", "scale_ai"),
    "LayoutConfig": (".layout", "LayoutConfig"),
    "AnnotationConfig": (".annotations", "AnnotationConfig"),
    "LayoutInfeasible": (".layout", "LayoutInfeasible"),
    "FigureComposer": (".composer", "FigureComposer"),
    "PanelInstance": (".composer", "PanelInstance"),
}


def __getattr__(name):
    target = _LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module, attribute = target
    value = getattr(import_module(module, __name__), attribute)
    globals()[name] = value
    return value


def export_ai(*args, **kwargs):
    """Export PDF to native AI using the configured open-source backends."""
    from .backends.proof_export import export_ai as export

    return export(*args, **kwargs)


def compose_ai(inputs, output, config=None, **kwargs):
    """Compose PDF panels into one editable native AI artboard."""
    from .compose import compose_ai as compose

    return compose(inputs, output, config, **kwargs)
