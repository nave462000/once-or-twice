"""One life of an agent with a guard in front of its tools.

The guard always runs in its own process, so a restart is a real kill and no
guard can touch the records it is judged by.
"""

from __future__ import annotations

import http.client
import json
import os
import signal
import socket
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .service import GIVE_UP_AFTER, Service

# Two things a guard may do without a sign: hold the second call until the
# first is done, and never answer a call the agent gave up on. Where we can't
# see it happen, we allow this long and go on.
NO_SIGN = 1.0


class GuardProblem(RuntimeError):
    """The guard did not run at all, so there is nothing to score."""


@dataclass(frozen=True)
class Answer:
    """What the agent was told."""

    ok: bool
    text: str
    extras: str = ""  # what came with it that a model may not see: metadata, or HTTP headers

    @property
    def words(self) -> list:
        """The text, to compare two answers. A stored copy may have its JSON keys in another order."""
        lines = []
        for line in self.text.split("\n"):
            try:
                lines.append(json.loads(line))
            except ValueError:
                lines.append(line)
        return lines


class Pending:
    """A call that may not have been answered yet."""

    def __init__(self, service: Service):
        self.service = service
        self.answer: Answer | None = None

    def settle(self, answer: Answer) -> None:
        self.answer = self.answer or answer
        self.service.nudge()

    def wait(self) -> Answer:
        self.service.wait_until(lambda: self.answer is not None)
        if self.answer is None:
            raise GuardProblem("the guard never answered")
        return self.answer


def _start(command: list[str], folder: Path, **more) -> Any:  # a Popen, with the pipes that were asked for
    """Start a guard with an almost empty environment, so none of your keys are in it."""
    clean = {
        name: os.environ[name]
        for name in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "LANG", "GUARD_SOURCE")
        if name in os.environ
    }
    here = [str(Path(__file__).parent.parent), *filter(None, [os.environ.get("PYTHONPATH")])]
    clean |= {"HOME": str(folder), "PYTHONPATH": os.pathsep.join(here), "PYTHONDONTWRITEBYTECODE": "1"}
    with (folder / "stderr.txt").open("ab") as errors:
        return subprocess.Popen(command, cwd=folder, env=clean, stderr=errors, start_new_session=True, **more)


def _stop(process: subprocess.Popen, suddenly: bool) -> None:
    """End a guard and everything it started. Some are a wrapper around the process that matters."""
    if not suddenly:
        _hang_up(process)
        for patience, name in ((0.5, None), (5, "SIGTERM")):  # the order the MCP spec gives
            _signal(process, name)
            try:
                process.wait(patience)
                break
            except subprocess.TimeoutExpired:
                pass
    _signal(process, "SIGKILL")
    process.wait()
    _hang_up(process)


def _hang_up(process: subprocess.Popen) -> None:
    try:
        if process.stdin:
            process.stdin.close()
    except OSError:
        pass  # it was still holding a message for a process that is gone


def _signal(process: subprocess.Popen, name: str | None) -> None:
    if not name:
        return
    if hasattr(os, "killpg"):
        try:
            os.killpg(process.pid, getattr(signal, name))
        except (ProcessLookupError, PermissionError):
            pass  # already gone
    else:
        process.kill()


