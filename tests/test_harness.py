"""Does the test itself tell right from wrong? Every mistake here is planted."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from once_or_twice import mcp_front, results, runs, situations
from once_or_twice.cli import main
from once_or_twice.guards import _start_redis, names
from once_or_twice.runs import GuardProblem, McpRun
from once_or_twice.service import Saved
from once_or_twice.services import all_services
from once_or_twice.services.booking import BookingDesk
from once_or_twice.situations import ALL, RETRIES, WANTED, Score, judge, play

TOY = Path(__file__).with_name("toy_proxy.py")


def toy(mistake):
    def open_guard(service, url, folder):
        server = [sys.executable, "-I", mcp_front.__file__, url]
        command = [sys.executable, str(TOY), mistake, str(folder), "--", *server] if mistake else server
        return McpRun(
            service, folder, command, lambda params, request_id: params["arguments"].update(idempotency_key=request_id)
        )

    return open_guard


def run(mistake, give_ids=False, which=ALL):
    return Score([play(s, lambda: BookingDesk(honours_keys=False), toy(mistake), give_ids) for s in which])


class PlantedMistakes(TestCase):
    def test_no_guard_acts_twice_every_time(self):
        score = run("")
        self.assertEqual((score.acted_twice, score.wrongly_refused), ((5, 5), (0, 3)))

    def test_comparing_details_turns_away_customers_who_want_two(self):
        score = run("compares details")
        self.assertEqual(score.of("one_after_another").verdict, "wrongly refused")
        self.assertIn("nothing to say it was a repeat", score.of("one_after_another").told)
        self.assertEqual(score.of("later_run").verdict, "wrongly refused")

    def test_ignoring_calls_that_are_still_open_is_caught(self):
        score = run("compares details")
        self.assertEqual(score.of("late_reply").verdict, "acted twice")
        self.assertEqual(score.of("both_at_once").verdict, "right")

    def test_forgetting_on_restart_is_caught(self):
        remembers, forgets = run("compares details"), run("forgets")
        self.assertEqual(remembers.of("restarted").verdict, "right")
        self.assertEqual(forgets.of("restarted").verdict, "acted twice")
        self.assertEqual(forgets.of("later_run").verdict, "right")

    def test_ids_fix_the_second_mistake(self):
        self.assertEqual(run("compares details", give_ids=True).wrongly_refused, (0, 3))

    def test_a_mark_counts_only_where_the_agent_can_read_it(self):
        desk = BookingDesk()
        desk.saved = [Saved("B1", "request-1", {}, None, 1)]
        first = runs.Answer(True, '{"booking": "B1", "guest": "Ada"}')
        for second, expected in (
            (runs.Answer(True, '{"guest": "Ada", "booking": "B1"}'), "B1 again, with nothing to say it was a repeat"),
            (
                runs.Answer(True, first.text, '{"replayed": true}'),
                "B1 again, marked as a repeat only in data around the text",
            ),
            (runs.Answer(True, f"{first.text}\nThis is a repeat."), "B1 again, marked as a repeat"),
        ):
            self.assertEqual(situations.tell(desk, [first, second]), expected)

    def test_two_wrongs_do_not_make_a_right(self):
        """Two were wanted and two were saved, but both for the same request."""
        desk = BookingDesk()
        desk.saved = [Saved(f"B{n}", "request-1", {}, None, n) for n in (1, 2)]
        self.assertEqual(judge(WANTED[0], desk), "acted twice")


class BrokenGuards(TestCase):
    """A guard that doesn't work gets no score at all, good or bad."""

    def test_one_that_stops_is_reported_with_its_own_words(self):
        with self.assertRaisesRegex(GuardProblem, "planted: stops at once"):
            run("stops", which=RETRIES[:1])

    def test_one_that_never_lets_anything_through(self):
        for situation in (RETRIES[0], RETRIES[1]):
            with self.assertRaisesRegex(GuardProblem, "nothing was ever booked|never reached the service"):
                run("refuses everything", which=[situation])

    def test_success_with_nothing_saved_is_not_taken_at_its_word(self):
        said = [runs.Answer(False, "no answer"), runs.Answer(True, '{"booking": "B1"}')]
        self.assertEqual(situations.tell(BookingDesk(), said), "success, although nothing was saved")

    def test_a_guard_that_is_not_installed_gets_a_plain_message(self):
        with self.assertRaisesRegex(SystemExit, "didn't work, so there is no result(.|\\n)*reproduce once-gate"):
            main(["guard", "once-gate"])

    def test_runs_that_disagree_give_no_result(self):
        verdicts = iter([*(["right"] * len(ALL)), *(["acted twice"] * len(ALL))])

        def fake(situation, *_):
            return situations.Outcome(situation.key, situation.wants, 1, next(verdicts), "", ())

        with patch.object(situations, "play", fake), self.assertRaisesRegex(SystemExit, "didn't agree"):
            results.run_guard("fessup", repeat=2)


