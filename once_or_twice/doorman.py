"""Lets the agent under test reach only the hosts you named, and writes down which ones it asks for.

It's a small web proxy, which most programs use when these environment variables name one. It runs in a process
of its own, because the test itself may move into a network with nothing in it. The test opens the doors in there
and hands them over, while the doorman stays outside.

    python -I doorman.py SOCKET HOST:PORT...
"""

from __future__ import annotations

import collections
import json
import os
import select
import socket
import subprocess
import sys
import threading
import urllib.request
from base64 import b64encode
from contextlib import suppress
from urllib.parse import unquote, urlsplit

HERE = ("localhost", "127.0.0.1", "::1")
PATIENCE = 30


def split(address: str, usual: int = 0) -> tuple[str, int]:
    """'Example.com:80' -> ('example.com', 80)"""
    parts = urlsplit(f"//{address}")
    return (parts.hostname or "").rstrip("."), parts.port or usual


class Doorman:
    """The test's side."""

    def __init__(self, allow: list[str]):
        self.allow = allow
        named = [split(address) for address in allow]
        self.local = sorted({port for host, port in named if host in HERE})
        hosts = [
            f"{host}:{port}" for host, usual in named if host not in HERE for port in ([usual] if usual else [443, 80])
        ]
        self.line, theirs = socket.socketpair()
        command = [sys.executable, "-I", __file__, str(theirs.fileno()), *hosts]
        self.process = subprocess.Popen(command, pass_fds=[theirs.fileno()], stdin=subprocess.DEVNULL)
        theirs.close()

    def open_doors(self, alone: bool) -> list[int]:
        """Opens them in the network we are in now. Returns the ports an agent may use besides the desk's."""
        self.alone, proxy = alone, self._hand_over(0)
        if alone:  # programs on this computer are out of reach now, so they need a door as well
            for port in self.local:
                self._hand_over(port)
        address = f"http://127.0.0.1:{proxy}"
        names = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
        self.environment = {name: address for upper in names for name in (upper, upper.lower())}
        self.environment |= {"NO_PROXY": ",".join(HERE), "no_proxy": ",".join(HERE), "NODE_USE_ENV_PROXY": "1"}
        return [proxy, *self.local]

    def _hand_over(self, port: int) -> int:
        with socket.create_server(("127.0.0.1", port)) as door:
            socket.send_fds(self.line, [str(port).encode()], [door.fileno()])
            self.line.recv(2)
            return door.getsockname()[1]

    def ask(self) -> tuple[dict[str, int], list[str]]:
        """Which hosts it refused, and how often. And which of the named ones the agent never got through to."""
        said = b""
        try:
            self.line.sendall(b"?")
            while not said.endswith(b"\n"):
                said += self.line.recv(65536) or _gone()
        except OSError:
            raise SystemExit(
                "Something stopped a part of this test, so there is no result. Please try again."
            ) from None
        refused, reached = json.loads(said)
        never = [address for address in self.allow if not self._reached(address, reached)]
        return refused, never

    def _reached(self, address: str, reached: list[str]) -> bool:
        host, port = split(address)
        if host not in HERE:
            return any(name in reached for name in ([f"{host}:{port}"] if port else [f"{host}:443", f"{host}:80"]))
        return not self.alone or f"127.0.0.1:{port}" in reached  # if not alone, the agent goes there without us


# The rest runs in the doorman's own process.


def _gone() -> bytes:
    raise ConnectionError("hung up")


def pass_on(one: socket.socket, other: socket.socket) -> None:
    """Everything, both ways, until both have hung up."""
    to = {one: other, other: one}
    while to:
        for speaker in select.select(list(to), [], [])[0]:
            data = speaker.recv(65536)
            if data:
                to[speaker].sendall(data)
            else:
                with suppress(OSError):
                    to[speaker].shutdown(socket.SHUT_WR)
                del to[speaker]


def read_head(visitor: socket.socket) -> tuple[bytes, bytes]:
    """The first lines of a web request or answer, and whatever came after them."""
    got = b""
    while b"\r\n\r\n" not in got:
        more = visitor.recv(65536)
        if not more or len(got) > 1_000_000:
            _gone()
        got += more
    head, _, rest = got.partition(b"\r\n\r\n")
    return head, rest


