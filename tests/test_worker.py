"""Exercise failure containment with real child processes."""

import subprocess
import sys
import threading

import pytest

from figureclean import worker


def test_invalid_project_fails_without_killing_caller(tmp_path):
    with pytest.raises(worker.WorkerFailure, match="Unsupported project"):
        worker.run_operation(tmp_path, {"version": -1}, "export", name="a" * 32)
    assert list(tmp_path.glob("worker-*.log"))
    assert not list(tmp_path.glob("worker-*/"))
    assert not list(tmp_path.glob("*.ai"))


def substitute_child(monkeypatch, code):
    monkeypatch.setattr(worker, "_stop_container", lambda name: None)
    original = subprocess.Popen

    def launch(command, **kwargs):
        return original([sys.executable, "-c", code], **kwargs)

    monkeypatch.setattr(worker.subprocess, "Popen", launch)


def test_wall_timeout_kills_worker(monkeypatch, tmp_path):
    substitute_child(monkeypatch, "import time; time.sleep(60)")
    with pytest.raises(worker.WorkerFailure, match="exceeded"):
        worker.run_operation(tmp_path, {}, "export", limits=worker.WorkerLimits(timeout_seconds=0.1))


def test_cancel_kills_worker(monkeypatch, tmp_path):
    substitute_child(monkeypatch, "import time; time.sleep(60)")
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(worker.WorkerCancelled):
        worker.run_operation(tmp_path, {}, "export", cancel=cancel)


def test_worker_crash_is_reported(monkeypatch, tmp_path):
    substitute_child(monkeypatch, "import os; os._exit(17)")
    with pytest.raises(worker.WorkerFailure, match="code 17"):
        worker.run_operation(tmp_path, {}, "export")


def test_no_command_injection(tmp_path):
    with pytest.raises(ValueError, match="Unknown worker"):
        worker.run_operation(tmp_path, {}, "shell")


def test_resource_limits_validate():
    for value in (-1, float("nan"), float("inf"), 0, True):
        with pytest.raises(ValueError):
            worker.WorkerLimits(timeout_seconds=value)


def test_successful_response_after_failed_operation(monkeypatch, tmp_path):
    monkeypatch.setattr(worker, "_stop_container", lambda name: None)
    original = subprocess.Popen
    count = 0

    def launch(command, **kwargs):
        nonlocal count
        count += 1
        if count == 1:
            return original([sys.executable, "-c", "import os; os._exit(9)"], **kwargs)
        response = command[-1]
        code = f"from pathlib import Path; Path({response!r}).write_text('{{}}')"
        return original([sys.executable, "-c", code], **kwargs)

    monkeypatch.setattr(worker.subprocess, "Popen", launch)
    with pytest.raises(worker.WorkerFailure):
        worker.run_operation(tmp_path, {}, "export")
    result = worker.run_operation(tmp_path, {}, "export")
    assert result["worker"]["seconds"] >= 0


def test_worker_network_namespace_blocks_external_connections():
    command = worker._command(
        [
            sys.executable,
            "-c",
            "import socket; s=socket.socket(); s.settimeout(1); s.connect(('1.1.1.1',443))",
        ],
        True,
    )
    result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert result.returncode != 0
    assert "Network is unreachable" in result.stderr


def test_cpu_core_budget_rejects_zero_and_boolean():
    for value in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            worker.WorkerLimits(cpu_cores=value)


def test_process_group_memory_is_measured():
    import os

    assert worker.process_group_rss(os.getpgrp()) > 0
    assert worker.process_group_rss(2147483647) == 0


def test_aggregate_memory_overrun_terminates_worker(monkeypatch, tmp_path):
    substitute_child(monkeypatch, "import time; time.sleep(60)")
    monkeypatch.setattr(worker, "process_group_rss", lambda group: 65 * 1024**2)
    with pytest.raises(worker.WorkerFailure, match="aggregate memory budget"):
        worker.run_operation(tmp_path, {}, "preview", limits=worker.WorkerLimits(memory_mb=64))
    assert not list(tmp_path.glob("worker-*/"))
