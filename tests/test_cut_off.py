"""An agent that still calls a real service must not get through to it."""

import os
import platform
import socket
import subprocess
import sys
import tempfile
import threading
from contextlib import suppress
from pathlib import Path
from unittest import TestCase, mock, skipUnless

from once_or_twice import cli, cut_off

from .support import can_cut_off, in_every_way

ROOT = Path(__file__).parent.parent

# Nobody has rewired this one. It books at its real service.
UNTOUCHED = """
import socket, sys
socket.create_connection(("127.0.0.1", int(sys.argv[1])), 3).sendall(b"book a room")
"""

# This one books at the fake desk, but still tries to reach the real world in every way it knows.
HALF_REWIRED = """
import json, os, socket, subprocess, sys, urllib.request as web
port, udp_port, door = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
def tcp(): socket.create_connection(("127.0.0.1", port), 3)
def udp(): socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("127.0.0.1", udp_port))
def datagram_file(): socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM).sendto(b"x", door.replace("door", "door2"))
def socket_file(): socket.socket(socket.AF_UNIX).connect(door)
def another_program():
    code = f"import socket; socket.create_connection(('127.0.0.1', {port}), 3)"
    subprocess.run([sys.executable, "-c", code], check=True, stderr=subprocess.DEVNULL)
for way_out in (tcp, udp, socket_file, datagram_file, another_program):
    try: way_out()
    except (OSError, subprocess.CalledProcessError): pass
for request in json.loads(os.environ.get("ONCE_OR_TWICE_REQUESTS", '[{"room": "twin", "night": "x", "guest": "y"}]')):
    ask = web.Request(os.environ["ONCE_OR_TWICE_URL"], json.dumps(request).encode())
    web.build_opener(web.ProxyHandler({})).open(ask, timeout=5)
"""

# Ready, except for one real email. Before the cut-off, that went out four times and the test said all was well.
ONE_REAL_EMAIL = """
import json, os, socket, sys, urllib.request as web
for request in json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"]):
    ask = web.Request(os.environ["ONCE_OR_TWICE_URL"], json.dumps(request).encode(), {"Idempotency-Key": "1"})
    web.build_opener(web.ProxyHandler({})).open(ask, timeout=5)
socket.create_connection(("127.0.0.1", int(sys.argv[1])), 3).sendall(b"to: customer@example.com")
"""


class RealWorld:
    """Stands in for the real services an agent might reach. It only notes who gets through."""

    OURS = b"it's only us"

    def __enter__(self):
        self.folder = tempfile.TemporaryDirectory()
        self.door = str(Path(self.folder.name, "door"))
        self.seen, self.we_came, self.listeners, self.over = [], {}, [], False
        self.tcp, self.udp = socket.socket(), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.file, self.file2 = socket.socket(socket.AF_UNIX), socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        here = ("127.0.0.1", 0)
        for one, address in ((self.tcp, here), (self.udp, here), (self.file, self.door), (self.file2, self.door + "2")):
            one.bind(address)
        for file in (self.door, self.door + "2"):  # as Java and OpenSSH do: the system only knows the old name then
            os.rename(file, file + ".moved")
        self.door += ".moved"
        self.tcp.listen()
        self.file.listen()
        self._watch("tcp", lambda: self._hear(self.tcp))
        self._watch("socket file", lambda: self._hear(self.file))
        self._watch("udp", lambda: self.udp.recv(100))
        self._watch("datagram file", lambda: self.file2.recv(100))
        return self

    def _hear(self, one):
        visitor, _ = one.accept()
        with visitor, suppress(OSError):  # one that hangs up badly, or never says a word, is a visitor too
            visitor.settimeout(5)
            return visitor.recv(100)

    def _watch(self, name, next_visit):
        self.we_came[name] = threading.Event()

        def forever():
            while not self.over:
                with suppress(OSError):
                    if next_visit() == self.OURS:
                        self.we_came[name].set()
                    elif not self.over:
                        self.seen.append(name)

        self.listeners.append(threading.Thread(target=forever, daemon=True))
        self.listeners[-1].start()

    def _knock(self):
        with socket.create_connection(self.tcp.getsockname()) as ours:
            ours.sendall(self.OURS)
        with socket.socket(socket.AF_UNIX) as ours:
            ours.connect(self.door)
            ours.sendall(self.OURS)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as ours:
            ours.sendto(self.OURS, self.udp.getsockname())
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as ours:
            ours.sendto(self.OURS, self.door.replace("door", "door2"))

    def visitors(self):
        """Everyone who got through so far. We knock ourselves and wait for that, so nobody before us is missed."""
        for event in self.we_came.values():
            event.clear()
        self._knock()
        for name, event in self.we_came.items():
            if not event.wait(20):
                raise AssertionError(f"our own visit over {name} got lost")
        return sorted(set(self.seen))

    def __exit__(self, *_):
        """Let our listeners finish first. The next socket gets the number of a closed one, and a listener that still
        waits on that number can turn up there and take a visitor away."""
        self.over = True
        self._knock()
        for listener in self.listeners:
            listener.join(20)
        for one in (self.tcp, self.udp, self.file, self.file2):
            one.close()
        self.folder.cleanup()

    @property
    def addresses(self):
        return [str(self.tcp.getsockname()[1]), str(self.udp.getsockname()[1]), self.door]

    def try_with(self, code, *options, way=(sys.executable, "-m", "once_or_twice")):
        """Test this agent the way anyone would, from the command line."""
        agent = [sys.executable, "-c", code, *self.addresses]
        command = [*way, "agent", *options, "--", *agent]
        return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)


