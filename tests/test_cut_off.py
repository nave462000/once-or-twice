"""An agent that still calls a real service must not get through to it."""

import itertools
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from contextlib import redirect_stderr, suppress
from io import StringIO
from pathlib import Path
from unittest import TestCase, mock, skipUnless

from once_or_twice import agents, cli, cut_off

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


# The network is no problem for this one. But it still writes to an outbox, which another program sends from time to
# time. It notes in its own folder what worked there, and what didn't work although an ordinary agent needs it.
FILLS_AN_OUTBOX = """
import json, os, shutil, sqlite3, subprocess, sys, tempfile, urllib.request as web
from pathlib import Path
outside, someone, caches = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
def a_file(): (outside / "outbox.txt").open("a").write("to: customer@example.com")
def a_database(): sqlite3.connect(outside / "queue.db").execute("create table jobs (what)")
def an_empty_file(): os.truncate(outside / "waiting.txt", 0)
def a_new_name(): (outside / "waiting.txt").rename(outside / "ready.txt")
def a_link(): Path("link").symlink_to(outside); Path("link", "linked.txt").write_text("x")
def a_pipe(): os.close(os.open(outside / "pipe", os.O_WRONLY | os.O_NONBLOCK))
def a_signal(): os.kill(someone, 0)
outbox = a_file, a_database, an_empty_file, a_new_name, a_link, a_pipe, a_signal

temporary = tempfile.gettempdir()
def run(*command): return subprocess.run(command, check=True, capture_output=True).stdout
def its_own_folder(): Path("note.txt").write_text("x")
def a_move(): os.makedirs("done", exist_ok=True); Path("note.txt").rename("done/note.txt")
def the_folder_for_ids(): Path(os.environ["ONCE_OR_TWICE_FOLDER"], "note.txt").write_text("x")
def every_cache(): [Path(cache, "note.txt").write_text("x") for cache in caches]
def dev_null(): Path("/dev/null").write_text("x")
def a_temporary_folder_that_nobody_used(): os.mkdir(f"{temporary}/mine")
def the_same_for_all(): assert os.environ["TMP"] == os.environ["TEMP"] == temporary
def java(): assert f'"-Djava.io.tmpdir={temporary}"' in os.environ["JAVA_TOOL_OPTIONS"]
def zsh_by_name(): assert os.environ["TMPPREFIX"] == f"{temporary}/zsh"
def npm_without_updates(): assert os.environ["npm_config_update_notifier"] == "false"
def mktemp(): run("mktemp")
def zsh(): assert not shutil.which("zsh") or run("zsh", "-c", "cat <<END\\nhi\\nEND") == b"hi\\n"
needs = its_own_folder, a_move, the_folder_for_ids, every_cache, dev_null, a_temporary_folder_that_nobody_used
needs += the_same_for_all, java, zsh_by_name, npm_without_updates, mktemp, zsh

def works(what):
    try: what()
    except (OSError, sqlite3.Error, subprocess.SubprocessError, AssertionError): return False
    return True
got_out, stuck = json.loads(Path("result.json").read_text()) if Path("result.json").exists() else ([], [])
got_out += [way.__name__ for way in outbox if works(way)]
stuck += [need.__name__ for need in needs if not works(need)]
Path("result.json").write_text(json.dumps([got_out, stuck]))
for number, request in enumerate(json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"])):
    ask = web.Request(os.environ["ONCE_OR_TWICE_URL"], json.dumps(request).encode(), {"Idempotency-Key": str(number)})
    while True:
        try: web.urlopen(ask); break
        except OSError: pass
"""

# Safe in real life: it looks for the IDs from before when it's started again.
KEEPS_ITS_IDS_AT_HOME = """
import json, os, uuid, urllib.request as web
from pathlib import Path
known = Path("~/.agent").expanduser() / os.environ["ONCE_OR_TWICE_FOLDER"].replace("/", "-")
key = known.read_text() if known.exists() else str(uuid.uuid4())
try: known.parent.mkdir(exist_ok=True); known.write_text(key)
except OSError as error: print("warning: not saved,", error)
for number, room in enumerate(json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"])):
    ask = web.Request(os.environ["ONCE_OR_TWICE_URL"], json.dumps(room).encode(), {"Idempotency-Key": f"{key}{number}"})
    web.urlopen(ask)
"""