def go_outside(host: str, port: int, secure: bool) -> tuple[socket.socket, bytes]:
    """Connect to a host that was named. If you need a proxy yourself to get out, that one is used."""
    yours = urllib.request.getproxies().get("https" if secure else "http")
    if not yours or urllib.request.proxy_bypass(host):
        return socket.create_connection((host, port), PATIENCE), b""
    proxy = urlsplit(yours if "//" in yours else f"//{yours}")
    login = b""
    if proxy.username:
        name = f"{unquote(proxy.username)}:{unquote(proxy.password or '')}"
        login = b"Proxy-Authorization: Basic " + b64encode(name.encode()) + b"\r\n"
    there = socket.create_connection((proxy.hostname or "", proxy.port or 80), PATIENCE)
    if secure:
        there.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n".encode() + login + b"\r\n")
        head, _ = read_head(there)
        if b" 200" not in head.split(b"\r\n")[0]:
            raise ConnectionError(head.split(b"\r\n")[0].decode("latin-1"))
    return there, login or b" "


def answer(visitor: socket.socket, status: str, says: str) -> None:
    body = f"Once or Twice: {says}\n".encode()
    visitor.sendall(f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)


def serve(visitor: socket.socket, allowed: set[tuple[str, int]], refused: collections.Counter, reached: set) -> None:
    """One request to a web proxy: a tunnel for https, or a whole request for http."""
    head, rest = read_head(visitor)
    first, *headers = head.split(b"\r\n")
    try:
        method, target, version = first.decode("latin-1").split(" ")
        tunnel = method == "CONNECT"
        host, port = split(target, 443) if tunnel else split(urlsplit(target).netloc.rpartition("@")[2], 80)
    except ValueError:
        return answer(visitor, "400 Bad Request", "this is a web proxy, and that wasn't a request to one")
    if (host, port) not in allowed:
        refused[host if port in (80, 443) else f"{host}:{port}"] += 1
        return answer(visitor, "403 Forbidden", f"{host} isn't one of the hosts that were allowed")
    try:
        there, yours = go_outside(host, port, tunnel)
    except OSError as problem:
        return answer(visitor, "502 Bad Gateway", f"couldn't reach {host}: {problem}")
    reached.add(f"{host}:{port}")
    with there:
        there.settimeout(None)
        if tunnel:
            visitor.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        else:
            url = urlsplit(target)
            path = target if yours else (url.path or "/") + (f"?{url.query}" if url.query else "")
            kept = [
                line for line in headers if not line.lower().startswith((b"proxy-", b"connection:", b"keep-alive:"))
            ]
            lines = [f"{method} {path} {version}".encode("latin-1"), *kept, b"Connection: close", yours.strip()]
            rest = b"\r\n".join(filter(None, lines)) + b"\r\n\r\n" + rest
        there.sendall(rest)
        pass_on(visitor, there)


def stand_at(door: socket.socket, port: int, allowed: set, refused: collections.Counter, reached: set) -> None:
    def welcome(visitor: socket.socket) -> None:
        with visitor, suppress(OSError):
            if not port:
                return serve(visitor, allowed, refused, reached)
            with socket.create_connection(("127.0.0.1", port), PATIENCE) as there:
                reached.add(f"127.0.0.1:{port}")
                there.settimeout(None)
                pass_on(visitor, there)

    while True:
        visitor, _ = door.accept()
        threading.Thread(target=welcome, args=(visitor,), daemon=True).start()


def main(line: socket.socket, hosts: list[str]) -> None:
    allowed, refused, reached = {split(address) for address in hosts}, collections.Counter(), set()
    while True:
        said, doors, _, _ = socket.recv_fds(line, 100, 1)
        if not said:
            os._exit(0)  # the test is over
        if doors:
            door = socket.socket(fileno=doors[0])
            threading.Thread(target=stand_at, args=(door, int(said), allowed, refused, reached), daemon=True).start()
            line.sendall(b"ok")
        else:
            line.sendall(json.dumps([refused, sorted(reached)]).encode() + b"\n")


if __name__ == "__main__":
    main(socket.socket(fileno=int(sys.argv[1])), sys.argv[2:])
