"""Verify corruption handling and active cache lease protection."""

import os

from figureclean.cache import seal, valid, prune, lease_cache


def test_corrupted_and_interrupted_cache_rejected(tmp_path):
    path = tmp_path / "scene.svg"
    manifest = tmp_path / "manifest.json"
    path.write_bytes(b"abcd")
    assert not valid(manifest, [path])
    seal(manifest, [path])
    assert valid(manifest, [path])
    original = path.stat()
    path.write_bytes(b"efgh")
    os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert not valid(manifest, [path])
    manifest.write_text("{")
    assert not valid(manifest, [path])


def test_lru_capacity_and_active_lease(tmp_path, monkeypatch):
    monkeypatch.setenv("FIGURECLEAN_CACHE_MB", "1")
    monkeypatch.setenv("FIGURECLEAN_CACHE_TTL_HOURS", "1000000000")
    for index in range(2):
        folder = tmp_path / (str(index) * 64)
        folder.mkdir()
        (folder / "scene").write_bytes(b"x" * 100)
        os.utime(folder, (100 + index, 100 + index))
    with lease_cache(tmp_path):
        assert prune(tmp_path, 1, 1000, now=200) == []
    assert prune(tmp_path, 100, 1000, now=200) == ["0" * 64]
    assert (tmp_path / ("1" * 64)).exists()


def test_concurrent_stage_writers_are_serialized(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    import time
    from figureclean.cache import serialized_stage

    class Consumer:
        workspace = tmp_path
        active = 0
        maximum = 0

        @serialized_stage
        def prepare(self):
            type(self).active += 1
            type(self).maximum = max(type(self).maximum, type(self).active)
            time.sleep(0.03)
            type(self).active -= 1

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: Consumer().prepare(), range(4)))
    assert Consumer.maximum == 1


def test_source_analysis_cache_avoids_reparsing_and_recovers_corruption(tmp_path, monkeypatch):
    import pymupdf
    from figureclean.cache import source_font_names

    document = pymupdf.open()
    document.new_page().insert_text((20, 20), "Hello")
    data = document.tobytes()
    document.close()
    original = pymupdf.open
    count = 0

    def opened(*args, **kwargs):
        nonlocal count
        count += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(pymupdf, "open", opened)
    names = source_font_names(tmp_path, data, 1)
    assert names
    assert source_font_names(tmp_path, data, 1) == names
    assert count == 1
    next(tmp_path.rglob("source-fonts.json")).write_text("[]")
    assert source_font_names(tmp_path, data, 1) == names
    assert count == 2


def test_dependency_digest_detects_same_process_in_place_edits(tmp_path):
    from figureclean.backends.proof_runtime import _installed_si_digest
    import os

    source = tmp_path / "dependency.py"
    source.write_text("value = 1\n")
    stamp = source.stat()
    before = _installed_si_digest(str(tmp_path), b"pinned", "")
    source.write_text("value = 2\n")
    os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert _installed_si_digest(str(tmp_path), b"pinned", "") != before