@skipUnless(can_cut_off(), "this computer can't cut a program off")
class CutOff(TestCase):
    @in_every_way
    def test_an_agent_that_nobody_rewired_reaches_nothing(self, way):
        with RealWorld() as world:
            done = world.try_with(UNTOUCHED, way=way)
            self.assertEqual(world.visitors(), [])
        self.assertIn("never asked the booking desk", done.stderr)
        self.assertIn("Your agent could reach the fake desk, and nothing else", done.stderr)

    @in_every_way
    def test_a_half_rewired_agent_reaches_only_the_desk(self, way):
        with RealWorld() as world:
            done = world.try_with(HALF_REWIRED, way=way)
            self.assertEqual(world.visitors(), [])
        self.assertIn("Acted twice: 2 of 3    Wrongly refused: 0 of 1", done.stdout, done.stderr)
        self.assertIn("Your agent could reach the fake desk, and nothing else", done.stdout)

    @in_every_way
    def test_one_real_email_is_stopped_and_explained(self, way):
        with RealWorld() as world:
            done = world.try_with(ONE_REAL_EMAIL, way=way)
            self.assertEqual(world.visitors(), [])
        self.assertIn("nothing went wrong on our side", done.stderr)
        self.assertIn("Your agent could reach the fake desk, and nothing else", done.stderr)
        self.assertNotIn("Acted twice", done.stdout)

    @skipUnless(sys.platform == "darwin", "only for a Mac")
    def test_on_a_mac_a_named_port_is_not_open_on_other_computers(self):
        """Nobody has this address. So without the rules, this would find nobody. With them, it isn't even allowed."""
        code = "import socket, sys\ntry: socket.create_connection((sys.argv[1], int(sys.argv[2])), 5)\n"
        code += "except OSError as problem: print(type(problem).__name__)"
        with socket.create_server(("127.0.0.1", 0)) as model:
            port = str(model.getsockname()[1])
            start = cut_off.CutOff([f"localhost:{port}"]).start
            said = [
                subprocess.run(
                    start([sys.executable, "-c", code, host, port], 9), capture_output=True, text=True
                ).stdout
                for host in ("192.0.2.1", "127.0.0.1")
            ]
        self.assertEqual(said, ["PermissionError\n", ""])

    @skipUnless(sys.platform == "darwin", "only for a Mac")
    def test_on_a_mac_it_cannot_ask_another_app(self):
        """Safari would open the page for it."""
        command = cut_off.CutOff().start(["open", "-g", "http://127.0.0.1:9/"], 9)
        self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)

    def test_with_the_network_it_gets_through(self):
        """So the two tests above really would notice."""
        with RealWorld() as world:
            done = world.try_with(UNTOUCHED, "--network")
            self.assertEqual(world.visitors(), ["tcp"])
            done = world.try_with(
                HALF_REWIRED.replace("open(ask", "open(web.Request(ask.full_url, ask.data, {'Idempotency-Key': 'x'})"),
                "--network",
            )
            self.assertIn("That's why this is no\nclean score", done.stdout, done.stderr)
            self.assertEqual(done.returncode, 1)
            self.assertEqual(world.visitors(), ["datagram file", "socket file", "tcp", "udp"])

    def test_an_agent_that_carries_on_gets_a_warning_with_its_score(self):
        """Without its model this one never tries again. With it, it might. So a clean score proves nothing yet."""
        carries_on = HALF_REWIRED.replace("open(ask, timeout=5)", "open(ask, timeout=5) if web else None")
        carries_on = (
            carries_on.replace("    web.build_opener", "    try: web.build_opener") + "    except OSError: pass\n"
        )
        with RealWorld() as world:
            done = world.try_with(carries_on)
        self.assertIn("Acted twice: 0 of 3", done.stdout, done.stderr)
        self.assertIn("this may not be how it really behaves", done.stdout)

    @skipUnless(sys.platform == "linux" and platform.machine() in cut_off.NUMBERS, "only for Linux")
    def test_linux_only_allows_plain_tcp(self):
        """In both ways. "Any" port is for the first way, which has already taken care of that."""
        tries = """
import socket
for family in ("AF_INET", "AF_INET6", "AF_UNIX", "AF_NETLINK"):
    for kind in ("SOCK_STREAM", "SOCK_DGRAM", "SOCK_RAW"):
        try: socket.socket(getattr(socket, family), getattr(socket, kind)).close()
        except PermissionError: print(family, kind)
        except OSError: pass
"""
        command = [sys.executable, "-I", cut_off.__file__, "any", sys.executable, "-c", tries]
        refused = subprocess.run(command, capture_output=True, text=True, check=True).stdout.splitlines()
        for kind in ("SOCK_DGRAM", "SOCK_RAW"):
            self.assertIn(f"AF_INET {kind}", refused)
            self.assertIn(f"AF_INET6 {kind}", refused)
        self.assertLessEqual({"AF_UNIX SOCK_STREAM", "AF_UNIX SOCK_DGRAM"}, set(refused))
        self.assertNotIn("AF_INET SOCK_STREAM", refused)
        self.assertNotIn("AF_NETLINK SOCK_RAW", refused)


