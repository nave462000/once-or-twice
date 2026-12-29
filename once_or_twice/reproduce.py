"""Run a guard in a container that can't reach the network or your files.

The container is built with the guard's pinned version. Only that step uses the
network. The test itself runs with no network, no privileges and a disk it
can't write to.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .guards import Guard, find

PYTHON = "python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76"
EXTRAS = {
    "node": """COPY --from=node:22-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e \\
  /usr/local /opt/node
ENV PATH=/opt/node/bin:$PATH""",
    "redis": """COPY --from=redis:7-bookworm@sha256:19f8c410eb398a34e767a57c9fd37cb9fb6e8c7b34439db8e8b856d861c10669 \\
  /usr/local/bin/redis-server /usr/local/bin/redis-server""",
}
LOCKED_DOWN = [
    "--network=none",
    "--read-only",
    "--tmpfs=/tmp:size=256m",
    "--user=65534:65534",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--pids-limit=512",
    "--memory=2g",
]


def dockerfile(guard: Guard) -> str:
    base = os.environ.get("ONCE_OR_TWICE_BASE", PYTHON)  # for networks that need their own certificates
    lines = [f"FROM {base}", *(EXTRAS[need] for need in guard.needs), "WORKDIR /guard", "COPY source /guard"]
    lines += [f"RUN {command}" for command in guard.install]
    return "\n".join([*lines, "COPY once_or_twice /test/once_or_twice", "WORKDIR /test", ""])


def fetch(guard: Guard, folder: Path) -> None:
    """Get the exact commit, for a guard that isn't on PyPI."""
    folder.mkdir()
    if guard.source.startswith("git:"):
        url, commit = guard.source[len("git:") :].rsplit("@", 1)
        git = ["git", "-c", "core.hooksPath=/dev/null", "-c", "advice.detachedHead=false"]
        subprocess.run([*git, "clone", "--quiet", url, str(folder)], check=True)
        subprocess.run([*git, "-C", str(folder), "checkout", "--quiet", commit], check=True)
        shutil.rmtree(folder / ".git")


def build(name: str) -> str:
    guard, image = find(name).GUARD, f"once-or-twice-{name}"
    with tempfile.TemporaryDirectory(prefix="once-or-twice-") as temporary:
        folder = Path(temporary)
        fetch(guard, folder / "source")
        here = Path(__file__).parent
        shutil.copytree(here, folder / "once_or_twice", ignore=shutil.ignore_patterns("__pycache__"))
        (folder / "Dockerfile").write_text(dockerfile(guard))
        subprocess.run(
            ["docker", "build", "--quiet", "--tag", image, str(folder)], check=True, stdout=subprocess.DEVNULL
        )
    return image


def reproduce(name: str, repeat: int) -> list[dict]:
    """Build, run, and return the guard's rows."""
    if not shutil.which("docker"):
        raise SystemExit(
            "This needs Docker, to keep other people's code away from your files. CONTRIBUTING.md has another way."
        )
    image, container = build(name), f"once-or-twice-{name}-{os.getpid()}"
    test = ["python", "-B", "-m", "once_or_twice", "guard", name, "--repeat", str(repeat), "--json"]
    command = ["docker", "run", "--rm", "--init", "--name", container, *LOCKED_DOWN, image, *test]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=600)
    finally:
        subprocess.run(["docker", "rm", "--force", container], capture_output=True)  # if it is still there
    if done.returncode:
        raise SystemExit(done.stderr or done.stdout)
    return json.loads(done.stdout)
