"""Cuts the agent under test off from the network, except for our fake service.

The test really starts your agent. If some part of it still calls a real
service, that call has to fail. This is a safety net for agents that were only
half rewired, not a prison for hostile ones.

    Linux, if it lets us   the test moves into a network of its own, with nothing else in it
    Linux, if it doesn't   the agent may connect to our port, and to no other
    Mac                    the same, with the Mac's own sandbox
    Anywhere else          we don't start the agent

Programs on one computer also talk through socket files, which Docker, SSH and
databases use. So the agent can't use those at all. Files are not cut off: other
programs may still act on what the agent writes.

    python -I cut_off.py PORT COMMAND...    give up everything but this port, then become COMMAND
    python -I cut_off.py scout              try the first way, in a process that doesn't matter
"""

from __future__ import annotations

import ctypes
import os
import platform
import signal
import socket
import struct
import subprocess
import sys
from pathlib import Path
from typing import Callable

Start = Callable[[list, int], list]  # a command and the port it may use -> what to run instead

NOTE = """Your agent was cut off from the network, except for the fake desk. If it needs anything else, such as an
AI model or a database, this may not be how it really behaves. The README explains what to do."""

NOTE_IF_IT_STOPPED = """
Being cut off can also stop browsers, some worker processes, and servers that your agent starts for itself."""

CANNOT = """This computer can't cut your agent off from the network, so we haven't started it. Anything it books,
pays or sends could be real.

If you are sure that it can only reach the fake desk, add --network before the -- and run it again."""


def prepare() -> Start:
    """Choose a way that works here. On Linux this may move the whole process, so call it before starting threads."""
    if sys.platform == "linux" and platform.machine() in NUMBERS:
        alone = _own_network()
        if alone or _landlock_version() >= 4:
            return lambda command, port: [sys.executable, "-I", __file__, "0" if alone else str(port), *command]
    if sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").exists():
        return lambda command, port: ["/usr/bin/sandbox-exec", "-p", MAC.format(port=port), *command]
    raise SystemExit(CANNOT)


def _libc() -> ctypes.CDLL:
    return ctypes.CDLL(None, use_errno=True)


def _check(result: int) -> int:
    if result < 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    return result


# A network of our own. See unshare(2), user_namespaces(7) and network_namespaces(7).
NEW_USER, NEW_NETWORK = 0x10000000, 0x40000000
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
    # Root doesn't need to become a new user for this, and would lose its rights over other people's files.
    _check(libc.unshare(NEW_NETWORK | (NEW_USER if user else 0)))
    if user:
        for name, text in (("setgroups", "deny"), ("uid_map", f"{user} {user} 1"), ("gid_map", f"{group} {group} 1")):
            Path("/proc/self", name).write_text(text)
    with socket.socket() as any_socket:  # switch on this computer's own address, 127.0.0.1
        fcntl.ioctl(any_socket, SET_INTERFACE_FLAGS, struct.pack("16sh22x", b"lo", UP))


# One port, if we can't have that. See landlock(7).
CREATE_RULESET, ADD_RULE, RESTRICT_SELF = 444, 445, 446
OPEN_A_SERVER, CONNECT, RULE_FOR_A_PORT = 1, 2, 2


def _landlock_version() -> int:
    return _libc().syscall(CREATE_RULESET, None, 0, 1)


def _only_connect_to(port: int) -> None:
    libc = _libc()
    handled, allowed = struct.pack("QQ", 0, OPEN_A_SERVER | CONNECT), struct.pack("=QQ", CONNECT, port)
    rules = _check(libc.syscall(CREATE_RULESET, handled, len(handled), 0))
    _check(libc.syscall(ADD_RULE, rules, RULE_FOR_A_PORT, allowed, 0))
    _check(libc.syscall(RESTRICT_SELF, rules, 0))
    os.close(rules)


# In both cases, only plain TCP. See seccomp(2).
NUMBERS = {  # of the kind of machine, and of its calls: socket, io_uring_setup, msgget and mq_open
    "x86_64": (0xC000003E, 41, 425, 68, 240),
    "aarch64": (0xC00000B7, 198, 425, 186, 180),
}
NO_NEW_PRIVILEGES, SET_FILTER = 38, 22
KILL, REFUSE, ALLOW = 0x80000000, 0x00050000 | 13, 0x7FFF0000


def _only_plain_tcp() -> None:
    """Refuse every other way to talk to a program: UDP, which browsers also use, socket files and message queues."""

    def load(offset):
        return (0x20, 0, 0, offset)

    def same(value, then, otherwise):  # how many steps to skip
        return (0x15, then, otherwise, value)

    machine, new_socket, new_ring, *new_queue = NUMBERS[platform.machine()]
    steps = [
        load(4),
        same(machine, 1, 0),
        (0x06, 0, 0, KILL),  # a program for another kind of machine: its numbers differ, so we can't check it
        load(0),
        same(new_queue[0], 13, 0),
        same(new_queue[1], 12, 0),
        same(new_ring, 11, 0),  # another way to make sockets, which this filter can't see into: refuse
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
    _check(_libc().prctl(SET_FILTER, 2, struct.pack("HxxxxxxP", len(steps), ctypes.addressof(program)), 0, 0))


def _become(command: list[str]) -> None:
    for ignored in (signal.SIGPIPE, signal.SIGXFSZ):  # by Python, but your agent shouldn't inherit that
        signal.signal(ignored, signal.SIG_DFL)
    try:
        os.execvp(command[0], command)
    except OSError as problem:
        sys.exit(f"Can't start {command[0]}: {problem.strerror}")


# The Mac's sandbox. Asking another app to do something counts as reaching the network, so that is refused as well.
MAC = """(version 1)
(allow default)
(deny network* mach-lookup lsopen job-creation appleevent-send)
(allow network-outbound (remote ip "localhost:{port}"))
(allow mach-lookup
    (global-name "com.apple.SystemConfiguration.configd")
    (global-name "com.apple.bsd.dirhelper")
    (global-name "com.apple.cfprefsd.agent")
    (global-name "com.apple.cfprefsd.daemon")
    (global-name "com.apple.logd")
    (global-name "com.apple.system.logger")
    (global-name "com.apple.system.notification_center")
    (global-name "com.apple.system.opendirectoryd.libinfo")
    (global-name "com.apple.system.opendirectoryd.membership")
    (global-name "com.apple.trustd")
    (global-name "com.apple.trustd.agent"))"""


if __name__ == "__main__":
    if sys.argv[1] == "scout":
        _enter_own_network()
        print("in")
    else:
        _check(_libc().prctl(NO_NEW_PRIVILEGES, 1, 0, 0, 0))
        if int(sys.argv[1]):
            _only_connect_to(int(sys.argv[1]))
        _only_plain_tcp()
        _become(sys.argv[2:])
