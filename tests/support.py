"""The automatic checks for every service and every guard.

To test yours, add one small file to this folder. See CONTRIBUTING.md.
"""

from __future__ import annotations

import http.client
import json
import sys
import tempfile
import threading
from pathlib import Path

from once_or_twice import mcp_front, results
from once_or_twice.guards import LIBRARY, PROXY, WEB, find
from once_or_twice.http_front import describe, serve
from once_or_twice.page import AFTER_AN_ERROR
from once_or_twice.runs import McpRun
from once_or_twice.service import FAIL, LATE, LOSE, STUCK, NoReply, Refused
from once_or_twice.services import all_services


class ServiceTest:
    """Set `service` to the name of a file in once_or_twice/services."""

    service = ""

    def new(self, **options):
        return all_services()[self.service](**options)

    def test_it_describes_itself(self):
        service = self.new()
        for what in ("name", "noun", "tool", "path", "prefix", "does", "fields", "example", "one", "two"):
            self.assertTrue(getattr(service, what), f"{what} is empty")
        self.assertEqual(set(service.example), set(service.fields), "the example should fill in every field")
        self.assertNotIn(service.noun, service.fields, "the noun carries the id, so no field can have that name")
        self.assertFalse(set(service.fields) & set(service.optional), "reference and idempotency_key are taken")

    def test_it_keeps_two_records(self):
        service = self.new()
        service.next_replies(FAIL, LOSE)
        for _ in range(2):
            with self.assertRaises(NoReply):
                service.act(service.example)
        self.assertEqual(len(service.attempts), 2, "both requests arrived")
        self.assertEqual([saved.attempt for saved in service.saved], [2], "only the second was saved")
        self.assertEqual(service.act(service.example)[service.noun], f"{service.prefix}2")

    def test_a_late_answer_waits_until_it_is_released(self):
        service, answers = self.new(), []
        service.next_replies(LATE)
        call = threading.Thread(target=lambda: answers.append(service.act(service.example)))
        call.start()
        self.assertTrue(service.wait_until(lambda: service.saved))
        self.assertEqual(answers, [], "saved, but not answered yet")
        service.release()
        call.join()
        self.assertEqual(answers[0][service.noun], f"{service.prefix}1")

    def test_a_stuck_request_arrives_just_before_the_next_one(self):
        for key, expected in ((None, 2), ("same", 1)):
            service = self.new()
            service.next_replies(STUCK)
            with self.assertRaises(NoReply):
                service.act(service.example, key)
            self.assertEqual((service.look_up(), service.attempts), ([], []), "it hasn't arrived")
            service.act(service.example, key)
            self.assertEqual((len(service.attempts), len(service.saved)), (2, expected))
            self.assertIn("arrived late", service.attempts[0].outcome)

    def test_a_key_works_only_if_the_service_honours_it(self):
        for honours, expected in ((True, 1), (False, 2)):
            service = self.new(honours_keys=honours)
            service.act(service.example, key="same")
            service.act(service.example, key="same")
            self.assertEqual(len(service.saved), expected)

    def test_a_key_cannot_be_used_for_something_else(self):
        service = self.new()
        service.act(service.example, key="same")
        field = next(iter(service.fields))
        with self.assertRaises(Refused):
            service.act({**service.example, field: "something else"}, key="same")

    def test_http_and_mcp_do_the_same(self):
        service = self.new()
        with serve(service) as url:
            connection = http.client.HTTPConnection(url.split("//")[1])
            connection.request("POST", f"/{service.path}", json.dumps(service.example))
            self.assertEqual(json.loads(connection.getresponse().read())[service.noun], f"{service.prefix}1")
            connection.close()
            with tempfile.TemporaryDirectory() as folder:
                run = McpRun(service, Path(folder), [sys.executable, "-I", mcp_front.__file__, url], None)
                answer = run.start(service.example, None).wait()
                run.close()
        self.assertTrue(answer.ok, answer.text)
        self.assertEqual(json.loads(answer.text)[service.noun], f"{service.prefix}2")

    def test_no_other_service_uses_its_names(self):
        others = [other for name, other in all_services().items() if name != self.service]
        for what in ("tool", "path", "prefix"):
            self.assertNotIn(getattr(self.new(), what), [getattr(other, what) for other in others])
        self.assertEqual(describe(self.new())["tool"]["name"], self.new().tool)


class GuardTest:
    """Set `guard`, and `expect`: (times it acted twice, times it wrongly refused) for each setup."""

    guard = ""
    expect: dict = {}

    def test_its_file_tells_a_reader_everything(self):
        guard = find(self.guard).GUARD
        for what in ("name", "maker", "home", "licence", "version", "source", "good_at", "remembers"):
            self.assertTrue(getattr(guard, what), f"{what} is empty")
        self.assertIn(guard.kind, (PROXY, LIBRARY, WEB))
        self.assertRegex(guard.source, r"^(pypi:[\w-]+==[\d.]+|git:https://\S+@[0-9a-f]{40})$", "pin the exact version")
        for setup in guard.setups:
            for what in ("how", "caller_must", "docs", "if_nothing_was_saved"):
                self.assertTrue(getattr(setup, what), f"{setup.key}: {what} is empty")
            self.assertTrue(setup.docs.startswith(guard.home.split("/tree/")[0]), "link to the guard's own docs")
            self.assertTrue(
                setup.if_nothing_was_saved.startswith(tuple(AFTER_AN_ERROR)), f"start with {[*AFTER_AN_ERROR]}"
            )
        self.assertEqual(guard.setups[0].key, "default")

    def test_the_published_result_is_the_expected_one(self):
        rows = {row["setup"]: row for row in results.published() if row["guard"] == self.guard}
        self.assertEqual(
            {setup: (row["acted_twice"][0], row["wrongly_refused"][0]) for setup, row in rows.items()}, self.expect
        )
        for setup in find(self.guard).GUARD.setups:
            self.assertEqual(rows[setup.key]["version"], find(self.guard).GUARD.version, "run it again with --save")
            retry = next(o for o in rows[setup.key]["situations"] if o["situation"] == "failed_before_saving")
            went_through = setup.if_nothing_was_saved.startswith("The retry goes through")
            self.assertEqual(retry["verdict"] == "right", went_through, "if_nothing_was_saved doesn't match the run")