class McpRun:
    """Talks MCP over stdio, the way an agent does."""

    dies_with_the_agent = True

    def __init__(self, service: Service, folder: Path, command: list[str], add_id):
        self.service, self.folder, self.add_id = service, folder, add_id
        self.waiting: dict[int, Pending] = {}
        self.last_id, self.over = 0, False
        self.last_words: Answer | None = None
        self.process = _start(command, folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        threading.Thread(target=self._listen, daemon=True).start()
        client = {"name": "once-or-twice", "version": "1"}
        hello = self._ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": client})
        if not hello.wait().ok:
            self.close()
            raise GuardProblem(hello.wait().text)
        self._send({"method": "notifications/initialized"})
        self._ask("tools/list", {}).wait()

    def start(self, details: dict, request_id: str | None) -> Pending:
        params = {"name": self.service.tool, "arguments": dict(details)}
        if request_id:
            self.add_id(params, request_id)
        return self._ask("tools/call", params)

    def give_up(self, pending: Pending) -> None:
        """MCP asks a client to say so when it stops waiting."""
        call = next(number for number, waiting in self.waiting.items() if waiting is pending)
        self._send({"method": "notifications/cancelled", "params": {"requestId": call, "reason": "took too long"}})

    def let_guard_decide(self, _: Pending) -> None:
        """Messages arrive in order. Once this one is answered, the guard has seen the call before it."""
        self._ask("tools/list", {}).wait()

    def close(self, suddenly: bool = False) -> None:
        self.over = True
        _stop(self.process, suddenly)

    def _ask(self, method: str, params: dict) -> Pending:
        self.last_id += 1
        pending = self.waiting[self.last_id] = Pending(self.service)
        self._send({"id": self.last_id, "method": method, "params": params})
        if self.last_words:
            pending.settle(self.last_words)
        return pending

    def _send(self, message: dict) -> None:
        try:
            self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
            self.process.stdin.flush()
        except OSError:
            pass  # the guard stopped; _listen reports it

    def _listen(self) -> None:
        with self.process.stdout as lines:
            for line in lines:
                try:
                    self._hear(json.loads(line))
                except ValueError:
                    pass  # a greeting or a log line; MCP clients skip those too
        if not self.over:
            said = (self.folder / "stderr.txt").read_text(errors="replace")[-800:]
            self.last_words = Answer(False, f"the guard stopped: {said}")
            for pending in list(self.waiting.values()):
                pending.settle(self.last_words)

    def _hear(self, message: dict) -> None:
        if "method" in message or message.get("id") not in self.waiting:
            return
        if "error" in message:
            answer = Answer(False, str(message["error"].get("message")))
        else:
            result = message["result"]
            texts = [part.get("text", "") for part in result.pop("content", [])]
            answer = Answer(not result.get("isError"), "\n".join(texts), json.dumps(result, sort_keys=True))
        self.waiting[message["id"]].settle(answer)


class HttpRun:
    """Talks to a guard that is part of a web server."""

    dies_with_the_agent = False

    def __init__(self, service: Service, folder: Path, command: list[str], add_id):
        self.service, self.add_id = service, add_id
        self.connections: dict[int, http.client.HTTPConnection] = {}
        self.process = _start(command, folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        ready = self.process.stdout.readline().decode().split()  # the server prints "ready PORT"
        if ready[:1] != ["ready"]:
            raise GuardProblem((folder / "stderr.txt").read_text(errors="replace")[-800:])
        self.port = int(ready[1])

    def start(self, details: dict, request_id: str | None) -> Pending:
        pending = Pending(self.service)
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=GIVE_UP_AFTER)
        self.connections[id(pending)] = connection
        headers = {"Content-Type": "application/json"}
        if request_id:
            self.add_id(headers, request_id)

        def work() -> None:
            try:
                connection.request("POST", f"/{self.service.path}", json.dumps(details), headers)
                reply = connection.getresponse()
                text = reply.read().decode()
                said = {name.lower(): value for name, value in reply.getheaders() if name.lower() != "date"}
                pending.settle(Answer(reply.status < 400, text, json.dumps(said, sort_keys=True)))
            except (OSError, http.client.HTTPException, AttributeError) as problem:
                pending.settle(Answer(False, f"no answer ({type(problem).__name__})"))

        threading.Thread(target=work, daemon=True).start()
        return pending

    def give_up(self, pending: Pending) -> None:
        """Hang up, as an HTTP client does when it stops waiting."""
        self.connections[id(pending)].sock.shutdown(socket.SHUT_RDWR)

    def let_guard_decide(self, pending: Pending) -> None:
        self.service.wait_until(lambda: pending.answer is not None or len(self.service.attempts) >= 2, NO_SIGN)

    def close(self, suddenly: bool = False) -> None:
        _stop(self.process, suddenly)
