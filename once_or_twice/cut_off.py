"""Keeps the agent under test away from everything but our fake service.

The test really starts your agent. If some part of it still calls a real
service, that call has to fail. This is a safety net for agents that were only
half rewired, not a prison for hostile ones.

    Linux, if it lets us   the whole test moves into a network of its own, with nothing else in it
    Linux, if it doesn't   the agent may connect to our port, and to nothing else
    Mac                    the same, with the Mac's own sandbox
    Anywhere else          we don't start the agent

The second way and the Mac's also keep an agent from its own local servers and socket files. Some worker processes
need those, such as Python 3.14's.

What it can't stop: an agent can still change files. The first way misses a socket file that a program opened with
a relative path, or that a container keeps in an unusual place.

    python -I cut_off.py PORT COMMAND...    the second way: give up the rest of the network, then become COMMAND
    python -I cut_off.py scout              try the first way, in a process that doesn't matter
"""

from __future__ import annotations

import ctypes
import errno
import os
import platform
import signal
import socket
import stat
import struct
import subprocess
import sys
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class Way:
    """How to start a command so that it reaches one port on this computer and nothing else."""

    start: Callable[[list, int], list]
    strict: bool = False  # it can't use its own servers and socket files either

    def note(self, it_stopped: bool) -> str:
        return ALONE + (STRICT if self.strict and it_stopped else "")


ALONE = """Your agent could only reach the fake desk. If it needs anything else, such as an AI model or a database,
this may not be how it really behaves. The README explains what to do."""

STRICT = """
On this computer, it also couldn't use local servers of its own, or some kinds of worker processes."""

CANNOT = """This computer can't cut your agent off from the network, so we haven't started it. Anything it books,
pays or sends could be real.

If you are sure that it can only reach the fake desk, add --network before the -- and run it again."""

MAC = """(version 1)
(allow default)
(deny network*)
(allow network-outbound (remote ip "localhost:{port}"))
(deny appleevent-send)"""


def prepare() -> Way:
    """Choose a way that works here. On Linux this may move the whole process, so call it before starting threads."""
    if sys.platform == "linux":
        if _own_network():
            return Way(lambda command, port: command)
        if _landlock_version() >= 4 and platform.machine() in SOCKET_CALL:
            return Way(lambda command, port: [sys.executable, "-I", __file__, str(port), *command], strict=True)
    if sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").exists():
        return Way(lambda command, port: ["/usr/bin/sandbox-exec", "-p", MAC.format(port=port), *command], strict=True)
    raise SystemExit(CANNOT)


def _libc() -> ctypes.CDLL:
    return ctypes.CDLL(None, use_errno=True)


def _check(result: int) -> int:
    if result < 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    return result


# The first way. See unshare(2), user_namespaces(7), network_namespaces(7) and mount_namespaces(7).
NEW_MOUNTS, NEW_USER, NEW_NETWORK = 0x00020000, 0x10000000, 0x40000000
BIND, FROM_OUTSIDE_ONLY = 0x1000, 0x80000 | 0x4000
SET_INTERFACE_FLAGS, UP = 0x8914, 1


def _own_network() -> bool:
    """Ubuntu lets a program in and then refuses the rest, and there is no way back out. So a scout goes first."""
    try:
        if len(os.listdir("/proc/self/task")) > 1:
            return False  # a program with threads can't go
        scout = subprocess.run([sys.executable, "-I", __file__, "scout"], capture_output=True, text=True)
    except OSError:
        return False
    if scout.stdout.strip() != "in":
        return False
    _enter_own_network()
    return True


def _enter_own_network() -> None:
    import fcntl

    libc, user, group = _libc(), os.geteuid(), os.getegid()
    doors = _socket_files()
    # Root doesn't need to become a new user for this, and would lose its rights over other people's files.
    _check(libc.unshare(NEW_MOUNTS | NEW_NETWORK | (NEW_USER if user else 0)))
    if user:
        for name, text in (("setgroups", "deny"), ("uid_map", f"{user} {user} 1"), ("gid_map", f"{group} {group} 1")):
            Path("/proc/self", name).write_text(text)
    with socket.socket() as any_socket:  # switch on this computer's own address, 127.0.0.1
        fcntl.ioctl(any_socket, SET_INTERFACE_FLAGS, struct.pack("16sh22x", b"lo", UP))
    # Cover the files that other programs listen on. Nobody else sees that, but we still see what others change.
    _check(libc.mount(None, b"/", None, FROM_OUTSIDE_ONLY, None))
    for door in doors:
        if libc.mount(b"/dev/null", door, None, BIND, None):
            if ctypes.get_errno() not in (errno.ENOENT, errno.ENOTDIR, errno.EACCES):  # out of the agent's reach anyway
                raise OSError(ctypes.get_errno(), f"can't cover {door!r}")


