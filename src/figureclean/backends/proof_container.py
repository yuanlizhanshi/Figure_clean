"""Run the development Docker writer in a disposable, bounded container."""

import json
import os
from pathlib import Path
import subprocess


def isolated_command(root, arguments):
    """Mount only backend resources and the current project workspace."""
    name = os.environ["FIGURECLEAN_WORKER_CONTAINER"]
    workspace = Path(os.environ["FIGURECLEAN_WORKER_WORKSPACE"]).resolve()
    root = Path(root).resolve()
    relative = workspace.relative_to(root)
    limits = json.loads(os.environ["FIGURECLEAN_WORKER_LIMITS"])
    image = os.environ.get("FIGURECLEAN_PROOF_IMAGE", "figureclean-proof-runtime:local-validation")
    reference = subprocess.run(
        ["docker", "inspect", "figureclean-proof-build"],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )
    mounts = json.loads(reference.stdout)[0]["Mounts"]
    command = [
        "docker",
        "run",
        "--pull=never",
        "--rm",
        "--name",
        name,
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=128",
        "--memory",
        f"{limits['memory_mb']}m",
        "--memory-swap",
        f"{limits['memory_mb']}m",
        f"--cpus={limits.get('cpu_cores', 2)}",
        "--ulimit",
        f"cpu={limits['cpu_seconds']}:{limits['cpu_seconds']}",
        "--ulimit",
        f"fsize={limits['output_mb'] * 1024**2}:{limits['output_mb'] * 1024**2}",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,size=512m",
        "--env",
        "HOME=/tmp",
        "--workdir",
        "/tmp",
    ]
    for mount in mounts:
        if mount["Destination"] not in ("/work", "/windows-fonts"):
            continue
        command += ["--mount", f"type=bind,src={mount['Source']},dst={mount['Destination']},readonly"]
    command += ["--mount", f"type=bind,src={workspace},dst=/project/{relative}"]
    for value in (
        "LD_LIBRARY_PATH=/opt/proof-deps/lib:/opt/proof-deps/lib/x86_64-linux-gnu:/work/build/lib",
        "FONTCONFIG_FILE=/work/fonts.conf",
        "INKSCAPE_DATADIR=/work/PROOF-vector-workspace/share",
        "OMP_NUM_THREADS=1",
    ):
        command += ["--env", value]
    return command + [image, "/work/build/bin/inkscape", *arguments]
