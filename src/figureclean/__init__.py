from .api import CleanResult, FigureCleaner
from .config import CleanConfig

__all__ = ["CleanConfig", "CleanResult", "FigureCleaner", "export_ai", "compose_ai"]
__version__ = "0.2.0"


def export_ai(*args, **kwargs):
    """Export PDF to native AI using the configured open-source backends."""
    from .backends.proof_export import export_ai as export

    return export(*args, **kwargs)


def compose_ai(inputs, output, config=None, **kwargs):
    """Compose PDF panels into one editable native AI artboard."""
    from .compose import compose_ai as compose

    return compose(inputs, output, config, **kwargs)
