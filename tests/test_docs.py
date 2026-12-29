"""What we tell readers has to be what the code does."""

import copy
import io
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest import TestCase

from once_or_twice import page, readme, results
from once_or_twice.cli import main

ROOT = Path(__file__).parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def printed(*arguments) -> str:
    out = io.StringIO()
    with redirect_stdout(out):
        main(list(arguments))
    return out.getvalue().rstrip()


class Readme(TestCase):
    def test_every_output_block_is_real(self):
        blocks = re.findall(r"```text\n\$ python3 -m once_or_twice (.*?)\n(.*?)\n```", README, flags=re.S)
        self.assertEqual(len(blocks), 2)
        for command, shown in blocks:
            arguments = [sys.executable if part == "python3" else part for part in command.split()]
            self.assertEqual(printed(*arguments), shown, command)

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
