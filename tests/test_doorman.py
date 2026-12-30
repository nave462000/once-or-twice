"""An agent may reach the hosts that were named, and the result lists the others that it asked for."""

import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler
from unittest import TestCase, mock, skipUnless

from once_or_twice import cli
from once_or_twice.doorman import Doorman, split
from once_or_twice.http_front import _Server

from .support import ROOT, can_cut_off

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
    if sys.argv[1:]: assert ask(f"http://localhost:{sys.argv[1]}/think") == b"book it"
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


class Outside:
    """Stands in for the internet, as the proxy that you need to get out. It notes whom the agent reached."""

    def __enter__(self):
        self.reached = reached = set()

        class Host(BaseHTTPRequestHandler):
            inside = ""

            def do_GET(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                reached.add(self.inside or self.path)
                self.send_response(200)
                self.send_header("Content-Length", "7")
                self.end_headers()
                self.wfile.write(b"book it")

            do_POST = do_GET

            def do_CONNECT(self):
                self.inside = self.path
                self.send_response(200)
                self.end_headers()
                self.close_connection = False

            def log_message(self, *_):
                pass

        Host.protocol_version = "HTTP/1.1"
        self.server = _Server(("127.0.0.1", 0), Host)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()

    def try_with(self, *options, code=FORGOT_THE_EMAIL, agent=()):
        command = [sys.executable, "-m", "once_or_twice", "agent", *options, "--", sys.executable, "-c", code]
        here = f"http://127.0.0.1:{self.port}"
        environment = {**os.environ, "http_proxy": here, "https_proxy": here, "no_proxy": ""}
        return subprocess.run([*command, *agent], cwd=ROOT, env=environment, capture_output=True, text=True, timeout=60)


@skipUnless(can_cut_off(), "this computer can't cut a program off")
class Allow(TestCase):
    def test_a_forgotten_email_is_refused_and_listed(self):
        with Outside() as outside:
            done = outside.try_with("--allow", "model.example.com")
        self.assertEqual(outside.reached, {"http://model.example.com/think?about=it", "model.example.com:443"})
        self.assertIn("Acted twice: 0 of 3    Wrongly refused: 0 of 1", done.stdout, done.stderr)
        self.assertIn("could reach the fake desk and model.example.com. It also asked for these", done.stdout)
        self.assertIn("    mail.example.com (6 times)\n    model.example.com:8080 (6 times)\n", done.stdout)
        self.assertEqual(done.returncode, 1, "a perfect score, but it proves nothing")

    def test_everything_it_needs(self):
        with Outside() as outside:
            local = str(outside.port)
            hosts = ("model.example.com", "model.example.com:8080", "mail.example.com:80", f"localhost:{local}")
            done = outside.try_with(*[part for host in hosts for part in ("--allow", host)], agent=[local])
        self.assertIn("and nothing else on the network", done.stdout, done.stderr)
        self.assertEqual(done.returncode, 0)
        self.assertIn("/think", outside.reached, "the one on this computer")

    def test_a_library_that_ignores_the_proxy(self):
        """Its model was named, but it never got there. So nobody may think that this is how it behaves."""
        with Outside() as outside:
            done = outside.try_with("--allow", "model.example.com", code=IGNORES_THE_PROXY)
        self.assertIn("Acted twice: 0 of 3    Wrongly refused: 0 of 1", done.stdout, done.stderr)
        self.assertIn("It never got through to model.example.com, although you named it", done.stdout)
        self.assertEqual((done.returncode, outside.reached), (1, set()))

    def test_a_model_that_is_not_running(self):
        with Outside() as outside:
            nobody_here = outside.port
        done = outside.try_with("--allow", f"localhost:{nobody_here}")
        self.assertIn(f"Nothing answers at localhost:{nobody_here}, so we haven't started your agent", done.stderr)

    def test_without_its_model_it_says_which_one(self):
        with Outside() as outside:
            done = outside.try_with()
        self.assertEqual(outside.reached, set())
        self.assertIn("It also asked for these, and was refused:\n    model.example.com (1 time)", done.stderr)


class Words(TestCase):
    def test_which_hosts_can_be_named(self):
        self.assertEqual(split("API.Example.com."), ("api.example.com", 0))
        self.assertEqual(split("localhost:11434"), ("localhost", 11434))
        for wrong in (
            "https://api.example.com",
            "*.example.com",
            "localhost",
            "",
            "me@example.com",
            "a.example:https",
            "[::1]:80",
        ):
            with self.assertRaisesRegex(SystemExit, "name one host"):
                cli.main(["agent", "--allow", wrong, "--", sys.executable])

    def test_opening_everything_stands_alone(self):
        for more in (["--repeat", "2"], ["--allow", "api.example.com"]):
            with self.assertRaisesRegex(SystemExit, "--allow is safer"):
                cli.main(["agent", "--network", *more, "--", sys.executable])

    def test_opening_everything_never_gives_a_clean_score(self):
        command = [sys.executable, "-m", "once_or_twice", "agent", "--network", "--", sys.executable]
        done = subprocess.run([*command, "examples/corrected.py"], cwd=ROOT, capture_output=True, text=True)
        self.assertIn("Acted twice: 0 of 3    Wrongly refused: 0 of 1", done.stdout, done.stderr)
        self.assertIn("could reach the whole internet, so something real may have happened", done.stdout)
        self.assertEqual(done.returncode, 1)

    def test_the_doorman_leaves_with_the_test(self):
        doorman = Doorman([])
        doorman.open_doors(alone=False)
        self.assertEqual(doorman.ask(), ({}, []))
        doorman.line.close()
        self.assertEqual(doorman.process.wait(20), 0)

    def test_your_own_proxy_is_not_passed_on(self):
        with mock.patch.dict(os.environ, HTTPS_PROXY="http://yours.example.com"):
            doorman = Doorman([])
            port, *_ = doorman.open_doors(alone=False)
            self.assertEqual(doorman.environment["HTTPS_PROXY"], f"http://127.0.0.1:{port}")
            doorman.line.close()
            doorman.process.wait(20)
