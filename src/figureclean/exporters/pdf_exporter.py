from pathlib import Path


def write_output(data, path=None, source_path=None):
    if path is None:
        return data
    target = Path(path).resolve()
    if source_path and target == Path(source_path).resolve():
        raise ValueError("Refusing to overwrite the original input")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target