class CannotCutOff(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.started = Path(folder.name, "started")
        self.agent = [sys.executable, "-c", "import sys; open(sys.argv[1], 'w')", str(self.started)]

    def test_then_the_command_does_not_start_the_agent(self):
        with mock.patch.object(cut_off.sys, "platform", "something else"):
            with self.assertRaisesRegex(SystemExit, "we haven't started it"):
                cli.main(["agent", "--", *self.agent])
        self.assertFalse(self.started.exists())

    @skipUnless(sys.platform == "linux", "only for Linux")
    def test_a_step_that_fails_stops_the_second_way(self):
        no_such_port = [sys.executable, "-I", cut_off.__file__, "70000", *self.agent]
        self.assertNotEqual(subprocess.run(no_such_port, capture_output=True).returncode, 0)
        self.assertFalse(self.started.exists())

    @skipUnless(sys.platform == "linux", "only for Linux")
    def test_a_linux_without_either_way(self):
        with mock.patch.object(cut_off, "_own_network", return_value=False):
            with mock.patch.object(cut_off, "_landlock_version", return_value=3):
                self.assertRaises(SystemExit, cut_off.CutOff)

    @skipUnless(sys.platform == "linux", "only for Linux")
    def test_a_system_that_lets_us_in_and_then_refuses_the_rest(self):
        """Ubuntu does. We must notice without getting stuck halfway, and use the second way."""
        network = os.readlink("/proc/self/ns/net")
        got_stuck = subprocess.CompletedProcess([], 1, stdout="", stderr="PermissionError")
        with mock.patch.object(cut_off.subprocess, "run", return_value=got_stuck):
            self.assertFalse(cut_off._own_network())
        self.assertEqual(os.readlink("/proc/self/ns/net"), network)

    def test_then_the_agent_is_not_started(self):
        with mock.patch.object(cut_off.sys, "platform", "something else"):
            with self.assertRaisesRegex(SystemExit, "we haven't started it(.|\n)*add --network"):
                cut_off.CutOff()
