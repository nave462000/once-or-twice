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
import re
import select
import socket
import subprocess
import sys
import threading
import urllib.request
from base64 import b64encode
from contextlib import suppress
from urllib.parse import SplitResult, unquote, urlsplit

HERE, PATIENCE = "localhost", 30
KINDS = ("http", "https", "all")


def split(address: str, usual: int = 0) -> tuple[str, int]:
    """'Example.com:80' -> ('example.com', 80)"""
    parts = urlsplit(f"//{address}")
    return (parts.hostname or "").rstrip("."), parts.port or usual


def known_as(host: str) -> str:
    """This computer has several names. To compare them, we use one."""
    return HERE if host in ("127.0.0.1", "::1") else host


def opened_by(address: str) -> list[tuple[str, int]]:
    """One --allow opens the port you named, or the two usual ones."""
    host, port = split(address)
    return [(known_as(host), one) for one in ([port] if port else [443, 80])]


def _answers(address: str, port: int) -> bool:
    with suppress(OSError):
        socket.create_connection((address, port), 5).close()
        return True
    return False


def your_proxies() -> dict[str, SplitResult]:
    """The ones that you need yourself to get out. Whoever may use them can reach everything."""
    named = urllib.request.getproxies()  # it also has others, such as NPM_CONFIG_NO_PROXY
    return {
        kind: urlsplit(named[kind] if "//" in named[kind] else f"//{named[kind]}") for kind in KINDS if kind in named
    }


class Doorman:
    """The test's side."""

    def __init__(self, allow: list[str]):
        self.allow = allow
        hosts = [one for address in allow for one in opened_by(address)]
        here = sorted({port for host, port in hosts if host == HERE})
        self.local = {port: [one for one in ("127.0.0.1", "::1") if _answers(one, port)] for port in here}
        self.line, theirs = socket.socketpair()
        command = [sys.executable, "-I", __file__, str(theirs.fileno()), *(f"{host}:{port}" for host, port in hosts)]
        self.process = subprocess.Popen(command, pass_fds=[theirs.fileno()], stdin=subprocess.DEVNULL)
        theirs.close()

    def open_doors(self, alone: bool) -> int:
        """Opens them in the network we are in now. Returns the proxy's port."""
        proxy = self._hand_over("proxy", "127.0.0.1", 0)
        if alone:  # programs on this computer are out of reach now, so they need a door as well
            for port, addresses in self.local.items():
                for address in addresses:
                    with suppress(OSError):  # this network may not have ::1. Then the agent never gets through
                        self._hand_over("program", address, port)
        return proxy

    def _hand_over(self, what: str, address: str, port: int) -> int:
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        with socket.create_server((address, port), family=family) as door:
            self._tell(what, door)
            return door.getsockname()[1]

    def _tell(self, what: str, door: socket.socket | None = None) -> list:
        said = b""
        try:
            if door:
                socket.send_fds(self.line, [what.encode()], [door.fileno()])
            else:
                self.line.sendall(what.encode())
            while not said.endswith(b"\n"):
                said += self.line.recv(65536) or _gone()
        except OSError:
            stopped = "Something stopped a part of this test, so there is no result. Please try again."
            raise SystemExit(stopped) from None
        return json.loads(said)

    def ask(self) -> tuple[dict[str, int], list[str]]:
        """Which hosts it blocked, and how often. And which of the named ones the agent never got through to."""
        blocked, reached = self._tell("report")
        return blocked, [address for address in self.allow if not self._reached(address, reached)]

    def _reached(self, address: str, reached: list[str]) -> bool:
        if sys.platform == "darwin" and split(address)[0] == HERE:
            return True  # a Mac lets the agent go there without us, so we can't tell
        return any(f"{host}:{port}" in reached for host, port in opened_by(address))


# The rest runs in the doorman's own process.


def _gone() -> bytes:
    raise ConnectionError("hung up")


def pass_on(visitor: socket.socket, there: socket.socket, left: int = sys.maxsize) -> None:
    """Everything, both ways, until both have hung up. The visitor may only say this many bytes more."""
    to = {visitor: there, there: visitor}
    while to:
        for speaker in select.select(list(to), [], [])[0]:
            data = speaker.recv(65536)
            if not data:
                with suppress(OSError):
                    to[speaker].shutdown(socket.SHUT_WR)
                del to[speaker]
            elif speaker is there:
                visitor.sendall(data)
            else:
                there.sendall(data[:left])
                left -= len(data[:left])


