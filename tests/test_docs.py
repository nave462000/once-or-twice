"""What we tell readers has to be what the code does."""

import contextlib
import copy
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from unittest import TestCase, mock
from urllib.request import Request, urlopen

from once_or_twice import cli, page, readme, results
from once_or_twice.clients import corrected
from once_or_twice.http_front import serve
from once_or_twice.service import LOSE, NoReply
from once_or_twice.services.booking import BookingDesk
from once_or_twice.situations import REFUSED

from .support import can_cut_off

ROOT = Path(__file__).parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def printed(*arguments) -> str:
    command = [sys.executable, "-m", "once_or_twice", *arguments]
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True).stdout.rstrip()


class Readme(TestCase):
    def test_every_output_block_is_real(self):
        blocks = re.findall(r"```text\n\$ python3 -m once_or_twice (.*?)\n(.*?)\n```", README, flags=re.S)
        self.assertEqual(len(blocks), 3)
        for command, shown in blocks:
            if command.startswith("agent") and not can_cut_off():
                continue  # it rightly refuses to start the agent
            arguments = [sys.executable if part == "python3" else part for part in command.split()]
            self.assertEqual(printed(*arguments), shown, command)

    def test_the_python_examples_work_as_printed(self):
        the_fix, own_test, _ = self.examples()
        desk = BookingDesk()
        desk.next_replies(LOSE)
        exec(the_fix, {"uuid": uuid, "NoReply": NoReply, "book": desk.act, "room": desk.example})
        self.assertEqual((len(desk.attempts), len(desk.saved)), (2, 1), "it tried twice and booked once")
        mine = {"my_agent": corrected}
        exec(own_test, mine)
        mine["test_my_agent"]()

    def test_the_guard_example_works_as_printed(self):
        """With a program called my-guard that takes the same options, and looks for the ID in the same place."""
        with tempfile.TemporaryDirectory() as folder:
            file, program = Path(folder, "my_guard.py"), Path(folder, "my-guard")
            file.write_text(self.examples()[2], encoding="utf-8")
            toy = shlex.join([sys.executable, str(ROOT / "tests" / "toy_proxy.py"), "compares details"])
            program.write_text(
                f'#!/bin/sh\nfolder=$(dirname "$2")\nshift 2\nexec {toy} "$folder" "$@"\n', encoding="utf-8"
            )
            program.chmod(0o755)
            with mock.patch.dict(os.environ, PATH=os.pathsep.join([folder, os.environ["PATH"]])):
                without_ids, with_ids = results.run_guard(str(file), 1, "booking")
        verdicts = [{outcome["verdict"] for outcome in row["situations"]} for row in (without_ids, with_ids)]
        self.assertIn(REFUSED, verdicts[0], "this toy guard can only tell two orders apart by their IDs")
        self.assertNotIn(REFUSED, verdicts[1], "so with IDs it lets the second one through")

    def examples(self):
        return re.findall(r"```python\n(.*?)```", README, flags=re.S)

    def test_what_goes_back_and_forth(self):
        talk = README.partition("```text\nPOST ")[2].partition("```")[0]
        question, answer, _, bookings = [line.partition("{")[2] for line in f"POST {talk}".splitlines()]
        self.assertEqual([line.split()[0] for line in talk.splitlines()[1:]], ["201", "GET", "200"])
        with serve(BookingDesk()) as url:
            address, key = f"{url}/bookings", json.loads("{" + bookings)["bookings"][0]["idempotency_key"]
            for request, status, shown in (
                (Request(address, b"{" + question.encode(), {"Idempotency-Key": key}), 201, answer),
                (address, 200, bookings),
            ):
                with urlopen(request) as said:
                    self.assertEqual((said.status, said.read().decode()), (status, "{" + shown))

    def test_the_link_to_share_a_result(self):
        """People see it after a test, in a terminal only."""

        class Terminal(io.StringIO):
            def isatty(self):
                return True

        test = ["agent", "--network", "--", sys.executable, str(ROOT / "examples/corrected.py")]
        for screen, automatic, times in ((Terminal(), {}, 1), (Terminal(), {"CI": "true"}, 0), (io.StringIO(), {}, 0)):
            around = {name: value for name, value in os.environ.items() if name != "CI"}
            with mock.patch.dict(os.environ, {**around, **automatic}, clear=True), contextlib.redirect_stdout(screen):
                cli.main(test)
            self.assertEqual(screen.getvalue().count(cli.SHARE), times)
        self.assertIn(cli.SHARE, README)
        self.assertTrue((ROOT / ".github/ISSUE_TEMPLATE" / cli.SHARE.partition("template=")[2]).exists())

    def test_the_prompt(self):
        """It's the same in the README and from the command, and a test that needs it says where it is."""
        ours = [sys.executable, "-m", "once_or_twice"]
        prompt = subprocess.run([*ours, "prompt"], cwd=ROOT, capture_output=True, text=True).stdout
        self.assertIn(f"```text\n{prompt}```", README)
        if can_cut_off():
            nobody_rewired_it = [*ours, "agent", "--", sys.executable, "-c", "pass"]
            done = subprocess.run(nobody_rewired_it, cwd=ROOT, capture_output=True, text=True)
            self.assertIn("\n    python3 -m once_or_twice prompt\n", done.stderr)

    def test_the_table_matches_the_results(self):
        self.assertIn(readme.table(results.published()), README, "run readme.table() again")

    def test_the_findings_match_the_results(self):
        found, text = page.findings(results.published()), " ".join(README.split())
        for claim in (
            "all {without} guards that run without IDs got one side wrong",
            "no guard refused a second order,** and {never} never acted twice. idempotency-lab did once",
            "FessUp guard, an early prototype, did in four of the five",
        ):
            self.assertIn(claim.format(**found), text)

    def test_links_to_files_work(self):
        for document in [
            ROOT / "README.md",
            ROOT / "CONTRIBUTING.md",
            ROOT / "CORRECTIONS.md",
            *(ROOT / "docs").glob("*.md"),
        ]:
            for link in re.findall(r"\]\((?!https?://|#)([^)#]+)", document.read_text(encoding="utf-8")):
                self.assertTrue((document.parent / link).exists(), f"{document.name}: {link}")


