"""Guards we know how to run. Each file in this folder describes one, and is found by itself.

A guard file has a GUARD and the few lines that start it:

    a proxy       command(setup, folder, server, tool)       the command to put in front of an MCP server
    a library     wrap(setup, folder, act, tool)             a function (details, request_id) -> answer
    a web server  command(setup, folder, service_url, tool)  a command that prints "ready PORT"

`tool` is the tool to guard, such as "book_room".

A proxy or web server can also have add_id(place, request_id), which passes on
the ID of a request the way the guard's docs say. `folder` is empty at the start
of each situation and survives a restart, like a disk. If the guard needs
Redis, one is waiting at folder/redis.sock.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import pkgutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from ..runs import HttpRun, McpRun
from ..service import Service

PROXY, LIBRARY, WEB = "MCP proxy", "Python library", "web server"


@dataclass(frozen=True)
class Setup:
    key: str  # "default" or "documented"
    ids: bool  # does the caller give each customer request its own ID?
    how: str = ""  # what we did, so a reader can check it
    caller_must: str = ""  # what the caller has to know or do
    docs: str = ""  # where the guard's own docs say so
    if_nothing_was_saved: str = ""  # what a retry gets when the first try really failed
    other_label: str = ""  # when the second setup isn't quite what the docs advise
    service_honours_keys: bool = False  # only for the comparison with no guard at all

    @property
    def label(self) -> str:
        return self.other_label or {"default": "Default", "documented": "As its docs advise"}[self.key]


@dataclass(frozen=True)
class Guard:
    kind: str  # PROXY, LIBRARY or WEB
    setups: tuple[Setup, ...]
    # The rest is for guards we publish. Your own file can leave it out.
    name: str = ""
    maker: str = ""
    home: str = ""
    licence: str = ""
    version: str = ""
    source: str = ""  # "pypi:NAME==VERSION" or "git:URL@COMMIT"
    install: tuple[str, ...] = ()  # shell commands, run in a container with the source in /guard
    needs: tuple[str, ...] = ()  # "node", "redis"
    good_at: str = ""  # what it does well, in one or two sentences
    remembers: str = ""  # how long, and where


def names() -> list[str]:
    return sorted(module.name.replace("_", "-") for module in pkgutil.iter_modules(__path__))


def find(name: str) -> ModuleType:
    """The file for a guard we publish, or your own file if `name` is a path."""
    if name in names():
        return importlib.import_module(f"{__name__}.{name.replace('-', '_')}")
    if not name.endswith(".py") or not Path(name).is_file():
        raise SystemExit(f"No guard called {name!r}. Give the path of a .py file, or one of: {', '.join(names())}")
    spec = importlib.util.spec_from_file_location("your_guard", name)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def source_folder() -> Path:
    """Where the source is, for a guard that isn't on PyPI."""
    return Path(os.environ.get("GUARD_SOURCE", "/guard"))


class Opener:
    """Starts one run of a guard, and starts it again when the agent restarts."""

    def __init__(self, name: str, setup: Setup):
        self.name = str(Path(name).resolve()) if name.endswith(".py") else name
        self.file, self.setup = find(name), setup
        self.redis: Any = None

    def __call__(self, service: Service, url: str, folder: Path):
        guard, setup = self.file.GUARD, self.setup.key
        if "redis" in guard.needs and not self.redis:
            self.redis = _start_redis(folder)
        if guard.kind == WEB:
            return HttpRun(service, folder, self.file.command(setup, folder, url, service.tool), self.file.add_id)
        if guard.kind == LIBRARY:
            command = [sys.executable, "-m", "once_or_twice.tool_server", self.name, setup, str(folder), url]
            return McpRun(
                service, folder, command, lambda params, request_id: params.update(_meta={"request_id": request_id})
            )
        front = str(Path(__file__).parent.parent / "mcp_front.py")
        command = self.file.command(setup, folder, [sys.executable, "-I", front, url], service.tool)
        return McpRun(service, folder, command, getattr(self.file, "add_id", None))

    def finish(self) -> None:
        if self.redis:
            self.redis.kill()
            self.redis.wait()
            self.redis.stdout.close()
            self.redis = None


def _start_redis(folder: Path) -> subprocess.Popen:
    """A Redis of its own for each situation. It outlives the agent, as a real one would."""
    options = ["--port", "0", "--unixsocket", str(folder / "redis.sock"), "--save", "", "--dir", str(folder)]
    server: Any = subprocess.Popen(["redis-server", *options], stdout=subprocess.PIPE)
    for line in server.stdout:
        if b"ready to accept connections" in line.lower():  # 7.0 writes it differently than 7.2
            return server
    raise RuntimeError("redis-server did not start")
