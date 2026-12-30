"""Keeps the agent under test away from everything but our fake service.

The test really starts your agent. If some part of it still calls a real
service, that call has to fail. This is a safety net for agents that were only
half rewired, not a prison for hostile ones.

    Linux, if it lets us   the whole test moves into a network of its own, with nothing else in it
    Linux, if it doesn't   the agent may connect to our port, and to nothing else. It can't use socket files
                           either, and some programs need those for themselves, such as Python 3.14's worker processes
    Mac                    the same, with the Mac's own sandbox
    Anywhere else          we don't start the agent

    python -I cut_off.py PORT COMMAND...    the second way: give up the rest of the network, then become COMMAND
"""

from __future__ import annotations

import ctypes
import os
import platform
import socket
import struct
import sys
from pathlib import Path
from typing import Callable

Start = Callable[[list, int], list]

CANNOT = """This computer can't cut your agent off from the network, so we haven't started it. Anything it books,
pays or sends could be real.

If you are sure that it can only reach the fake desk, add --network before the -- and run it again."""

MAC = """(version 1)
(allow default)
(deny network*)
(allow network-outbound (remote ip "localhost:{port}"))
(deny appleevent-send)"""


def prepare() -> Start:
    """How to start a command so that it reaches one port on this computer and nothing else.

    On Linux this may move the whole process, so call it before starting any threads.
    """
    if sys.platform == "linux":
        if _own_network():
            return lambda command, port: command
        if _landlock_version() >= 4 and platform.machine() in SOCKET_CALL:
            return lambda command, port: [sys.executable, "-I", __file__, str(port), *command]
    if sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").exists():
        return lambda command, port: ["/usr/bin/sandbox-exec", "-p", MAC.format(port=port), *command]
    raise SystemExit(CANNOT)


def _libc() -> ctypes.CDLL:
    return ctypes.CDLL(None, use_errno=True)


def _check(result: int) -> int:
    if result < 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    return result


# The first way. See unshare(2), user_namespaces(7) and network_namespaces(7).
NEW_MOUNTS, NEW_USER, NEW_NETWORK = 0x00020000, 0x10000000, 0x40000000
BIND, PRIVATE_AND_BELOW = 0x1000, 0x40000 | 0x4000
SET_INTERFACE_FLAGS, UP = 0x8914, 1


def _own_network() -> bool:
    # Ubuntu lets a program in and then refuses the rest, and there is no way back out. So a copy of us goes first.
    scout = os.fork()
    if not scout:
        try:
            _enter_own_network()
            os._exit(0)
        finally:
            os._exit(1)
    if os.waitpid(scout, 0)[1]:
        return False
    _enter_own_network()
    return True


def _enter_own_network() -> None:
    import fcntl

    libc, user, group = _libc(), os.geteuid(), os.getegid()
    doors = _sockets_with_a_path()
    _check(libc.unshare(NEW_USER | NEW_MOUNTS | NEW_NETWORK))
    for name, text in (("setgroups", "deny"), ("uid_map", f"{user} {user} 1"), ("gid_map", f"{group} {group} 1")):
        Path("/proc/self", name).write_text(text)
    with socket.socket() as any_socket:  # switch on this computer's own address, 127.0.0.1
        fcntl.ioctl(any_socket, SET_INTERFACE_FLAGS, struct.pack("16sh22x", b"lo", UP))
    # Other programs also listen on files, such as Docker and local databases. Close those doors too, for us only.
    _check(libc.mount(None, b"/", None, PRIVATE_AND_BELOW, None))
    for door in doors:
        libc.mount(b"/dev/null", door, None, BIND, None)  # it fails for files we can't see, which is fine


def _sockets_with_a_path() -> list[bytes]:
    listening = 0x10000
    lines = [line.split(None, 7) for line in Path("/proc/net/unix").read_bytes().splitlines()[1:]]
    return [line[7] for line in lines if len(line) == 8 and int(line[3], 16) & listening and line[7][:1] == b"/"]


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


if __name__ == "__main__":
    _only_this_port(int(sys.argv[1]))
    os.execvp(sys.argv[2], sys.argv[2:])