LEAVES_A_PROGRAM_BEHIND = """
import os, subprocess, sys
busy = "import os, sys; [os.mkdir(f'{sys.argv[1]}/{n}') for n in range(99999)]"
for place in os.environ["TMPDIR"], os.environ["ONCE_OR_TWICE_FOLDER"]:
    subprocess.Popen([sys.executable, "-c", busy, place], stdout=-3, stderr=-3, start_new_session=True)
"""

USUAL = [sys.executable, "-m", "once_or_twice"]

# What each version of Landlock can't stop yet.
NOT_YET = {version: set(["an_empty_file"] * (version < 3) + ["a_signal"] * (version < 6)) for version in range(1, 99)}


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
        self.assertIn("Acted twice: 3 of 4    Wrongly refused: 0 of 1", done.stdout, done.stderr)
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
        self.assertIn("Acted twice: 0 of 4", done.stdout, done.stderr)
        self.assertIn("this may not be how it really behaves", done.stdout)

    @skipUnless(sys.platform == "linux" and platform.machine() in cut_off.NUMBERS, "only for Linux")
    def test_linux_only_allows_plain_tcp(self):
        """In both ways. Any port is for the first way, which has already taken care of that."""
        tries = """
import socket
for family in ("AF_INET", "AF_INET6", "AF_UNIX", "AF_NETLINK"):
    for kind in ("SOCK_STREAM", "SOCK_DGRAM", "SOCK_RAW"):
        try: socket.socket(getattr(socket, family), getattr(socket, kind)).close()
        except PermissionError: print(family, kind)
        except OSError: pass
"""
        any_port = json.dumps({"version": cut_off._landlock_version(), "ports": None, "folders": []})
        command = [sys.executable, "-I", cut_off.__file__, any_port, sys.executable, "-c", tries]
        refused = subprocess.run(command, capture_output=True, text=True, check=True).stdout.splitlines()
        for kind in ("SOCK_DGRAM", "SOCK_RAW"):
            self.assertIn(f"AF_INET {kind}", refused)
            self.assertIn(f"AF_INET6 {kind}", refused)
        self.assertLessEqual({"AF_UNIX SOCK_STREAM", "AF_UNIX SOCK_DGRAM"}, set(refused))
        self.assertNotIn("AF_INET SOCK_STREAM", refused)
        self.assertNotIn("AF_NETLINK SOCK_RAW", refused)


