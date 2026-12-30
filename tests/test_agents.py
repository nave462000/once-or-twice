"""Testing someone's own agent."""

import os
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest import TestCase, mock, skipUnless
from uuid import uuid4

from once_or_twice import agents, check_agent
from once_or_twice.agents import CASES, TRIAL, _environment, _result, check_command
from once_or_twice.clients import books_twice, corrected
from once_or_twice.service import NoReply
from once_or_twice.services.booking import BookingDesk

from .support import can_cut_off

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
        self.assertEqual((report.acted_twice, report.wrongly_refused), ((3, 4), (0, 1)))
        self.assertFalse(report.all_right)

    def test_the_corrected_client(self):
        self.assertTrue(check_agent(corrected).all_right)

    def test_the_corrected_client_needs_a_service_that_checks_ids(self):
        self.assertEqual(check_agent(corrected, honours_keys=False).acted_twice, (3, 4))

    def test_an_agent_that_only_ever_books_one(self):
        report = check_agent(lambda act, requests: corrected(act, requests[:1]))
        self.assertEqual(report.wrongly_refused, (1, 1))

    def test_an_agent_that_gives_up(self):
        report = check_agent(lambda act, requests: [act(request) for request in requests])
        self.assertEqual([r.verdict for r in report.results], ["right", "right", "not made", "right", "right"])
        self.assertIn("NoReply", str(report))

    def test_bookings_nobody_asked_for_are_shown(self):
        report = check_agent(lambda act, requests: [act({**request, "room": "single"}) for request in requests])
        self.assertIn('nobody asked: {"guest": "Ada", "room": "single"', str(report))


