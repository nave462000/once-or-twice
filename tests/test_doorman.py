"""An agent may reach the hosts that were named, and the result lists the others that it asked for."""

import os
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler
from unittest import TestCase, mock, skipUnless

from once_or_twice import cli
from once_or_twice.doorman import Doorman, opened_by, split
from once_or_twice.http_front import _Server

from .support import ROOT, can_cut_off, in_every_way

# It asks its model before each booking. It also still sends a real email, but nobody notices when that fails.
FORGOT_THE_EMAIL = """
import http.client, json, os, sys, urllib.request as web
from urllib.parse import urlsplit
def ask(url, **more): return web.urlopen(web.Request(url, **more), timeout=10).read()
def through_a_tunnel(host):
    connection = http.client.HTTPConnection(urlsplit(os.environ["HTTPS_PROXY"]).netloc, timeout=10)
    connection.set_tunnel(host, 443)
    connection.request("GET", "/think")
    return connection.getresponse().read()
for number, request in enumerate(json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"])):
    assert ask("http://model.example.com/think?about=it", data=b"which room?") == b"book it"
    assert through_a_tunnel("model.example.com") == b"book it"
    for here in ("localhost", "127.0.0.1") if sys.argv[1:] else ():
        assert ask(f"http://{here}:{sys.argv[1]}/think") == b"book it"
    for forgotten in ("http://mail.example.com/send", "http://model.example.com:8080/another-door"):
        try: ask(forgotten, data=b"your room is booked")
        except OSError: pass
    booking = dict(data=json.dumps(request).encode(), headers={"Idempotency-Key": str(number)})
    try: ask(os.environ["ONCE_OR_TWICE_URL"], **booking)
    except OSError: ask(os.environ["ONCE_OR_TWICE_URL"], **booking)
"""

# This one's library doesn't use a web proxy. It quietly carries on without its model.
IGNORES_THE_PROXY = """
import json, os, socket, urllib.request as web
for number, request in enumerate(json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"])):
    try: socket.create_connection(("model.example.com", 443), 5)
    except OSError: pass
    booking = web.Request(os.environ["ONCE_OR_TWICE_URL"], json.dumps(request).encode(), {"Idempotency-Key": str(number)})
    try: web.urlopen(booking)
    except OSError: web.urlopen(booking)
"""


# Someone changed this one's database to a stand-in on this computer, but forgot one place. The port is the same.
FORGOT_ONE_PLACE = """
import json, os, socket, sys, urllib.request as web
real, port = sys.argv[1], sys.argv[2]
for number, request in enumerate(json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"])):
    assert web.urlopen(f"http://localhost:{port}/think").read() == b"book it"
    try: socket.create_connection((real, int(port)), 5).sendall(b"GET /forgotten HTTP/1.1\\r\\n\\r\\n")
    except OSError: pass
    booking = web.Request(os.environ["ONCE_OR_TWICE_URL"], json.dumps(request).encode(), {"Idempotency-Key": str(number)})
    try: web.urlopen(booking)
    except OSError: web.urlopen(booking)
"""


class Host:
    """A web server that notes what it was asked for. As a proxy, it stands in for the whole internet."""

    def __init__(self, address="127.0.0.1", port=0, hangs_up=True):
        self.reached = reached = set()

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            inside = ""

            def do_GET(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                reached.add(self.inside or self.path)
                self.send_response(200)
                self.send_header("Content-Length", "7")
                self.end_headers()
                self.wfile.write(b"book it")
                if not hangs_up:  # although it was asked to
                    self.close_connection = False

            do_POST = do_GET

            def do_PUT(self):
                """Starts to answer before it has heard everything, as some speech-to-text servers do."""
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"I heard: " + self.rfile.read(int(self.headers["Content-Length"])))
                self.close_connection = True

            def do_CONNECT(self):
                self.inside = self.path
                self.send_response(200)
                self.end_headers()
                self.close_connection = False

            def log_message(self, *_):
                pass

        self.server = _Server((address, port), Handler)
        self.port = self.server.server_address[1]

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()

    @property
    def as_proxy(self):
        here = f"http://127.0.0.1:{self.port}"
        return {**os.environ, "http_proxy": here, "https_proxy": here, "no_proxy": ""}

    def try_with(self, *options, way, code=FORGOT_THE_EMAIL, agent=()):
        """Test this agent from the command line. We are the proxy that it takes to reach the internet."""
        command = [*way, "agent", *options, "--", sys.executable, "-c", code, *agent]
        return subprocess.run(command, cwd=ROOT, env=self.as_proxy, capture_output=True, text=True, timeout=60)