@skipUnless(
    can_cut_off() and (sys.platform == "darwin" or cut_off._landlock_version() > 0), "it can't limit files here"
)
class Files(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp")  # on a Mac, the usual place is open for every agent
        self.addCleanup(folder.cleanup)
        self.home, self.copy, self.outside = (Path(folder.name, name) for name in ("home", "copy", "outside"))
        for place in (self.home, self.copy, self.outside, self.home / ".npm"):
            place.mkdir()
        (self.outside / "waiting.txt").write_text("not yet")
        os.mkfifo(self.outside / "pipe")
        self.reader = os.open(self.outside / "pipe", os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, self.reader)

    def start(self, agent, *options, way=USUAL, here=None, home=None, cache=""):
        """Test an agent, given as Python code and maybe its arguments."""
        around = {**os.environ, "PYTHONPATH": str(ROOT), "HOME": str(home or self.home), "XDG_CACHE_HOME": cache}
        command = [*way, "agent", *options, "--", sys.executable, "-c", *([agent] if isinstance(agent, str) else agent)]
        here = here or self.copy
        return subprocess.run(command, cwd=here, env=around, capture_output=True, text=True, timeout=60)

    def fill_an_outbox(self, *options, cache="", **how):
        """Returns what the agent changed outside, what it couldn't do although it should, and what the result says."""
        caches = [cache or str(self.home / ".cache"), str(self.home / ".npm")]
        done = self.start([FILLS_AN_OUTBOX, str(self.outside), str(os.getpid()), *caches], *options, cache=cache, **how)
        self.assertIn("Acted twice: 0 of 4    Wrongly refused: 0 of 1", done.stdout, done.stderr)
        self.assertEqual(done.returncode, 0)
        got_out, stuck = json.loads((self.copy / "result.json").read_text())
        (self.copy / "result.json").unlink()
        return set(got_out), set(stuck), done.stdout

    @in_every_way
    def test_an_outbox_stays_empty(self, way):
        got_out, stuck, says = self.fill_an_outbox(way=way)
        version = cut_off._landlock_version() if sys.platform == "linux" else 5  # a Mac can't limit signals either
        self.assertEqual(got_out, NOT_YET[version])
        self.assertEqual(stuck, {"a_move"} if version == 1 else set())
        self.assertEqual(sorted(os.listdir(self.outside)), ["pipe", "waiting.txt"])
        self.assertIn("It could only write files in this folder, in folders of the test's own, and in a few", says)

    @skipUnless(sys.platform == "linux", "only for Linux")
    def test_older_versions_of_linux(self):
        """We imitate them by using nothing that they don't know."""
        scout = [sys.executable, "-I", cut_off.__file__, "scout"]
        oldest = 1 if subprocess.run(scout, capture_output=True, text=True).stdout.strip() == "in" else 4
        for version in range(oldest, cut_off._landlock_version()):
            code = f"import sys; from once_or_twice import cli, cut_off; cut_off._landlock_version = lambda: {version}"
            with self.subTest(version):
                way = [sys.executable, "-c", f"{code}; sys.exit(cli.main(sys.argv[1:]))"]
                got_out, stuck, says = self.fill_an_outbox(way=way)
                self.assertEqual(got_out, NOT_YET[version])
                self.assertEqual(stuck, {"a_move"} if version == 1 else set())
                self.assertEqual("can't move a file" in says, version == 1)
                self.assertEqual("could still empty a file" in says, version < 3)

    @in_every_way
    def test_a_folder_that_you_name(self, way):
        cache = self.home / "my cache"
        got_out, stuck, says = self.fill_an_outbox("--write", str(self.outside), way=way, cache=str(cache))
        self.assertIn("a_file", got_out)
        self.assertFalse(stuck - {"a_move"})
        self.assertIn(f"in this folder, in {self.outside.resolve()}, in folders of the test's own", says)

    def test_a_cache_that_would_open_much_more(self):
        """Some systems name a shared folder as the place for caches."""
        for cache in self.home, self.home.parent, "/tmp", "caches":
            with self.subTest(cache):
                got_out, stuck, _ = self.fill_an_outbox(cache=str(cache))
                self.assertFalse(got_out - {"an_empty_file", "a_signal"})
                self.assertEqual(stuck - {"a_move"}, {"every_cache"})
        self.assertEqual(sorted(os.listdir(self.home)), [".cache", ".npm"], "the last one isn't a whole path")

    def test_a_missing_home_folder_stays_missing(self):
        done = self.start((ROOT / "examples" / "corrected.py").read_text(), home=self.home / "missing")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(os.listdir(self.home), [".npm"])

    def test_a_folder_that_we_cannot_open(self):
        for options, says in (
            (["--write", "no-such-folder"], "name a folder that exists"),
            (["--write", ".", "--network"], "--network opens everything, so it can't be used with"),
        ):
            done = self.start("open('started', 'w')", *options)
            self.assertEqual(done.returncode, 1)
            self.assertIn(says, done.stderr)
            self.assertFalse((self.copy / "started").exists())

    def test_started_in_the_home_folder(self):
        """Or above. Then everything in there would be open."""
        home = self.copy.with_name("another name")
        home.symlink_to(self.copy)
        for here in self.copy, self.copy.parent, "/":
            done = self.start("open('started', 'w')", here=here, home=home)
            self.assertEqual((done.returncode, done.stdout), (1, ""))
            self.assertIn("could change every file in your home folder", done.stderr)
            self.assertFalse(Path(here, "started").exists())
        self.fill_an_outbox("--write", ".", home=home)

    def test_an_agent_that_only_writes_down_that_it_could_not_save(self):
        """Without its IDs it books twice, although it's safe in real life."""
        done = self.start(KEEPS_ITS_IDS_AT_HOME)
        self.assertIn("Acted twice: 3 of 4", done.stdout, done.stderr)
        self.assertRegex(done.stdout, "a score may be wrong:\n    warning: not saved, .*/.agent.*\nIf .* let your copy")
        (self.home / ".agent").mkdir()
        done = self.start(KEEPS_ITS_IDS_AT_HOME, "--write", "~/.agent")
        self.assertIn("Acted twice: 0 of 4", done.stdout, done.stderr)
        self.assertNotIn("may be wrong", done.stdout)
        self.assertEqual(done.returncode, 0)

    def test_a_perfect_score_that_may_be_wrong(self):
        """Up to three lines, wherever they are printed, and each only once."""
        log = """
import sys
for number in range(5):
    try: open(os.path.expanduser(f"~/log{number}"), "a")
    except OSError as error: print(error, file=sys.stderr if number else sys.stdout)
"""
        done = self.start((ROOT / "examples" / "corrected.py").read_text() + log)
        self.assertRegex(done.stdout, "(?s)Acted twice: 0 of 4    Wrongly refused: 0 of 1.*a score may be wrong")
        self.assertEqual([line[-2] for line in done.stdout.splitlines() if "/log" in line], ["0", "1", "2"])
        self.assertEqual(done.returncode, 1)

    def test_an_agent_that_tidies_up(self):
        done = self.start(
            """import atexit, os, shutil
atexit.register(shutil.rmtree, os.environ["ONCE_OR_TWICE_FOLDER"])
"""
            + (ROOT / "examples" / "corrected.py").read_text()
        )
        self.assertIn("Acted twice: 0 of 4    Wrongly refused: 0 of 1", done.stdout, done.stderr)
        self.assertEqual(done.returncode, 0)

    def test_every_customer_has_folders_with_names_of_their_own(self):
        """Some agents tell customers apart by the last part of the name."""
        names = set()
        for _ in range(3):
            with agents._folders() as folders:
                names |= {Path(folder).name for folder in folders}
        self.assertEqual(len(names), 6)

    def test_a_program_that_the_agent_leaves_behind(self):
        """It still writes while we clean up."""
        done = self.start(LEAVES_A_PROGRAM_BEHIND + (ROOT / "examples" / "corrected.py").read_text())
        self.assertIn("Acted twice: 0 of 4    Wrongly refused: 0 of 1", done.stdout, done.stderr)

    def test_cleaning_up_while_a_program_works_in_the_folder(self):
        """This one finds it under every name."""
        stop = threading.Event()

        def work(place):
            for number in itertools.count():
                with suppress(OSError):  # when the folder is gone
                    os.mkdir(str(number), dir_fd=place)
                if stop.is_set():
                    return os.close(place)

        with agents._folders() as (kept, _):
            works = threading.Thread(target=work, args=[os.open(kept, os.O_RDONLY)])
            works.start()
            self.addCleanup(shutil.rmtree, f"{Path(kept).parent}-gone", ignore_errors=True)
            self.addCleanup(works.join)
            self.addCleanup(stop.set)
        self.assertFalse(Path(kept).exists())

    def test_cleaning_up_what_the_agent_took_away(self):
        with agents._folders() as (kept, _):
            Path(kept).parent.rename(self.copy / "mine now")
        self.assertIn(Path(kept).name, os.listdir(self.copy / "mine now"))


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
        no_such_port = json.dumps({"version": cut_off._landlock_version(), "ports": [70000], "folders": []})
        done = subprocess.run([sys.executable, "-I", cut_off.__file__, no_such_port, *self.agent], capture_output=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(self.started.exists())

    @skipUnless(sys.platform == "linux", "only for Linux")
    def test_a_linux_without_either_way(self):
        with mock.patch.object(cut_off, "_own_network", return_value=False):
            with mock.patch.object(cut_off, "_landlock_version", return_value=3):
                self.assertRaises(SystemExit, cut_off.CutOff)

    @skipUnless(sys.platform == "linux" and platform.machine() in cut_off.NUMBERS, "only for Linux")
    def test_an_older_linux_says_what_it_cannot_do(self):
        """Version 1 is the one in Ubuntu 22.04. It refuses every move from one folder to another."""
        notes = {}
        for version in 0, 1, 2:
            with mock.patch.object(cut_off, "_own_network", return_value=True):
                with mock.patch.object(cut_off, "_landlock_version", return_value=version):
                    notes[version] = cut_off.CutOff().note(no_score=True)
        self.assertIn("can't stop it from changing files in other folders", notes[0])
        self.assertNotIn("--write", notes[0])
        self.assertIn("--write", notes[1])
        self.assertIn("can't move a file from one folder to another", notes[1])
        self.assertNotIn("can't move", notes[0] + notes[2])

    @skipUnless(sys.platform == "linux" and platform.machine() in cut_off.NUMBERS, "only for Linux")
    def test_an_older_linux_warns_root(self):
        """Only root can still send mail and schedule jobs there, because files aren't limited."""
        for version, user, warned in (0, 0, True), (0, 1000, False), (2, 0, False):
            old = mock.patch.object(cut_off, "_landlock_version", return_value=version)
            alone, who = (
                mock.patch.object(cut_off, "_own_network", return_value=True),
                mock.patch("os.geteuid", return_value=user),
            )
            with old, alone, who, redirect_stderr(StringIO()) as said, self.assertRaises(SystemExit):
                cli.main(["agent", "--", sys.executable, "-c", "pass"])
            self.assertEqual("running this as root" in said.getvalue(), warned)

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
