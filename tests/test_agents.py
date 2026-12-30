"""Testing someone's own agent."""

import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest import TestCase, mock

from once_or_twice import agents, check_agent
from once_or_twice.agents import CASES, TRIAL, _environment, check_command
from once_or_twice.clients import books_twice, corrected
from once_or_twice.services.booking import BookingDesk

HERE = Path(__file__).parent
EXAMPLES = HERE.parent / "examples"

# An agent that stops when it hears nothing. Whoever runs it starts it again,
# and it does the whole step again. That is LangGraph issue 9185 in short.
CRASHES = """
import json, os
from urllib.request import Request, urlopen
for request in json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"]):
    urlopen(Request(os.environ["ONCE_OR_TWICE_URL"], json.dumps(request).encode()))
"""

# An agent that uses the MCP server it is given.
SPEAKS_MCP = """
import json, os, subprocess
server = subprocess.Popen(json.loads(os.environ["ONCE_OR_TWICE_MCP"]), stdin=-1, stdout=-1, text=True)
def ask(number, method, **params):
    server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": params}) + "\\n")
    server.stdin.flush()
    return json.loads(server.stdout.readline())["result"]
ask(0, "initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "test", "version": "1"})
for number, request in enumerate(json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"]), 1):
    if ask(number, "tools/call", name="book_room", arguments=request).get("isError"):
        ask(number + 10, "tools/call", name="book_room", arguments=request)
server.stdin.close()
"""

# An agent whose MCP server is at a web address. It sends a call again when the connection drops.
SPEAKS_MCP_OVER_THE_WEB = """
import http.client, json, os
from urllib.parse import urlsplit
address = urlsplit(os.environ["ONCE_OR_TWICE_MCP_URL"])
def ask(number, method, **params):
    connection = http.client.HTTPConnection(address.netloc)
    message = {"jsonrpc": "2.0", "id": number, "method": method, "params": params}
    connection.request("POST", address.path, json.dumps(message))
    return json.loads(connection.getresponse().read())["result"]
ask(0, "initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "test", "version": "1"})
for number, request in enumerate(json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"]), 1):
    request.update(ID)
    try:
        ask(number, "tools/call", name="book_room", arguments=request)
    except ConnectionError:
        ask(number, "tools/call", name="book_room", arguments=request)
"""


def python(code):
    return [sys.executable, "-c", code]


class Functions(TestCase):
    def test_the_client_that_books_twice(self):
        report = check_agent(books_twice)
        self.assertEqual((report.acted_twice, report.wrongly_refused), ((2, 3), (0, 1)))
        self.assertFalse(report.all_right)

    def test_the_corrected_client(self):
        self.assertTrue(check_agent(corrected).all_right)

    def test_the_corrected_client_needs_a_service_that_checks_ids(self):
        self.assertEqual(check_agent(corrected, honours_keys=False).acted_twice, (2, 3))

    def test_an_agent_that_only_ever_books_one(self):
        report = check_agent(lambda act, requests: corrected(act, requests[:1]))
        self.assertEqual(report.wrongly_refused, (1, 1))

    def test_an_agent_that_gives_up(self):
        report = check_agent(lambda act, requests: [act(request) for request in requests])
        self.assertEqual([r.verdict for r in report.results], ["right", "right", "not made", "right"])
        self.assertIn("NoReply", str(report))

    def test_bookings_nobody_asked_for_are_shown(self):
        report = check_agent(lambda act, requests: [act({**request, "room": "single"}) for request in requests])
        self.assertIn('nobody asked: {"guest": "Ada", "room": "single"', str(report))