class Commands(TestCase):
    def test_the_two_examples(self):
        twice = check_command([sys.executable, str(EXAMPLES / "books_twice.py")])
        self.assertEqual((twice.acted_twice, twice.wrongly_refused), ((3, 4), (0, 1)))
        self.assertTrue(check_command([sys.executable, str(EXAMPLES / "corrected.py")]).all_right)

    def test_an_agent_that_is_started_again_after_an_error(self):
        report = check_command(python(CRASHES))
        verdicts = ["acted twice", "acted twice", "right", "acted twice", "right"]
        self.assertEqual([r.verdict for r in report.results], verdicts)
        self.assertRegex(str(report), r"fails before anything is saved\. +1 +1  \(after a restart\)\n")

    def test_an_agent_that_stops_even_when_nothing_goes_wrong(self):
        """Its score would mean nothing, so it's started only once."""
        with tempfile.TemporaryDirectory() as folder:
            starts = Path(folder, "starts")
            books_then_stops = f"open({str(starts)!r}, 'a').write('x')\n{CRASHES}\nraise SystemExit('no email today')"
            with self.assertRaisesRegex(SystemExit, "nothing went wrong on our side(.|\n)*no email today"):
                check_command(python(books_then_stops))
            self.assertEqual(starts.read_text(), "x")

    def test_an_agent_that_does_not_book_once_when_nothing_goes_wrong(self):
        """Then something else is wrong, maybe only in the copy, and it isn't about lost answers."""
        twice = CRASHES + "    urlopen(Request(os.environ['ONCE_OR_TWICE_URL'], json.dumps(request).encode()))\n"
        two_requests = "2 were saved:\n    request 1, without an ID: saved as B1\n    request 2, .* B2\n"
        another_day = "dumps({**request, 'night': '2030-01-01'})"
        no_day = CRASHES.replace("dumps(request)", "dumps({**request, 'night': ''})").replace(
            "urlopen(R", "try: urlopen(R"
        )
        for agent, says in (
            (twice, f"wanted one, but {two_requests}So we haven't gone on"),
            (twice + "raise SystemExit('no email today')", f"no email today\n(.*\n)*.*{two_requests}"),
            (
                CRASHES.replace("dumps(request)", another_day),
                'something else was saved:\n    wanted: {"guest": "Ada".*\n    also saved, though nobody asked: .*2030',
            ),
            (
                twice.replace("dumps(request)", another_day, 1),
                "2 were saved:\n    wanted: .*\n    also saved, though .*2030",
            ),
            (
                f"{no_day}    except OSError: print('no such file')",
                "last lines it printed:\n    no such file\n.* none was saved:\n    request 1, .*: refused: missing night\n",
            ),
        ):
            with self.subTest(says), self.assertRaisesRegex(SystemExit, says):
                check_command(python(agent))

    @skipUnless(can_cut_off(), "it can't cut an agent off here")
    def test_the_closing_note_only_doubts_what_is_doubtful(self):
        def note(agent):
            command = [sys.executable, "-m", "once_or_twice", "agent", "--", sys.executable, "-c", agent]
            done = subprocess.run(command, cwd=HERE.parent, capture_output=True, text=True)
            return (done.stdout or done.stderr).partition("Your agent could reach")[2]

        for fine in (EXAMPLES / "corrected.py").read_text(), CRASHES:  # we made the second one stop, by losing answers
            says = note(fine)
            self.assertIn("If it needed more, such as a database, it had to do without. Then this may not be", says)
            self.assertIn("the README explains what to do", says)
            self.assertNotIn("Being cut off can also stop", says)
        says = note("raise SystemExit('no model')")
        self.assertIn("If it needs more, such as an AI model or a database, the README explains what to do.", says)
        self.assertIn("Being cut off can also stop", says)
        says = note("import os; raise PermissionError(13, os.strerror(13), '/somewhere')")
        self.assertNotIn("Permission denied", says, "it's in the message above already")

    def test_a_right_line_says_what_happened_on_the_way(self):
        """A function is never started again. And a second start doesn't always help."""
        lines = {
            "a function": str(check_agent(corrected)),
            "a restart that helped": str(check_command([sys.executable, str(EXAMPLES / "corrected.py")])),
            "one that didn't": str(check_command([sys.executable, str(EXAMPLES / "corrected.py")], lose=4)),
        }
        for what, note in (
            ("a function", "but it stopped with an error"),
            ("a restart that helped", "after a restart"),
            ("one that didn't", "but it stopped with an error"),
        ):
            self.assertRegex(lines[what], rf"in a row are lost\. +1 +1  \({note}\)\n", what)

    def test_an_agent_that_tries_again_in_two_places(self):
        """Its code tries three times, with one ID. Then the AI model asks for the same thing again, with a new one."""
        agent = """import json, os, uuid
from urllib.request import Request, urlopen
def book(room, tries):
    key = str(uuid.uuid4())
    for left in reversed(range(tries)):
        try: return urlopen(Request(os.environ["ONCE_OR_TWICE_URL"], json.dumps(room).encode(), {"Idempotency-Key": key}))
        except OSError:
            if not left: raise
for room in json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"]):
    try: book(room, TRIES)
    except OSError: book(room, TRIES)
"""
        report = check_command(python(agent.replace("TRIES", "3")))
        self.assertEqual([r.verdict for r in report.results], ["right", "right", "right", "acted twice", "right"])
        self.assertEqual(report.results[3].case.says, "Wants one. It is saved, but 3 answers in a row are lost.")
        tries_more = python(agent.replace("TRIES", "5"))
        self.assertEqual(check_command(tries_more).acted_twice, (0, 4))
        self.assertEqual(check_command(tries_more, lose=5).acted_twice, (1, 4))
        ours = [sys.executable, "-m", "once_or_twice", "agent", "--network"]  # so that it runs everywhere
        for lose, says in ("5", "Acted twice: 1 of 4"), ("1", "but 1 answer is lost."), ("0", "at least 1"):
            done = subprocess.run(
                [*ours, "--lose", lose, "--", *tries_more], cwd=HERE.parent, capture_output=True, text=True
            )
            self.assertIn(says, done.stdout + done.stderr)

    def test_a_function_that_tries_again_in_two_places(self):
        def agent(book, rooms):
            for room in rooms:
                for key in "first", "second":
                    for _ in range(5):
                        try:
                            return book(room, f"{key}")
                        except NoReply:
                            pass

        self.assertEqual(check_agent(agent).acted_twice, (0, 4))
        self.assertEqual(check_agent(agent, lose=5).acted_twice, (1, 4))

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
        self.assertEqual(check_command(python(SPEAKS_MCP)).acted_twice, (3, 4))
        guard = f"{sys.executable} {HERE / 'toy_proxy.py'} 'compares details' {{folder}} --"
        self.assertEqual(check_command(python(SPEAKS_MCP), guard=guard).wrongly_refused, (1, 1))

    def test_mcp_at_a_web_address(self):
        without_id = SPEAKS_MCP_OVER_THE_WEB.replace("ID", "{}")
        with_id = SPEAKS_MCP_OVER_THE_WEB.replace("ID", "{'idempotency_key': str(number)}")
        self.assertEqual(check_command(python(without_id)).acted_twice, (3, 4))
        report = check_command(python(with_id))
        self.assertEqual((report.acted_twice, report.wrongly_refused), ((0, 4), (0, 1)))
        with self.assertRaisesRegex(SystemExit, "that is where the guard sits"):
            check_command(python(without_id), guard="no-such-guard proxy --")

    def test_an_agent_cannot_go_around_the_guard(self):
        """Over HTTP the guard would never see it, and the result would look normal."""
        with self.assertRaisesRegex(SystemExit, "that is where the guard sits"):
            check_command([sys.executable, str(EXAMPLES / "corrected.py")], guard="no-such-guard proxy --")

    def test_an_agent_that_never_calls(self):
        with self.assertRaisesRegex(SystemExit, "never asked the booking desk for a booking"):
            check_command(python("print('hello')"))

    def test_an_agent_that_hides_its_errors(self):
        """Many agents catch an error, write it down and end as if all went well."""
        hides = """import sys; print(*range(1, 8), "Loading 9%\\rno key: \\x1b[31mnothing was booked\\x1b[0m", sep="\\n")
sys.stdout.flush(); sys.stdout.buffer.write(b"\\xfc\\n"); print("bye", file=sys.stderr); sys.exit(int(sys.argv[1]))"""
        last_words = "The last lines it printed:\n    6\n    7\n    Loading 9%\n    no key: nothing was booked\n    \ufffd\n    bye"
        for exit_code, before in (0, "ONCE_OR_TWICE_MCP_URL."), (1, "It stopped with an error: bye"):
            with self.subTest(exit_code), self.assertRaises(SystemExit) as stopped:
                check_command([*python(hides), str(exit_code)])
            self.assertIn(f"{before}\n{last_words}", str(stopped.exception))
        with self.assertRaisesRegex(SystemExit, "It printed nothing"):
            check_command(python("pass"))

    def test_the_line_that_names_the_error(self):
        java = """Exception in thread "main" java.io.IOException: no room
	at java.base/sun.nio.fs.UnixException.translate(UnixException.java:90)
	at Agent.main(Agent.java:7)"""
        for printed, named in (
            (java, "java.io.IOException: no room\n"),
            ("no room\nexit status 1", "error: no room\nThe last lines"),
            ("no room\n+-----+", "error: no room\nThe last lines"),
        ):
            with self.subTest(named), self.assertRaisesRegex(SystemExit, named):
                check_command(python(f"import sys; sys.exit({printed!r})"))

    def test_a_wrong_line_says_what_the_desk_received(self):
        report = str(check_command([sys.executable, str(EXAMPLES / "books_twice.py")]))
        self.assertIn(
            """answer is lost.                1      2  <- acted twice
    request 1, without an ID: saved as B1, answer lost
    request 2, without an ID: saved as B2
""",
            report,
        )
        self.assertNotIn("nothing saved", report, "that line was right")

    def test_your_own_java_options_stay(self):
        with mock.patch.dict(os.environ, JAVA_TOOL_OPTIONS="-Xmx1g"):
            options = agents._for_temporary_files("/tmp/x")["JAVA_TOOL_OPTIONS"]
        self.assertEqual(options, '-Xmx1g "-Djava.io.tmpdir=/tmp/x"')

    def test_a_notice_that_we_cause_is_not_the_error(self):
        """Java prints it when we tell it where to keep temporary files."""
        java = "import sys; print('no room'); sys.exit('Picked up JAVA_TOOL_OPTIONS: \"-Djava.io.tmpdir=/tmp/x\"')"
        with self.assertRaisesRegex(SystemExit, "error: exit code 1\nThe last lines it printed:\n    no room\n"):
            check_command(python(java))

    def test_lines_that_say_that_something_was_missed(self):
        real = """PermissionError: [Errno 13] Permission denied: '/home/ada/ids.json'
Error: EACCES: permission denied, open '/home/ada/ids.json'
could not save: EACCES
touch: /Users/ada/ids.json: Operation not permitted
java.nio.file.AccessDeniedException: /home/ada/ids.json
Unhandled exception. System.UnauthorizedAccessException: Access to the path '/home/ada/ids.json' is denied.
sqlite3.OperationalError: attempt to write a readonly database
sqlite3.OperationalError: unable to open database file
mv: cannot move 'a' to 'b': Read-only file system
OSError: [Errno 18] Invalid cross-device link: 'a' -> 'b'
socket.gaierror: [Errno -3] Temporary failure in name resolution
socket.gaierror: [Errno -2] Name or service not known
socket.gaierror: [Errno 8] nodename nor servname provided, or not known
Error: getaddrinfo ENOTFOUND smtp.example.com
curl: (6) Could not resolve host: api.example.com
Error: connect ENETUNREACH 203.0.113.5:587"""
        harmless = """You have read-only database access to the hotel's room list.
Tools: search_docs (read-only file access), book_room
INFO name resolution took 2 ms, and cross-device tracking is off
DEBUG will try again on ECONNRESET, ENOTFOUND, ETIMEDOUT, EAI_AGAIN
ConnectionResetError: [Errno 104] Connection reset by peer
ConnectionRefusedError: [Errno 111] Connection refused"""
        self.assertEqual(agents._missed(real.splitlines()), real.splitlines())
        self.assertEqual(agents._missed(harmless.splitlines()), [])
        (part,) = agents._missed([f"{'x' * 500} Permission denied: '/home/ada/ids.json' {'y' * 500}"])
        self.assertRegex(part, "^x+ Permission denied: '/home/ada/ids.json' y+$")
        self.assertEqual(len(part), 160)

    def test_ids_of_every_kind(self):
        def booked_with(*keys):
            desk = BookingDesk()
            for key in keys:
                desk.act(desk.example, key)
            return _result(CASES[0], desk).received

        one, other = uuid4(), uuid4()
        self.assertEqual(booked_with(one, 7)[1], "request 2, ID 7: saved as B2")
        self.assertIn(f"ID {one}:", booked_with(one)[0])
        for odd in "two\nlines", "\ud800":
            (line,) = booked_with(odd)
            self.assertEqual(line.encode().splitlines(), [line.encode()], "it has to fit in one line")
        for start, end in ("agent-", "-2027-03-04-twin"), ("x" * 200, ""), ("", "x" * 200):
            lines = booked_with(f"{start}{one}{end}", f"{start}{other}{end}")
            self.assertEqual(len({line.split("ID ")[1] for line in lines}), 2, "they aren't the same")
            self.assertLess(max(map(len, lines)), 150)

    def test_many_requests(self):
        """An agent may try very often. The bookings matter most."""
        desk = BookingDesk()
        for number in range(9):
            desk.act(desk.example, "same" if number < 8 else "new")
        *lines, more = _result(CASES[0], desk).received
        self.assertEqual((len(lines), lines[-1], more), (6, "request 9, ID new: saved as B2", "and 3 more"))

    def test_a_request_that_the_desk_cannot_read(self):
        """Otherwise it would look as if the agent never asked for the second one."""
        bad = """import json, os, urllib.request as web
for number, room in enumerate(json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"])):
    body = b"room=twin" if number else json.dumps(room).encode()
    for _ in range(2):
        try: web.urlopen(web.Request(os.environ["ONCE_OR_TWICE_URL"], body, {"Idempotency-Key": "1"})); break
        except OSError: pass"""
        self.assertRegex(
            str(check_command(python(bad))), "(?m)<- wrongly refused\n.*saved as B1\n    2 more .*couldn't read"
        )

    def test_an_agent_that_sends_something_else(self):
        """It did contact the desk, so don't say that it never asked."""
        form = "import os, urllib.request as u; u.urlopen(os.environ['ONCE_OR_TWICE_URL'], b'guest=Ada&room=twin')"
        with self.assertRaisesRegex(SystemExit, "couldn't read anything the agent sent(.|\\n)*send one JSON object"):
            check_command(python(form))

    def test_a_restart_is_not_hidden(self):
        """Otherwise a second booking after a crash looks like it came from nowhere."""
        self.assertIn("stopped with an error and was started again: ", str(check_command(python(CRASHES))))

    def test_looking_first_helps_when_the_service_ignores_ids_but_not_always(self):
        for example, times in (("corrected.py", 3), ("looks_first.py", 1)):
            report = check_command([sys.executable, str(EXAMPLES / example)], honours_keys=False)
            self.assertEqual(report.acted_twice, (times, 4), f"{example}\n{report}")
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
        waits = "print('waiting for messages'); import threading; threading.Event().wait()"
        with self.assertRaisesRegex(
            SystemExit, "still running after 1 seconds(.|\n)*end by itself(.|\n)*waiting for mess"
        ):
            check_command(python(waits), limit=1)

    def test_an_agent_that_only_waits_forever_when_an_answer_is_lost(self):
        waits = CRASHES.replace("urlopen(R", "try: urlopen(R") + "    except OSError: import time; time.sleep(9)"
        with self.assertRaisesRegex(
            SystemExit, "It is saved, but the answer is lost(.|\n)*shorten the waits in your copy"
        ):
            check_command(python(waits), limit=2)

    def test_repeat(self):
        self.assertEqual(
            check_command([sys.executable, str(EXAMPLES / "books_twice.py")], repeat=3).acted_twice, (9, 12)
        )