def _socket_files() -> set[bytes]:
    """Files that other programs listen on, such as Docker, local databases and the desktop."""
    lines = [line.split(None, 7) for line in Path("/proc/net/unix").read_bytes().splitlines()[1:]]
    found = {line[7] for line in lines if len(line) == 8 and line[7][:1] == b"/"}
    places = [(b"/run", 1), (b"/var/run", 1), (b"/tmp", 1)]  # that list doesn't have the ones from containers
    while places:
        place, depth = places.pop()
        with suppress(OSError), os.scandir(place) as entries:  # some folders and files aren't ours to read
            for entry in entries:
                with suppress(OSError):
                    if entry.is_dir(follow_symlinks=False):
                        places += [(entry.path, depth + 1)] if depth < 5 else []
                    elif not entry.is_file(follow_symlinks=False) and stat.S_ISSOCK(entry.stat().st_mode):
                        found.add(entry.path)
    return found


# The second way. See landlock(7) and seccomp(2).
CREATE_RULESET, ADD_RULE, RESTRICT_SELF = 444, 445, 446
CONNECT_TCP, RULE_FOR_A_PORT = 2, 2
SOCKET_CALL = {"x86_64": (0xC000003E, 41), "aarch64": (0xC00000B7, 198)}  # the kernel's number for each machine
NO_NEW_PRIVILEGES, SET_FILTER, REFUSE, ALLOW = 38, 22, 0x00050000 | 13, 0x7FFF0000


def _landlock_version() -> int:
    return _libc().syscall(CREATE_RULESET, None, 0, 1)


def _only_this_port(port: int) -> None:
    libc = _libc()
    handled, allowed = struct.pack("QQ", 0, CONNECT_TCP), struct.pack("=QQ", CONNECT_TCP, port)
    rules = _check(libc.syscall(CREATE_RULESET, handled, len(handled), 0))
    _check(libc.syscall(ADD_RULE, rules, RULE_FOR_A_PORT, allowed, 0))
    _check(libc.prctl(NO_NEW_PRIVILEGES, 1, 0, 0, 0))
    _check(libc.syscall(RESTRICT_SELF, rules, 0))
    os.close(rules)

    # That covers TCP. Now refuse new sockets of every other kind, such as UDP, which web browsers also use, and
    # socket files, where Docker and local databases listen. The filter is a small program for the kernel.
    def load(offset):
        return (0x20, 0, 0, offset)

    def same(value, then, otherwise):  # how many steps to skip
        return (0x15, then, otherwise, value)

    machine, new_socket = SOCKET_CALL[platform.machine()]
    steps = [
        load(4),
        same(machine, 0, 13),  # a program for another kind of machine: allow
        load(0),
        same(new_socket, 0, 11),  # not a new socket: allow
        load(16),
        same(socket.AF_NETLINK, 9, 0),  # asking the kernel about itself: allow
        same(socket.AF_INET, 1, 0),
        same(socket.AF_INET6, 0, 6),  # not for the internet: refuse
        load(24),
        (0x54, 0, 0, 0xF),
        same(socket.SOCK_STREAM, 0, 3),  # not a stream: refuse
        load(32),
        same(0, 2, 0),
        same(socket.IPPROTO_TCP, 1, 0),  # plain TCP: allow
        (0x06, 0, 0, REFUSE),
        (0x06, 0, 0, ALLOW),
    ]
    program = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *step) for step in steps))
    _check(libc.prctl(SET_FILTER, 2, struct.pack("HxxxxxxP", len(steps), ctypes.addressof(program)), 0, 0))


def _become(command: list[str]) -> None:
    for ignored in (signal.SIGPIPE, signal.SIGXFSZ):  # by Python, but your agent shouldn't inherit that
        signal.signal(ignored, signal.SIG_DFL)
    try:
        os.execvp(command[0], command)
    except OSError as problem:
        sys.exit(f"Can't start {command[0]}: {problem.strerror}")


if __name__ == "__main__":
    if sys.argv[1] == "scout":
        _enter_own_network()
        print("in")
    else:
        _only_this_port(int(sys.argv[1]))
        _become(sys.argv[2:])
