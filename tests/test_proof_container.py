"""The Docker daemon must not escape a conversion worker's resource policy."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import uuid

import pytest

from figureclean.backends.proof_container import isolated_command
from figureclean.worker import _stop_container


def test_disposable_backend_is_bounded_and_cancelled(tmp_path, monkeypatch):
    image = os.environ.get("FIGURECLEAN_PROOF_IMAGE", "figureclean-proof-runtime:local-validation")
    if (
        not shutil.which("docker")
        or subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode
    ):
        pytest.skip("Local PROOF runtime image is not installed")
    name = "figureclean-worker-" + uuid.uuid4().hex
    monkeypatch.setenv("FIGURECLEAN_WORKER_CONTAINER", name)
    monkeypatch.setenv("FIGURECLEAN_WORKER_WORKSPACE", str(tmp_path))
    monkeypatch.setenv(
        "FIGURECLEAN_WORKER_LIMITS", json.dumps(dict(memory_mb=128, cpu_seconds=5, output_mb=1))
    )
    command = isolated_command(tmp_path.parent, [])
    assert "--pull=never" in command
    command[-1:] = ["/bin/sh", "-c", "sleep 60"]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 10
        details = None
        while time.monotonic() < deadline:
            result = subprocess.run(["docker", "inspect", name], capture_output=True, text=True)
            if result.returncode == 0:
                candidate = json.loads(result.stdout)[0]
                if candidate["State"]["Running"]:
                    details = candidate
                    break
            if process.poll() is not None:
                raise AssertionError(process.communicate()[1].decode())
            time.sleep(0.05)
        assert details is not None
        policy = details["HostConfig"]
        assert policy["NetworkMode"] == "none"
        assert policy["ReadonlyRootfs"]
        assert policy["Memory"] == 128 * 1024**2
        assert policy["MemorySwap"] == policy["Memory"]
        assert policy["PidsLimit"] == 128
        writable = [mount for mount in details["Mounts"] if mount.get("RW") and mount["Type"] == "bind"]
        assert len(writable) == 1
        assert Path(writable[0]["Source"]) == tmp_path
        assert not any(mount["Destination"] == "/project" for mount in details["Mounts"])
    finally:
        _stop_container(name)
        process.communicate(timeout=10)
    assert subprocess.run(["docker", "inspect", name], capture_output=True).returncode != 0
