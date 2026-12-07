"""Launch the interactive Composer from an installed package."""

import importlib.util
import logging


def launch(address="127.0.0.1", port=8765):
    """Serve Composer locally without starting the retired Streamlit UI."""
    if address not in ("127.0.0.1", "localhost"):
        raise ValueError("Composer currently supports local loopback addresses only")
    for dependency in ("uvicorn", "fastapi", "multipart"):
        if importlib.util.find_spec(dependency) is None:
            raise RuntimeError('Install Composer with: pip install "figureclean[web]"')
    import uvicorn
    from .composer_server import app

    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host=address, port=port)
    return 0
