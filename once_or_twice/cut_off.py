"""Cuts the agent under test off from the network and from your files, except for what it needs.

The test really starts your agent. If some part of it still calls a real
service, that call has to fail. And if it writes to a file that another program
acts on, such as an outbox, that has to fail as well. This is a safety net for
agents that were only half rewired, not a prison for hostile ones.

    Linux, if it lets us   the test moves into a network of its own, with nothing else in it
    Linux, if it doesn't   the agent may connect to a few ports, and to no others
    Mac                    the same, with the Mac's own sandbox
    Anywhere else          we don't start the agent

For the hosts you name, see doorman.py. Programs on one computer also talk
through socket files, which Docker, SSH and databases use. So the agent can't use
those at all. It can read every file that you can, but it can only write in the
folder where you started the test, in folders of the test's own, in caches, in /dev
and, on a Mac, in its folder for temporary files. On Linux, it can still change the
times and permissions of other files. Before version 6.2 it could also empty them,
and before 6.12 stop other programs.

    python -I cut_off.py LIMITS COMMAND...  give up everything but these ports and folders, then become COMMAND
    python -I cut_off.py scout              try the first way, in a process that doesn't matter
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import platform
import signal
import socket
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

if __name__ != "__main__":  # started by itself, it needs nothing else from the project
    from .doorman import Doorman

CANNOT = """This computer can't cut your agent off from the network, so we haven't started it. Anything it books,
pays or sends could be real.

If you are sure that it can only reach the fake desk, add --network before the -- and run it again."""

WENT_WITHOUT = """If it needed more, such as a database, it had to do without. Then this may not be how it really behaves,
and the README explains what to do."""

IT_STOPPED = """If it needs more, such as an AI model or a database, the README explains what to do.
Being cut off can also stop browsers, some worker processes, and servers that your agent starts for itself."""

MISSED = "It printed this. So something didn't work as usual, and a score may be wrong:"

WRITE = """If it has to write files in another folder, let your copy use one in here instead. Name the other one only if
nothing real can come of it: add --write FOLDER before the --."""

MACS_TEMPORARY_FOLDER = 65537  # mktemp and others always use it, see confstr(3) on a Mac


class CutOff:
    """On Linux this may move the whole process into another network, so make one before you start any threads."""

    desk = "127.0.0.1"  # the fake service's address has to be this one
    around = "localhost,127.0.0.1,::1"  # the agent's libraries go here without asking the doorman

    def __init__(self, allow: list[str] | None = None, write: list[str] | None = None):
        self.write = [os.path.realpath(folder) for folder in write or []]
        self.missed: list[str] = []  # what the agent printed when it wasn't allowed to do something or get there
        self.doorman = Doorman(allow or [])  # first, because it has to stay outside
        for port, addresses in self.doorman.local.items():
            if not addresses:
                raise SystemExit(f"Nothing answers at localhost:{port}, so we haven't started your agent.")
        alone, self.wrap, self.version = False, self._on_linux, _landlock_version()
        if sys.platform == "linux" and platform.machine() in NUMBERS:
            alone = _own_network()
            if not alone and self.version < 4:
                raise SystemExit(CANNOT)
            if not alone:
                # Here, a port is open on every computer or on none. So the agent has to ask the doorman for programs
                # on this computer too. If you named one, the desk moves, so that nobody mixes them up.
                self.desk = self.around = "127.0.0.2" if self.doorman.local else "127.0.0.1"
        elif sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").exists():
            self.wrap = self._on_a_mac
        else:
            raise SystemExit(CANNOT)
        self.alone, self.proxy = alone, self.doorman.open_doors(alone)
        self.keeps_files_apart = sys.platform == "darwin" or self.version > 0
        self.caches = _caches()

    @property
    def environment(self) -> dict[str, str]:
        """Tells the agent's libraries to ask the doorman, in the way that most of them understand."""
        address = f"http://127.0.0.1:{self.proxy}"
        named = {"HTTP_PROXY": address, "HTTPS_PROXY": address, "ALL_PROXY": address, "NO_PROXY": self.around}
        more = {"NODE_USE_ENV_PROXY": "1", "npm_config_update_notifier": "false"}  # or npm asks for its updates
        return {**named, **{name.lower(): value for name, value in named.items()}, **more}

    def start(self, command: list[str], port: int, *folders: str) -> list[str]:
        """What to run instead of the command, so that it can also reach the fake service at this port, and also write
        in these folders."""
        places = [os.getcwd(), *map(os.path.realpath, folders), *self.write, *self.caches, "/dev"]
        return self.wrap(command, [port, self.proxy], places)

    def _on_linux(self, command: list[str], ports: list[int], folders: list[str]) -> list[str]:
        limits = {"version": self.version, "ports": None if self.alone else ports, "folders": folders}
        return [sys.executable, "-I", __file__, json.dumps(limits), *command]

    def _on_a_mac(self, command: list[str], ports: list[int], folders: list[str]) -> list[str]:
        ports = [*ports, *self.doorman.local]  # "localhost" is this Mac, at any of its addresses
        folders = [*folders, os.path.realpath(os.confstr(MACS_TEMPORARY_FOLDER) or "/dev")]
        names = {f"FOLDER{number}": folder for number, folder in enumerate(folders)}
        rules = MAC.format(
            ports=" ".join(f'(remote ip "localhost:{port}")' for port in ports),
            folders=" ".join(f'(subpath (param "{name}"))' for name in names),
        )
        known = [part for name, folder in names.items() for part in ("-D", f"{name}={folder}")]
        return ["/usr/bin/sandbox-exec", *known, "-p", rules, *command]

    def note(self, no_score: bool = False) -> str:
        """For the reader: what the agent could reach, and what it asked for in vain. Without a score, also what else
        may have stopped it. With one, it got through the trial, so its errors most likely come from lost answers."""
        blocked, never = self.doorman.ask()
        got_to = [host for host in self.doorman.allow if host not in never]
        says = "Your agent could reach " + " and ".join(["the fake desk", *got_to])
        if blocked:
            asked = "\n".join(f"    {host} ({n} time{'s' * (n > 1)})" for host, n in blocked.items())
            says += f""". It also tried to reach these, and was blocked:
{asked}
So this may not be how it really behaves, and it's no clean score. Give your agent a stand-in for each,
or use --allow for a host that it may really reach. The README explains both."""
        if never:
            says += f"""{"" if blocked else "."}
It never got through to {" or ".join(never)}, although you named it. So this is no clean score.
Maybe the name is wrong, or your agent's library doesn't use a web proxy in the usual way.
The README explains more."""
        more = [self._files()]
        if not blocked and not never:
            says += ", and nothing else on the network."
            more += [] if no_score else [WENT_WITHOUT]
        if no_score:
            more.append(IT_STOPPED)
        if self.missed:
            more += [MISSED, *(f"    {line}" for line in self.missed)]
        if (self.missed or no_score) and self.keeps_files_apart:
            more.append(WRITE)
        return "\n".join([says, *more])

    def _files(self) -> str:
        if not self.keeps_files_apart:
            return "This computer can't stop it from changing files in other folders, so please check that it didn't."
        places = ", ".join(
            ["in this folder", *(f"in {folder}" for folder in self.write), "in folders of the test's own"]
        )
        says = f"It could only write files {places}, and in a few of the system's, such as caches."
        if self.version in (1, 2):
            says += "\nOn this Linux, it could still empty a file elsewhere. Linux 6.2 and later can stop that."
        if self.version == 1:
            says += "\nIt also can't move a file from one folder to another here. Linux 5.19 and later can."
        return says

    def in_doubt(self) -> bool:
        """Did the agent have to do without something? Then a perfect score doesn't prove anything."""
        return any(self.doorman.ask()) or bool(self.missed)


