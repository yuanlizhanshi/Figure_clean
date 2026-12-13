"""Integrity-checked, process-leased workspace caches with bounded retention."""

from contextlib import contextmanager
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import shutil
import time

from .compose import atomic_bytes


def seal(manifest, paths):
    records = {Path(path).name: hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in paths}
    atomic_bytes(Path(manifest), json.dumps(dict(schema_version=1, files=records)).encode())


def valid(manifest, paths):
    try:
        record = json.loads(Path(manifest).read_text())
        expected = {Path(path).name for path in paths}
        if record.get("schema_version") != 1 or set(record["files"]) != expected:
            return False
        return all(
            hashlib.sha256(Path(path).read_bytes()).hexdigest() == record["files"][Path(path).name]
            for path in paths
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _tree_size(directory):
    """Use directory entry metadata and never follow links during eviction."""
    size = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                size += _tree_size(entry.path)
            elif entry.is_file(follow_symlinks=False):
                size += entry.stat(follow_symlinks=False).st_size
    return size


def prune(root, maximum_bytes, ttl_seconds, now=None):
    """Evict least-recently-used inactive entries under an exclusive lease."""
    import fcntl

    if maximum_bytes <= 0 or ttl_seconds <= 0:
        raise ValueError("Cache capacity and lifetime must be positive")
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    removed = []
    with (root / ".lease").open("a+b") as lease:
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return removed
        now = time.time() if now is None else now
        entries = []
        for entry in root.iterdir():
            if entry.is_symlink() or not entry.is_dir():
                continue
            if len(entry.name) != 64 or any(c not in "0123456789abcdef" for c in entry.name):
                continue
            size = _tree_size(entry)
            entries.append((entry.stat().st_mtime, size, entry))
        total = sum(size for _, size, _ in entries)
        for modified, size, entry in sorted(entries):
            if now - modified > ttl_seconds or total > maximum_bytes:
                shutil.rmtree(entry)
                total -= size
                removed.append(entry.name)
    return removed


@contextmanager
def lease_cache(root):
    """Hold a shared lease while conversion code consumes cached scene paths."""
    import fcntl

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    prune(
        root,
        int(os.environ.get("FIGURECLEAN_CACHE_MB", "2048")) * 1024**2,
        float(os.environ.get("FIGURECLEAN_CACHE_TTL_HOURS", "24")) * 3600,
    )
    with (root / ".lease").open("a+b") as lease:
        fcntl.flock(lease, fcntl.LOCK_SH)
        yield


def cache_consumer(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with lease_cache(self.workspace / "cache"):
            return method(self, *args, **kwargs)

    return wrapped


def serialized_stage(method):
    """Prevent concurrent workers from publishing the same stage directory."""

    @wraps(method)
    def wrapped(self, *args, **kwargs):
        import fcntl

        root = self.workspace / "cache"
        root.mkdir(parents=True, exist_ok=True)
        with (root / ("." + method.__name__ + ".lock")).open("a+b") as lease:
            fcntl.flock(lease, fcntl.LOCK_EX)
            return method(self, *args, **kwargs)

    return wrapped


def source_font_names(root, data, page):
    """Reuse content-bound source analysis when only typography or layout changes."""
    import pymupdf

    key = hashlib.sha256(data + f"font-probe-v1:{page}:{pymupdf.VersionBind}".encode()).hexdigest()
    folder = Path(root) / key
    folder.mkdir(parents=True, exist_ok=True)
    os.utime(folder, None)
    target, manifest = folder / "source-fonts.json", folder / "manifest.json"
    if valid(manifest, [target]):
        return set(json.loads(target.read_text()))
    with pymupdf.open(stream=data, filetype="pdf") as document:
        names = {
            span["font"]
            for block in document[page - 1].get_text(
                "dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
            )["blocks"]
            for line in block.get("lines", [])
            for span in line["spans"]
        }
    atomic_bytes(target, json.dumps(sorted(names)).encode())
    seal(manifest, [target])
    return names
