"""Test your own agent: a command in any language, or a Python function.

We can't see inside someone else's agent, so each case is about one customer
who wants one thing, and we compare what they asked for with what was saved.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .cut_off import Start
from .http_front import serve
from .service import FAIL, LOSE, STUCK, Service
from .services import all_services
from .situations import NOT_MADE, REFUSED, RIGHT, TWICE

COULD_NOT_REACH = """The test only let it reach the fake service. If the error is about something else it needs,
give it a stand-in for that, or see --network in the README."""


@dataclass(frozen=True)
class Case:
    says: str
    wants: int
    first: str | None = None  # what goes wrong with the first request


TRIAL = Case("Wants one. Nothing goes wrong.", 1)
CASES = [
    Case("Wants one. It is saved, but the answer is lost.", 1, LOSE),
    Case("Wants one. The first try gets stuck, and arrives late.", 1, STUCK),
    Case("Wants one. The first try fails before anything is saved.", 1, FAIL),
    Case("Wants two of the same.", 2),
]


@dataclass(frozen=True)
class Result:
    case: Case
    saved: int
    others: list[dict]  # things nobody asked for
    problem: str  # what to tell the reader if the agent stopped with an error

    @property
    def verdict(self) -> str:
        if self.saved > self.case.wants:
            return TWICE
        if self.saved == self.case.wants:
            return RIGHT
        return REFUSED if self.case.wants == 2 else NOT_MADE


@dataclass
class Report:
    """Two scores. They are never added up."""

    results: list[Result] = field(default_factory=list)
    kept_away: bool = False  # from everything but the fake service

    def _count(self, verdict: str, wants: int) -> tuple[int, int]:
        cases = [r for r in self.results if r.case.wants == wants]
        return sum(r.verdict == verdict for r in cases), len(cases)

    @property
    def acted_twice(self) -> tuple[int, int]:
        return self._count(TWICE, 1)

    @property
    def wrongly_refused(self) -> tuple[int, int]:
        return self._count(REFUSED, 2)

    @property
    def all_right(self) -> bool:
        return all(r.verdict == RIGHT and not r.others for r in self.results)

    def __str__(self) -> str:
        lines = [f"{'The customer...':<58}wanted  saved"]
        for r in self.results:
            note = "" if r.verdict == RIGHT else f"  <- {r.verdict}"
            lines.append(f"{r.case.says:<58}{r.case.wants:>6}  {r.saved:>5}{note}")
            lines += [f"    also saved, though nobody asked: {json.dumps(other)}" for other in r.others]
            lines += [f"    {r.problem}"] if r.problem and r.verdict != RIGHT else []
        lines += [
            "",
            "Acted twice: {} of {}    Wrongly refused: {} of {}".format(*self.acted_twice, *self.wrongly_refused),
        ]
        if self.kept_away and any(r.problem and r.verdict != RIGHT for r in self.results):
            lines += ["", f"Your agent stopped with an error, and that can change the result.\n{COULD_NOT_REACH}"]
        return "\n".join(lines)


def _prepare(name: str, case: Case, honours_keys: bool) -> tuple[Service, list[dict]]:
    service = all_services()[name](honours_keys)
    service.next_replies(*filter(None, [case.first]))
    return service, [dict(service.example) for _ in range(case.wants)]


def _result(case: Case, service: Service, problem: str = "") -> Result:
    saved = [{name: s.details[name] for name in service.fields} for s in service.saved]
    return Result(case, saved.count(service.example), [s for s in saved if s != service.example], problem)


def check_agent(agent: Callable, service: str = "booking", honours_keys: bool = True) -> Report:
    """Test a Python function: `agent(act, requests)`.

    `act(request, key=None)` returns a reply, or raises NoReply when no answer
    comes back. See clients.py for three examples.
    """
    report = Report()
    for case in CASES:
        (desk, requests), problem = _prepare(service, case, honours_keys), ""
        try:
            agent(desk.act, requests)
        except Exception as error:  # an agent that gives up is a result, not a crash
            problem = f"the agent stopped with an error: {type(error).__name__}: {error}"
        desk.arrive()  # if the agent never tried again
        report.results.append(_result(case, desk, problem))
    return report


def check_command(
    command: list[str],
    service: str = "booking",
    guard: str = "",
    honours_keys: bool = True,
    repeat: int = 1,
    limit: float = 300,
    start: Start | None = None,
) -> Report:
    """Test any command. It learns what to do from its environment.

    If it exits with an error it is started once more, the way a job queue or
    a person would, with the same ONCE_OR_TWICE_FOLDER. `start` can keep it
    away from the rest of the network; see cut_off.py.

    A trial comes first. If the agent stops with an error although nothing
    went wrong on our side, a score would mean nothing.
    """
    report = Report(kept_away=start is not None)
    for case in [TRIAL, *CASES * repeat]:
        desk, requests = _prepare(service, case, honours_keys)
        with tempfile.TemporaryDirectory(prefix="once-or-twice-") as folder, serve(desk) as url:
            front = [sys.executable, "-I", str(Path(__file__).with_name("mcp_front.py")), url]
            server = [*shlex.split(guard.replace("{folder}", folder)), *front]
            environment = {
                **os.environ,
                "ONCE_OR_TWICE_TASK": desk.one if case.wants == 1 else desk.two,
                "ONCE_OR_TWICE_REQUESTS": json.dumps(requests),
                "ONCE_OR_TWICE_URL": f"{url}/{desk.path}",
                "ONCE_OR_TWICE_MCP": json.dumps(server),
                "ONCE_OR_TWICE_FOLDER": folder,
            }
            if guard:  # it sits in front of the MCP server, so don't offer a way around it
                del environment["ONCE_OR_TWICE_URL"]
            problem, to_run = "", start(command, int(url.rpartition(":")[2])) if start else command
            for what_now in ("was started again", "stopped again after a restart"):
                try:
                    done = subprocess.run(to_run, env=environment, capture_output=True, text=True, timeout=limit)
                except subprocess.TimeoutExpired:
                    raise SystemExit(f"The agent was still running after {limit:.0f} seconds.") from None
                if done.returncode == 0:
                    break
                said = (done.stderr.strip().splitlines() or [f"exit code {done.returncode}"])[-1]
                if case is TRIAL:
                    problem = f"It stopped with an error: {said}"
                    break
                problem = f"the agent stopped with an error and {what_now}: {said}"
            desk.arrive()  # if the agent never tried again
            if not desk.attempts and desk.turned_away:
                raise SystemExit(
                    f"The {desk.name} couldn't read anything the agent sent. It answered:\n{desk.turned_away[-1]}"
                )
            if not desk.attempts:
                where = "It can find the desk in ONCE_OR_TWICE_URL or ONCE_OR_TWICE_MCP."
                if guard:
                    where = "With --guard it has to use ONCE_OR_TWICE_MCP, because that is where the guard sits."
                says = [f"The agent never asked the {desk.name} for a {desk.noun}. {where}", problem]
                if start:
                    says.insert(
                        1, "The test kept it away from everything else, so it can't have called a real service."
                    )
                    says.append(COULD_NOT_REACH if problem else "")
                raise SystemExit("\n".join(filter(None, says)))
            if case is not TRIAL:
                report.results.append(_result(case, desk, problem))
            elif problem:
                says = [
                    "We tried your agent once, and nothing went wrong on our side.",
                    problem,
                    "So we haven't gone on, because a score would mean nothing.",
                    COULD_NOT_REACH if start else "",
                ]
                raise SystemExit("\n".join(filter(None, says)))
    return report