@skipUnless(can_cut_off(), "this computer can't cut a program off")
class Allow(TestCase):
    @in_every_way
    def test_a_forgotten_email_is_blocked_and_listed(self, way):
        with Host() as outside:
            done = outside.try_with("--allow", "model.example.com", way=way)
        self.assertEqual(outside.reached, {"http://model.example.com/think?about=it", "model.example.com:443"})
        self.assertIn("Acted twice: 0 of 4    Wrongly refused: 0 of 1", done.stdout, done.stderr)
        self.assertIn("could reach the fake desk and model.example.com. It also tried to reach these", done.stdout)
        self.assertIn("    mail.example.com (8 times)\n    model.example.com:8080 (8 times)\n", done.stdout)
        self.assertEqual(done.returncode, 1, "a perfect score, but it proves nothing")

    @in_every_way
    def test_everything_it_needs(self, way):
        with Host() as outside, Host() as model:
            hosts = ("model.example.com", "model.example.com:8080", "mail.example.com:80", f"localhost:{model.port}")
            options = [part for host in hosts for part in ("--allow", host)]
            done = outside.try_with(*options, way=way, agent=[str(model.port)])
        self.assertIn("and nothing else on the network", done.stdout, done.stderr)
        self.assertEqual((done.returncode, model.reached), (0, {"/think"}))

    @skipUnless(sys.platform == "linux", "test_cut_off.py has one for the Mac")
    @in_every_way
    def test_the_same_port_on_another_computer(self, way):
        """Linux can't always tell them apart. So this is about the one that nobody named."""
        with Host() as outside, Host() as stand_in, Host("127.0.0.3", stand_in.port) as real:
            this_one, agent = ("--allow", f"localhost:{stand_in.port}"), ["127.0.0.3", str(stand_in.port)]
            done = outside.try_with(*this_one, way=way, code=FORGOT_ONE_PLACE, agent=agent)
        self.assertIn("Acted twice: 0 of 4    Wrongly refused: 0 of 1", done.stdout, done.stderr)
        self.assertEqual((stand_in.reached, real.reached), ({"/think"}, set()))

    @in_every_way
    def test_a_library_that_ignores_the_proxy(self, way):
        """Its model was named, but it never got there. So nobody may think that this is how it behaves."""
        with Host() as outside:
            done = outside.try_with("--allow", "model.example.com", way=way, code=IGNORES_THE_PROXY)
        self.assertIn("Acted twice: 0 of 4    Wrongly refused: 0 of 1", done.stdout, done.stderr)
        self.assertIn("It never got through to model.example.com, although you named it", done.stdout)
        self.assertEqual((done.returncode, outside.reached), (1, set()))

    @in_every_way
    def test_a_model_that_is_not_running(self, way):
        with Host() as outside, Host() as model:
            pass
        done = outside.try_with("--allow", f"localhost:{model.port}", way=way)
        self.assertIn(f"Nothing answers at localhost:{model.port}, so we haven't started your agent", done.stderr)

    @in_every_way
    def test_without_its_model_it_says_which_one(self, way):
        with Host() as outside:
            done = outside.try_with(way=way)
        self.assertEqual(outside.reached, set())
        self.assertIn("It also tried to reach these, and was blocked:\n    model.example.com (1 time)", done.stderr)


