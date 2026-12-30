"""An agent that still calls a real service must not get through to it."""

import os
import platform
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from unittest import TestCase, mock, skipUnless

from once_or_twice import cut_off
from once_or_twice.http_front import serve
from once_or_twice.services.booking import BookingDesk

ROOT = Path(__file__).parent.parent
CANNOT = 77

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
def socket_file(): socket.socket(socket.AF_UNIX).connect(door)
def another_program():
    code = f"import socket; socket.create_connection(('127.0.0.1', {port}), 3)"
    subprocess.run([sys.executable, "-c", code], check=True, stderr=subprocess.DEVNULL)
for way_out in (tcp, udp, socket_file, another_program):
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
        self.seen, self.we_came = [], {}
        self.tcp, self.udp = socket.socket(), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.file = socket.socket(socket.AF_UNIX)
        for one, address in ((self.tcp, ("127.0.0.1", 0)), (self.udp, ("127.0.0.1", 0)), (self.file, self.door)):
            one.bind(address)
        self.tcp.listen()
        self.file.listen()
        self._watch("tcp", lambda: self._hear(self.tcp))
        self._watch("socket file", lambda: self._hear(self.file))
        self._watch("udp", lambda: self.udp.recv(100))
        return self

    def _hear(self, one):
        visitor, _ = one.accept()
        with visitor:
            return visitor.recv(100)

    def _watch(self, name, next_visit):
        self.we_came[name] = threading.Event()

        def forever():
            try:
                while True:
                    if next_visit() == self.OURS:
                        self.we_came[name].set()
                    else:
                        self.seen.append(name)
            except OSError:
                pass  # the test is over

        threading.Thread(target=forever, daemon=True).start()

    def visitors(self):
        """Everyone who got through so far. We knock ourselves and wait for that, so nobody before us is missed."""
        for event in self.we_came.values():
            event.clear()
        with socket.create_connection(self.tcp.getsockname()) as ours:
            ours.sendall(self.OURS)
        with socket.socket(socket.AF_UNIX) as ours:
            ours.connect(self.door)
            ours.sendall(self.OURS)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as ours:
            ours.sendto(self.OURS, self.udp.getsockname())
        for name, event in self.we_came.items():
            if not event.wait(20):
                raise AssertionError(f"our own visit over {name} got lost")
        return sorted(set(self.seen))

    def __exit__(self, *_):
        for one in (self.tcp, self.udp, self.file):
            one.close()
        self.folder.cleanup()

    @property
    def addresses(self):
        return [str(self.tcp.getsockname()[1]), str(self.udp.getsockname()[1]), self.door]

    def try_with(self, code, *options):
        """Test this agent the way anyone would, from the command line."""
        agent = [sys.executable, "-c", code, *self.addresses]
        command = [sys.executable, "-m", "once_or_twice", "agent", *options, "--", *agent]
        return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)


def possible() -> bool:
    """On GitHub's machines it has to be. Elsewhere, only a clear "this computer can't" may skip these tests."""
    if "CI" in os.environ:
        return True
    code = f"from once_or_twice import cut_off\ntry: cut_off.prepare()\nexcept SystemExit: raise SystemExit({CANNOT})"
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT).returncode != CANNOT


@skipUnless(possible(), "this computer can't cut a program off")
class CutOff(TestCase):
    def test_an_agent_that_nobody_rewired_reaches_nothing(self):
        with RealWorld() as world:
            done = world.try_with(UNTOUCHED)
            self.assertEqual(world.visitors(), [])
        self.assertIn("never asked the booking desk", done.stderr)
        self.assertIn("can't have called a real service", done.stderr)
        self.assertIn("give it a stand-in for that, or see --network in the README", done.stderr)

    def test_a_half_rewired_agent_reaches_only_the_desk(self):
        with RealWorld() as world:
            done = world.try_with(HALF_REWIRED)
            self.assertEqual(world.visitors(), [])
        self.assertIn("Acted twice: 2 of 3    Wrongly refused: 0 of 1", done.stdout, done.stderr)
        self.assertIn("The test only let it reach the fake service", done.stdout)

    def test_one_real_email_is_stopped_and_explained(self):
        with RealWorld() as world:
            done = world.try_with(ONE_REAL_EMAIL)
            self.assertEqual(world.visitors(), [])
        self.assertIn("nothing went wrong on our side", done.stderr)
        self.assertIn("give it a stand-in for that, or see --network in the README", done.stderr)
        self.assertNotIn("Acted twice", done.stdout)

    def test_with_the_network_it_gets_through(self):
        """So the two tests above really would notice."""
        with RealWorld() as world:
            done = world.try_with(UNTOUCHED, "--network")
            self.assertEqual(world.visitors(), ["tcp"])
            self.assertNotIn("can't have called a real service", done.stderr)
            world.try_with(HALF_REWIRED, "--network")
            self.assertEqual(world.visitors(), ["socket file", "tcp", "udp"])

    @skipUnless(sys.platform == "linux" and platform.machine() in cut_off.SOCKET_CALL, "only for Linux")
    def test_the_second_way_on_linux(self):
        """The command only uses it where the first way isn't allowed, so try it by itself too."""
        if cut_off._landlock_version() < 4:
            self.skipTest("this Linux is too old for it")
        desk = BookingDesk()
        with RealWorld() as world, serve(desk) as url:
            agent = [sys.executable, "-c", HALF_REWIRED, *world.addresses]
            environment = {**os.environ, "ONCE_OR_TWICE_URL": f"{url}/bookings"}
            command = [sys.executable, "-I", cut_off.__file__, url.rpartition(":")[2], *agent]
            subprocess.run(command, env=environment, check=True, timeout=30)
            self.assertEqual((world.visitors(), len(desk.saved)), ([], 1))


class CannotCutOff(TestCase):
    @skipUnless(sys.platform == "linux", "only for Linux")
    def test_a_system_that_lets_us_in_and_then_refuses_the_rest(self):
        """Ubuntu does. We must notice without getting stuck halfway, and use the second way."""
        network = os.readlink("/proc/self/ns/net")
        with mock.patch.object(cut_off.Path, "write_text", side_effect=PermissionError):
            self.assertFalse(cut_off._own_network())
        self.assertEqual(os.readlink("/proc/self/ns/net"), network)

    def test_then_the_agent_is_not_started(self):
        with mock.patch.object(cut_off.sys, "platform", "something else"):
            with self.assertRaisesRegex(SystemExit, "we haven't started it(.|\n)*add --network"):
                cut_off.prepare()