class ResultsPage(TestCase):
    def test_it_matches_the_results(self):
        self.assertEqual(
            page.PAGE.read_text(encoding="utf-8"), page.build(results.published()), "run: python3 -m once_or_twice page"
        )

    def test_it_needs_nothing_from_the_internet(self):
        html = page.PAGE.read_text(encoding="utf-8")
        self.assertNotRegex(html, r"<script|<img|<link|@import|url\(|src=")

    def test_the_headline_cannot_outlive_the_facts(self):
        for guard, setup, situation, now, problem in (
            ("once-gate", "default", "one_after_another", "right", "once-gate got 0 sides of a pair wrong"),
            ("once-gate", "documented", "failed_before_saving", "right", "once-gate let a retry through"),
            ("none", "documented", "late_reply", "acted twice", "The desk that checks IDs itself made a mistake"),
        ):
            rows = copy.deepcopy(results.published())
            row = next(row for row in rows if (row["guard"], row["setup"]) == (guard, setup))
            page.outcome(row, situation)["verdict"] = now
            with self.assertRaisesRegex(SystemExit, problem):
                page.build(rows)

    def test_a_guard_that_refuses_an_order_with_its_own_id_stops_the_page(self):
        rows = copy.deepcopy(results.published())
        next(row for row in rows if row["guard"] == "replyonce")["wrongly_refused"] = [1, 3]
        with self.assertRaisesRegex(SystemExit, "replyonce refused a second order that had its own ID"):
            page.build(rows)