def one_answer(visitor: socket.socket, there: socket.socket, left: int) -> None:
    """The rest of one question, and its answer. Then the client has to hang up, because its next question may be
    for another host. So it comes back to the door, even if the other side would have kept the line open."""
    unknown = left == sys.maxsize
    said, speakers = b"", [visitor, there]
    while True:
        while b"\r\n\r\n" not in said:
            for speaker in select.select(speakers, [], [])[0]:
                data = speaker.recv(65536)
                if speaker is there:
                    said += data or _gone()
                elif data:
                    there.sendall(data[:left])
                    left -= len(data[:left])
                else:
                    speakers.remove(visitor)  # it has asked everything, and only listens now
        head, _, said = said.partition(b"\r\n\r\n")
        first, *headers = head.split(b"\r\n")
        if not re.match(rb"\S+ 1(?!01)", first):
            break
        visitor.sendall(head + b"\r\n\r\n")  # "go on", which isn't the answer yet
    visitor.sendall(b"\r\n".join([first, *for_both(headers), b"Connection: close"]) + b"\r\n\r\n" + said)
    pass_on(visitor, there, 0 if unknown else left)  # if we can't tell where the question ends, it ends here


def length(headers: list[bytes]) -> int:
    """How much belongs to this question. If the client sends it in pieces, we can't tell."""
    named = {name.lower(): value for name, _, value in (line.partition(b":") for line in headers)}
    return sys.maxsize if b"transfer-encoding" in named else int(named.get(b"content-length") or 0)


def for_both(headers: list[bytes]) -> list[bytes]:
    """Without the ones that are only about the line to us."""
    return [line for line in headers if not line.lower().startswith((b"proxy-", b"connection:", b"keep-alive:"))]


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
    proxy = your_proxies().get("https" if secure else "http")
    if known_as(host) == HERE or not proxy or urllib.request.proxy_bypass(host):
        return socket.create_connection((host, port), PATIENCE), b""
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


def serve(visitor: socket.socket, allowed: set[tuple[str, int]], blocked: collections.Counter, reached: set) -> None:
    """One request to a web proxy: a tunnel for https, or a whole question for http."""
    head, rest = read_head(visitor)
    first, *headers = head.split(b"\r\n")
    try:
        method, target, version = first.decode("latin-1").split(" ")
        tunnel, url = method == "CONNECT", urlsplit(target)
        usual = 443 if tunnel else {"https": 443, "http": 80}[url.scheme]
        (host, port), left = split(target if tunnel else url.netloc, usual), length(headers)
    except (ValueError, KeyError):
        blocked["something that isn't a web address"] += 1
        return answer(visitor, "400 Bad Request", "this is a web proxy, and that wasn't a request to one")
    if (known_as(host), port) not in allowed:
        blocked[host if port in (80, 443) else f"{host}:{port}"] += 1
        return answer(visitor, "403 Forbidden", f"{host} isn't one of the hosts that were allowed")
    if not tunnel and url.scheme == "https":
        blocked[f"{host}, in a way that would have sent everything unencrypted"] += 1
        return answer(visitor, "400 Bad Request", "for https, ask for a tunnel (CONNECT)")
    try:
        there, yours = go_outside(host, port, tunnel)
    except OSError as problem:
        return answer(visitor, "502 Bad Gateway", f"couldn't reach {host}: {problem}")
    reached.add(f"{known_as(host)}:{port}")
    with there:
        there.settimeout(None)
        if tunnel:
            visitor.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            there.sendall(rest)
            return pass_on(visitor, there)
        path = target if yours else (url.path or "/") + (f"?{url.query}" if url.query else "")
        lines = [
            f"{method} {path} {version}".encode("latin-1"),
            *for_both(headers),
            b"Connection: close",
            yours.strip(),
        ]
        there.sendall(b"\r\n".join(filter(None, lines)) + b"\r\n\r\n" + rest[:left])
        one_answer(visitor, there, left - len(rest[:left]))


def stand_at(door: socket.socket, proxy: bool, allowed: set, blocked: collections.Counter, reached: set) -> None:
    def welcome(visitor: socket.socket) -> None:
        with visitor, suppress(OSError):
            if proxy:
                return serve(visitor, allowed, blocked, reached)
            address, port = door.getsockname()[:2]  # where we stand is where the program is, outside
            with socket.create_connection((address, port), PATIENCE) as there:
                reached.add(f"{HERE}:{port}")
                there.settimeout(None)
                pass_on(visitor, there)

    while True:
        visitor, _ = door.accept()
        threading.Thread(target=welcome, args=(visitor,), daemon=True).start()


def main(line: socket.socket, hosts: list[str]) -> None:
    allowed = {(known_as(host), port) for host, port in map(split, hosts)}
    blocked: collections.Counter[str] = collections.Counter()
    reached: set[str] = set()
    while True:
        said, doors, _, _ = socket.recv_fds(line, 100, 1)
        if not said:
            os._exit(0)  # the test is over
        if doors:
            door = socket.socket(fileno=doors[0])
            who = (door, said == b"proxy", allowed, blocked, reached)
            threading.Thread(target=stand_at, args=who, daemon=True).start()
        line.sendall(json.dumps([blocked, sorted(reached)]).encode() + b"\n")


if __name__ == "__main__":
    main(socket.socket(fileno=int(sys.argv[1])), sys.argv[2:])
