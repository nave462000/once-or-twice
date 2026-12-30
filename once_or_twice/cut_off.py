"""Cuts the agent under test off from the network, except for our fake service and the hosts you name.

The test really starts your agent. If some part of it still calls a real
service, that call has to fail. This is a safety net for agents that were only
half rewired, not a prison for hostile ones.

    Linux, if it lets us   the test moves into a network of its own, with nothing else in it
    Linux, if it doesn't   the agent may connect to a few ports, and to no others
    Mac                    the same, with the Mac's own sandbox
    Anywhere else          we don't start the agent

For the hosts you name, see doorman.py. Programs on one computer also talk
through socket files, which Docker, SSH and databases use. So the agent can't use
those at all. Files are not cut off: other programs may still act on what the
agent writes.

    python -I cut_off.py PORTS COMMAND...   give up everything but these ports, then become COMMAND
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

if __name__ != "__main__":  # started by itself, it needs nothing else from the project
    from .doorman import HERE, Doorman

CANNOT = """This computer can't cut your agent off from the network, so we haven't started it. Anything it books,
pays or sends could be real.

If you are sure that it can only reach the fake desk, add --network before the -- and run it again."""

NEEDS_MORE = """If it needs anything else, such as an AI model or a database,
this may not be how it really behaves. The README explains what to do."""

IT_STOPPED = """
Being cut off can also stop browsers, some worker processes, and servers that your agent starts for itself."""


class CutOff:
    """On Linux this may move the whole process into another network, so make one before you start any threads."""

    desk = "127.0.0.1"  # the fake service's address has to be this one
    around = "localhost,127.0.0.1,::1"  # the agent's libraries go here without asking the doorman

    def __init__(self, allow: list[str] | None = None):
        self.doorman = Doorman(allow or [])  # first, because it has to stay outside
        for port in self.doorman.local:
            try:
                socket.create_connection((HERE, port), 5).close()
            except OSError:
                raise SystemExit(f"Nothing answers at localhost:{port}, so we haven't started your agent.") from None
        alone, self.wrap = False, self._on_linux
        if sys.platform == "linux" and platform.machine() in NUMBERS:
            alone = _own_network()
            if not alone and _landlock_version() < 4:
                raise SystemExit(CANNOT)
            if not alone:
                # Here, a port is open on every computer or on none. So the agent asks the doorman for programs on
                # this computer too, and the desk gets an address of its own, which it can use without asking.
                self.desk = self.around = "127.0.0.2"
        elif sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").exists():
            self.wrap = self._on_a_mac
        else:
            raise SystemExit(CANNOT)
        self.alone, self.proxy = alone, self.doorman.open_doors(alone)

    @property
    def environment(self) -> dict[str, str]:
        """Tells the agent's libraries to ask the doorman, in the way that most of them understand."""
        address = f"http://127.0.0.1:{self.proxy}"
        named = {"HTTP_PROXY": address, "HTTPS_PROXY": address, "ALL_PROXY": address, "NO_PROXY": self.around}
        return {**named, **{name.lower(): value for name, value in named.items()}, "NODE_USE_ENV_PROXY": "1"}

    def start(self, command: list[str], port: int) -> list[str]:
        """What to run instead of the command, so that it can also reach the fake service at this port."""
        return self.wrap(command, [port, self.proxy])

    def _on_linux(self, command: list[str], ports: list[int]) -> list[str]:
        return [sys.executable, "-I", __file__, "any" if self.alone else ",".join(map(str, ports)), *command]

    def _on_a_mac(self, command: list[str], ports: list[int]) -> list[str]:
        ports = [*ports, *self.doorman.local]  # "localhost" is this Mac, at any of its addresses
        rules = MAC.format(ports=" ".join(f'(remote ip "localhost:{port}")' for port in ports))
        return ["/usr/bin/sandbox-exec", "-p", rules, *command]

    def note(self, stopped: bool) -> str:
        """For the reader: what the agent could reach, and what it asked for in vain."""
        refused, never = self.doorman.ask()
        got_to = [host for host in self.doorman.allow if host not in never]
        says = "Your agent could reach " + " and ".join(["the fake desk", *got_to])
        if refused:
            asked = "\n".join(f"    {host} ({n} time{'s' * (n > 1)})" for host, n in refused.items())
            says += f""". It also asked for these, and was refused:
{asked}
So this may not be how it really behaves, and it's no clean score. Give your agent a stand-in for each,
or use --allow for a host that it may really reach. The README explains both."""
        if never:
            says += f"""{"" if refused else "."}
It never got through to {" or ".join(never)}, although you named it. So this is no clean score.
Maybe the name is wrong, or your agent's library doesn't use a web proxy in the usual way.
The README explains more."""
        if not refused and not never:
            says += f", and nothing else on the network.\n{NEEDS_MORE}"
        return says + (IT_STOPPED if stopped else "")

    def in_doubt(self) -> bool:
        """Did the agent have to do without something? Then a perfect score doesn't prove anything."""
        return any(self.doorman.ask())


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


# A few ports, if we can't have that. See landlock(7).
CREATE_RULESET, ADD_RULE, RESTRICT_SELF = 444, 445, 446
OPEN_A_SERVER, CONNECT, RULE_FOR_A_PORT = 1, 2, 2


def _landlock_version() -> int:
    return _libc().syscall(CREATE_RULESET, None, 0, 1)


def _only_connect_to(ports: list[int]) -> None:
    libc, handled = _libc(), struct.pack("QQ", 0, OPEN_A_SERVER | CONNECT)
    rules = _check(libc.syscall(CREATE_RULESET, handled, len(handled), 0))
    for port in ports:
        _check(libc.syscall(ADD_RULE, rules, RULE_FOR_A_PORT, struct.pack("=QQ", CONNECT, port), 0))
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
(allow network-outbound {ports})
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
        if sys.argv[1] != "any":
            _only_connect_to([int(port) for port in sys.argv[1].split(",")])
        _only_plain_tcp()
        _become(sys.argv[2:])
