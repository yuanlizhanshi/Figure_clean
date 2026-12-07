"""Bounded concurrent jobs cannot publish cancelled or superseded results."""

from concurrent.futures import ThreadPoolExecutor
import threading
import time

import pytest
from fastapi import HTTPException
from figureclean.web import composer_server as server


@pytest.fixture
def queue(monkeypatch):
    executor = ThreadPoolExecutor(max_workers=2)
    for name in ("jobs", "cancellations", "futures"):
        monkeypatch.setattr(server, name, {})
    monkeypatch.setattr(server, "executor", executor)
    yield
    executor.shutdown(wait=True)


def wait_terminal(jid):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        record = server.jobs[jid]
        if record["status"] not in ("queued", "running"):
            return record
        time.sleep(0.01)
    raise AssertionError("Job did not finish")


def test_cancelled_result_is_not_published(queue):
    entered = threading.Event()

    def operation(cancellation):
        entered.set()
        cancellation.wait(2)
        return {"download": "must-not-publish.ai"}

    jid = server.submit(operation)["job_id"]
    assert entered.wait(1)
    server.cancel_job(jid)
    result = wait_terminal(jid)
    assert result["status"] == "cancelled"
    assert "result" not in result


def test_failure_does_not_block_other_jobs(queue):
    def fail(cancellation):
        raise ValueError("isolated failure")

    failed = server.submit(fail)["job_id"]
    good = server.submit(lambda cancellation: {"value": 42})["job_id"]
    assert wait_terminal(failed)["status"] == "failed"
    assert wait_terminal(good)["result"] == {"value": 42}
    assert server.jobs[good]["quality_status"] == "UNVERIFIED"


def test_queue_capacity_and_release(queue, monkeypatch):
    monkeypatch.setenv("FIGURECLEAN_MAX_PENDING_JOBS", "1")
    release = threading.Event()
    jid = server.submit(lambda cancellation: (release.wait(2) and {}) or {})["job_id"]
    try:
        with pytest.raises(HTTPException) as error:
            server.submit(lambda cancellation: {})
        assert error.value.status_code == 429
    finally:
        release.set()
    assert wait_terminal(jid)["status"] == "done"
    assert wait_terminal(server.submit(lambda cancellation: {})["job_id"])["status"] == "done"