class Spy(McpRun):
    """Notes everything the guard gets to see."""

    seen: list = []

    def __init__(self, *args):
        self.seen.append("a new run")
        super().__init__(*args)

    def _send(self, message):
        self.seen.append(message)
        super()._send(message)

    def close(self, suddenly=False):
        self.seen.append("killed" if suddenly else "closed")
        super().close(suddenly)


class Fairness(TestCase):
    def test_a_guard_sees_the_same_in_both_halves_of_a_pair(self):
        """Apart from two hints the results page tells readers about."""

        def watch(situation):
            Spy.seen = []
            command = [sys.executable, "-I", mcp_front.__file__]
            spy = lambda service, url, folder: Spy(service, folder, [*command, url], None)  # noqa: E731
            play(situation, lambda: BookingDesk(honours_keys=False), spy, give_ids=False)
            return Spy.seen

        def gave_up(message):
            return isinstance(message, dict) and message["method"] == "notifications/cancelled"

        hints = []
        for retry, wanted in zip(RETRIES, WANTED):
            as_retry, as_order = watch(retry), watch(wanted)
            hints.append([message for message in as_retry if gave_up(message)] and "it gave up")
            as_retry = [message for message in as_retry if not gave_up(message)]
            if "killed" in as_retry:
                hints[-1] = "it was killed"
                as_retry[as_retry.index("killed")] = "closed"
            self.assertEqual(as_retry, as_order, f"{retry.key} and {wanted.key}")
        self.assertEqual(hints, [[], "it gave up", "it was killed"])

    def test_a_guard_gets_nothing_from_your_environment(self):
        ask = [sys.executable, "-c", "import os; print(sorted(os.environ))"]
        with patch.dict("os.environ", {"MY_SECRET": "hunter2"}), tempfile.TemporaryDirectory() as folder:
            with runs._start(ask, Path(folder), stdout=subprocess.PIPE) as process:
                self.assertNotIn("MY_SECRET", process.stdout.read().decode())


class NothingForgotten(TestCase):
    def test_every_guard_and_service_has_a_test(self):
        tests = "\n".join(file.read_text() for file in Path(__file__).parent.glob("test_*.py"))
        for guard in names():
            self.assertTrue(
                guard == "none" or f'guard = "{guard}"' in tests, f"add tests/test_guard_{guard.replace('-', '_')}.py"
            )
        for service in all_services():
            self.assertTrue(f'service = "{service}"' in tests, f"add tests/test_service_{service}.py")

    def test_every_guard_is_published(self):
        self.assertEqual({row["guard"] for row in results.published()}, set(names()))


class Redis(TestCase):
    def test_we_notice_when_it_is_ready_in_every_version(self):
        """If we don't, the test of that guard waits forever."""
        for line in (
            "* The server is now ready to accept connections at /redis.sock",
            "* Ready to accept connections unix",
        ):
            with self.subTest(line), tempfile.TemporaryDirectory() as folder:
                fake = Path(folder, "redis-server")
                fake.write_text(f"#!/bin/sh\necho '{line}'\n")
                fake.chmod(0o755)
                with patch.dict(os.environ, PATH=os.pathsep.join([folder, os.environ["PATH"]])):
                    _start_redis(Path(folder)).communicate(timeout=20)