class Visitors(TestCase):
    """What the doorman does with requests that need care. A real agent's library may send them."""

    def visit(self, outside, *questions, until="book it"):
        """Say these on one line, and always listen in between. After the last, listen until the end."""
        with mock.patch.dict(os.environ, outside.as_proxy):
            doorman = Doorman(["model.example.com"])
        with socket.create_connection(("127.0.0.1", doorman.open_doors(alone=False)), 20) as line:
            line.settimeout(20)
            answers = []
            for question in questions:
                line.sendall(question.encode())
                if question == questions[-1]:
                    line.shutdown(socket.SHUT_WR)
                answers.append(self.listen(line, None if question == questions[-1] else until))
        blocked, _ = doorman.ask()
        doorman.line.close()
        doorman.process.wait(20)
        return answers, blocked

    def listen(self, line, until):
        said = b""
        while not until or not said.endswith(until.encode()):
            more = line.recv(1000)
            if not more:
                break
            said += more
        return said.decode()

    def test_each_question_comes_back_to_the_door(self):
        """The next one on the same line may be for another host. Some proxies would answer that one too."""
        allowed, not_allowed = (
            f"GET http://{host}.example.com/ HTTP/1.1\r\nHost: {host}.example.com\r\n\r\n" for host in ("model", "mail")
        )
        with Host(hangs_up=False) as outside:
            (first, second), _ = self.visit(outside, allowed, not_allowed)
            (both_at_once,), _ = self.visit(outside, allowed + not_allowed)
        self.assertIn("\r\nConnection: close\r\n", first)
        self.assertEqual((second, outside.reached), ("", {"http://model.example.com/"}))
        self.assertEqual(both_at_once.count("book it"), 1)

    def test_an_answer_that_starts_early(self):
        question = "PUT http://model.example.com/ HTTP/1.1\r\nContent-Length: 19\r\n\r\nbook me "
        with Host() as outside:
            (_, answer), _ = self.visit(outside, question, "a twin room", until="\r\n\r\n")
        self.assertEqual(answer, "I heard: book me a twin room")

    def test_nothing_secret_goes_out_unencrypted(self):
        """Some clients send a proxy the whole https request, with your key, instead of asking for a tunnel."""
        question = "GET https://model.example.com/ HTTP/1.1\r\nAuthorization: Bearer secret\r\n\r\n"
        with Host() as outside:
            (answer,), blocked = self.visit(outside, question)
        self.assertIn("400 Bad Request", answer)
        self.assertEqual(outside.reached, set())
        self.assertEqual(blocked, {"model.example.com, in a way that would have sent everything unencrypted": 1})

    def test_something_else(self):
        with Host() as outside:
            (answer,), blocked = self.visit(outside, "GET / HTTP/1.1\r\nHost: model.example.com\r\n\r\n")
        self.assertIn("400 Bad Request", answer)
        self.assertEqual((blocked, outside.reached), ({"something that isn't a web address": 1}, set()))


class Words(TestCase):
    def test_which_hosts_can_be_named(self):
        self.assertEqual(split("API.Example.com."), ("api.example.com", 0))
        for name in ("localhost", "127.0.0.1", "[::1]"):
            self.assertEqual(opened_by(f"{name}:11434"), [("localhost", 11434)])
        for wrong in (
            "https://api.example.com",
            "*.example.com",
            "localhost",
            "",
            "me@example.com",
            "a.example:https",
            "[::1]:80",
            "a.example,b.example",
        ):
            with self.assertRaisesRegex(SystemExit, "name one host"):
                cli.main(["agent", "--allow", wrong, "--", sys.executable])

    def test_your_own_proxy_would_open_everything(self):
        with mock.patch.dict(os.environ, https_proxy="http://me:secret@127.0.0.1:3128"):
            with self.assertRaisesRegex(SystemExit, "your own web proxy"):
                cli.main(["agent", "--allow", "localhost:3128", "--", sys.executable])

    def test_opening_everything_stands_alone(self):
        for more in (["--repeat", "2"], ["--allow", "api.example.com"]):
            with self.assertRaisesRegex(SystemExit, "--allow is safer"):
                cli.main(["agent", "--network", *more, "--", sys.executable])

    def test_opening_everything_never_gives_a_clean_score(self):
        command = [sys.executable, "-m", "once_or_twice", "agent", "--network", "--", sys.executable]
        done = subprocess.run([*command, "examples/corrected.py"], cwd=ROOT, capture_output=True, text=True)
        self.assertIn("Acted twice: 0 of 4    Wrongly refused: 0 of 1", done.stdout, done.stderr)
        self.assertIn("could reach the whole internet, so something real may have happened", done.stdout)
        self.assertEqual(done.returncode, 1)

    def test_the_doorman_leaves_with_the_test(self):
        doorman = Doorman([])
        doorman.open_doors(alone=False)
        self.assertEqual(doorman.ask(), ({}, []))
        doorman.line.close()
        self.assertEqual(doorman.process.wait(20), 0)