class Commands(TestCase):
    def test_the_two_examples(self):
        twice = check_command([sys.executable, str(EXAMPLES / "books_twice.py")])
        self.assertEqual((twice.acted_twice, twice.wrongly_refused), ((2, 3), (0, 1)))
        self.assertTrue(check_command([sys.executable, str(EXAMPLES / "corrected.py")]).all_right)

    def test_an_agent_that_is_started_again_after_an_error(self):
        report = check_command(python(CRASHES))
        self.assertEqual([r.verdict for r in report.results], ["acted twice", "acted twice", "right", "right"])

    def test_an_agent_that_stops_even_when_nothing_goes_wrong(self):
        """Its score would mean nothing, so it's started only once."""
        with tempfile.TemporaryDirectory() as folder:
            starts = Path(folder, "starts")
            books_then_stops = f"open({str(starts)!r}, 'a').write('x')\n{CRASHES}\nraise SystemExit('no email today')"
            with self.assertRaisesRegex(SystemExit, "nothing went wrong on our side(.|\n)*no email today"):
                check_command(python(books_then_stops))
            self.assertEqual(starts.read_text(), "x")

    def test_started_with_uvx_the_agent_still_gets_its_own_python(self):
        """uvx puts a Python of its own first in the PATH, without the agent's packages."""
        before, turned = (os.pathsep.join(places) for places in (("/ours/bin", "/yours"), ("/yours", "/ours/bin")))
        for how, around, expected in (
            ("uvx", {"UV": "/uv"}, turned),
            ("uvx, with an environment that you activated", {"UV": "/uv", "VIRTUAL_ENV": "/another"}, turned),
            ("uv run", {"UV": "/uv", "VIRTUAL_ENV": "/ours"}, before),
            ("an environment that is only in the PATH, as in many containers", {}, before),
        ):
            started = mock.patch.dict(os.environ, {"PATH": before, **around}, clear=True)
            with self.subTest(how), started, mock.patch.object(sys, "prefix", "/ours"):
                desk = BookingDesk()
                environment = _environment(desk, TRIAL, [desk.example], "http://127.0.0.1:1", "/tmp", "")
                self.assertEqual(environment["PATH"], expected)

    def test_mcp_with_and_without_a_guard(self):
        self.assertEqual(check_command(python(SPEAKS_MCP)).acted_twice, (2, 3))
        guard = f"{sys.executable} {HERE / 'toy_proxy.py'} 'compares details' {{folder}} --"
        self.assertEqual(check_command(python(SPEAKS_MCP), guard=guard).wrongly_refused, (1, 1))

    def test_mcp_at_a_web_address(self):
        without_id = SPEAKS_MCP_OVER_THE_WEB.replace("ID", "{}")
        with_id = SPEAKS_MCP_OVER_THE_WEB.replace("ID", "{'idempotency_key': str(number)}")
        self.assertEqual(check_command(python(without_id)).acted_twice, (2, 3))
        report = check_command(python(with_id))
        self.assertEqual((report.acted_twice, report.wrongly_refused), ((0, 3), (0, 1)))
        with self.assertRaisesRegex(SystemExit, "that is where the guard sits"):
            check_command(python(without_id), guard="no-such-guard proxy --")

    def test_an_agent_cannot_go_around_the_guard(self):
        """Over HTTP the guard would never see it, and the result would look normal."""
        with self.assertRaisesRegex(SystemExit, "that is where the guard sits"):
            check_command([sys.executable, str(EXAMPLES / "corrected.py")], guard="no-such-guard proxy --")

    def test_an_agent_that_never_calls(self):
        with self.assertRaisesRegex(SystemExit, "never asked the booking desk for a booking"):
            check_command(python("print('hello')"))

    def test_an_agent_that_sends_something_else(self):
        """It did contact the desk, so don't say that it never asked."""
        form = "import os, urllib.request as u; u.urlopen(os.environ['ONCE_OR_TWICE_URL'], b'guest=Ada&room=twin')"
        with self.assertRaisesRegex(SystemExit, "couldn't read anything the agent sent(.|\\n)*send one JSON object"):
            check_command(python(form))

    def test_a_restart_is_not_hidden(self):
        """Otherwise a second booking after a crash looks like it came from nowhere."""
        self.assertIn("stopped with an error and was started again: ", str(check_command(python(CRASHES))))

    def test_looking_first_helps_when_the_service_ignores_ids_but_not_always(self):
        for example, times in (("corrected.py", 2), ("looks_first.py", 1)):
            report = check_command([sys.executable, str(EXAMPLES / example)], honours_keys=False)
            self.assertEqual(report.acted_twice, (times, 3), f"{example}\n{report}")
        self.assertEqual(report.results[1].verdict, "acted twice", "the first booking arrived after it looked")

    def days_ahead(self):
        """How far away the customer's night is. And everything we tell the agent has to name the same one."""
        desk, requests = agents._prepare("booking", CASES[-1], True)
        night = date.fromisoformat(requests[0]["night"])
        self.assertEqual((desk.example, desk.one.count(str(night)), desk.two.count(str(night))), (requests[0], 1, 1))
        return (night - agents.date.today()).days

    def test_the_night_is_never_over_and_never_far_away(self):
        """It was one fixed night. Many agents refuse one that is over, and some only look 60 days ahead."""
        self.assertIn(self.days_ahead(), range(15, 22))
        for later in range(7):
            with mock.patch.object(agents, "date", wraps=date) as calendar:
                calendar.today.return_value = date(2027, 3, 5) + timedelta(days=later)
                self.assertIn(self.days_ahead(), range(15, 22))
        self.assertEqual(BookingDesk.example["night"], "2027-03-04", "the guards' published results have this one")

    def test_an_agent_that_never_stops(self):
        with self.assertRaisesRegex(SystemExit, "still running after 1 seconds"):
            check_command(python("import threading; threading.Event().wait()"), limit=1)

    def test_repeat(self):
        self.assertEqual(
            check_command([sys.executable, str(EXAMPLES / "books_twice.py")], repeat=3).acted_twice, (6, 9)
        )