def _caches() -> list[str]:
    """Programs such as uv can't start without. But some systems name a shared folder as the cache, or a folder that
    holds the home folder, and that would open much more."""
    named = os.environ.get("XDG_CACHE_HOME", "")
    usual = [named if os.path.isabs(named) else "~/.cache", "~/.npm", "~/Library/Caches"]
    cache, *others = [os.path.realpath(os.path.expanduser(place)) for place in usual]
    for shared in "~", "/tmp", "/var/tmp", tempfile.gettempdir():
        if os.path.commonpath([cache, os.path.realpath(os.path.expanduser(shared))]) == cache:
            return others
    with contextlib.suppress(OSError):  # uv would, but Linux only lets us name folders that exist
        os.mkdir(cache)
    return [cache, *others]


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


# A few ports, if we can't have that. And in both cases, a few folders. See landlock(7).
CREATE_RULESET, ADD_RULE, RESTRICT_SELF = 444, 445, 446
RULE_FOR_A_FOLDER, RULE_FOR_A_PORT = 1, 2
OPEN_A_SERVER, CONNECT = 1, 2
CHANGE = 0b1111111110010  # write into a file, or make, delete or rename anything
MOVE, CUT_SHORT = 1 << 13, 1 << 14  # known since versions 2 and 3
SIGNALS = 2


def _landlock_version() -> int:
    return _libc().syscall(CREATE_RULESET, None, 0, 1) if sys.platform == "linux" else 0


def _limit(version: int, ports: list[int] | None, folders: list[str]) -> None:
    """Without ports, only the folders count, and then an older Linux may not be able to do it."""
    libc = _libc()
    if version < 1 and ports is None:
        return
    write = CHANGE | (MOVE if version >= 2 else 0) | (CUT_SHORT if version >= 3 else 0)
    limits = struct.pack("QQQ", write, 0 if ports is None else OPEN_A_SERVER | CONNECT, SIGNALS)
    handled = limits[: 8 if version < 4 else 16 if version < 6 else 24]
    rules = _check(libc.syscall(CREATE_RULESET, handled, len(handled), 0))
    for port in ports or []:
        _check(libc.syscall(ADD_RULE, rules, RULE_FOR_A_PORT, struct.pack("=QQ", CONNECT, port), 0))
    for folder in filter(os.path.isdir, folders):
        place = os.open(folder, os.O_PATH)
        _check(libc.syscall(ADD_RULE, rules, RULE_FOR_A_FOLDER, struct.pack("=Qi", write, place), 0))
        os.close(place)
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
(deny network* mach-lookup lsopen job-creation appleevent-send file-write*)
(allow network-outbound {ports})
(allow file-write* {folders})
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
        _limit(**json.loads(sys.argv[1]))
        _only_plain_tcp()
        _become(sys.argv[2:])
