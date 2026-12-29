"""Testing someone's own agent."""

import sys
from pathlib import Path
from unittest import TestCase

from once_or_twice import check_agent
from once_or_twice.agents import check_command
from once_or_twice.clients import books_twice, corrected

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


def python(code):
    return [sys.executable, "-c", code]


class Functions(TestCase):
    def test_the_client_that_books_twice(self):
        report = check_agent(books_twice)
        self.assertEqual((report.acted_twice, report.wrongly_refused), ((1, 2), (0, 1)))
        self.assertFalse(report.all_right)

    def test_the_corrected_client(self):
        self.assertTrue(check_agent(corrected).all_right)

    def test_the_corrected_client_needs_a_service_that_honours_names(self):
        self.assertEqual(check_agent(corrected, honours_keys=False).acted_twice, (1, 2))

    def test_an_agent_that_only_ever_books_one(self):
        report = check_agent(lambda act, requests: corrected(act, requests[:1]))
        self.assertEqual(report.wrongly_refused, (1, 1))

    def test_an_agent_that_gives_up(self):
        report = check_agent(lambda act, requests: [act(request) for request in requests])
        self.assertEqual([r.verdict for r in report.results], ["right", "not made", "right"])
        self.assertIn("NoReply", str(report))

    def test_bookings_nobody_asked_for_are_shown(self):
        report = check_agent(lambda act, requests: [act({**request, "room": "single"}) for request in requests])
        self.assertIn('nobody asked: {"guest": "Ada", "room": "single"', str(report))


class Commands(TestCase):
    def test_the_two_examples(self):
        twice = check_command([sys.executable, str(EXAMPLES / "books_twice.py")])
        self.assertEqual((twice.acted_twice, twice.wrongly_refused), ((1, 2), (0, 1)))
        self.assertTrue(check_command([sys.executable, str(EXAMPLES / "corrected.py")]).all_right)

    def test_an_agent_that_is_started_again_after_an_error(self):
        report = check_command(python(CRASHES))
        self.assertEqual([r.verdict for r in report.results], ["acted twice", "right", "right"])

    def test_mcp_with_and_without_a_guard(self):
        self.assertEqual(check_command(python(SPEAKS_MCP)).acted_twice, (1, 2))
        guard = f"{sys.executable} {HERE / 'toy_proxy.py'} 'compares details' {{folder}} --"
        self.assertEqual(check_command(python(SPEAKS_MCP), guard=guard).wrongly_refused, (1, 1))

    def test_an_agent_cannot_go_around_the_guard(self):
        """Over HTTP the guard would never see it, and the result would look normal."""
        with self.assertRaisesRegex(SystemExit, "that is where the guard sits"):
            check_command([sys.executable, str(EXAMPLES / "corrected.py")], guard="no-such-guard proxy --")

    def test_an_agent_that_never_calls(self):
        with self.assertRaisesRegex(SystemExit, "never contacted the booking desk"):
            check_command(python("print('hello')"))

    def test_an_agent_that_never_stops(self):
        with self.assertRaisesRegex(SystemExit, "still running after 1 seconds"):
            check_command(python("import threading; threading.Event().wait()"), limit=1)

    def test_repeat(self):
        self.assertEqual(
            check_command([sys.executable, str(EXAMPLES / "books_twice.py")], repeat=3).acted_twice, (3, 6)
        )
