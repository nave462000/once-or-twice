"""Test your own agent: a command in any language, or a Python function.

We can't see inside someone else's agent, so each case is about one customer
who wants one thing, and we compare what they asked for with what was saved.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from .cut_off import CutOff
from .http_front import serve
from .service import FAIL, LOSE, STUCK, Service
from .services import all_services
from .situations import NOT_MADE, REFUSED, RIGHT, TWICE

A_DAY = r"\d{4}-\d\d-\d\d"


@dataclass(frozen=True)
class Case:
    says: str
    wants: int
    goes_wrong: tuple[str, ...] = ()  # with the first requests, one after the other


# What programs print, in many languages, when they weren't allowed to do something or couldn't get there.
MISSED = re.compile(
    r"permission denied|operation not permitted|access to the path .* denied|accessdenied|read-only file system"
    r"|write a readonly database|unable to open database|cross-device link|network is unreachable|could not resolve"
    r"|name or service not known|failure in name resolution|nodename nor servname"
    r"|\b(EACCES|EPERM|EROFS|EXDEV|ENETUNREACH)\b|getaddrinfo (ENOTFOUND|EAI_AGAIN)",
    re.IGNORECASE,
)

HELP = """Your agent has to be changed before it can book at the fake desk. A coding assistant, such as Claude Code,
Codex or Cursor, can do that for you, in a copy. This prints a prompt for it:
    python3 -m once_or_twice prompt"""

TRIAL = Case("Wants one. Nothing goes wrong.", 1)


def _cases(lose: int) -> list[Case]:
    lost = "1 answer is" if lose == 1 else f"{lose} answers in a row are"
    return [
        Case("Wants one. It is saved, but the answer is lost.", 1, (LOSE,)),
        Case("Wants one. The first try gets stuck, and arrives late.", 1, (STUCK,)),
        Case("Wants one. The first try fails before anything is saved.", 1, (FAIL,)),
        # Many agents try again in two places, first in their code and then because the AI model asks for it.
        Case(f"Wants one. It is saved, but {lost} lost.", 1, (LOSE,) * lose),
        Case("Wants two of the same.", 2),
    ]


CASES = _cases(3)


@dataclass(frozen=True)
class Result:
    case: Case
    saved: int
    others: list[dict]  # things nobody asked for
    problem: str  # what to tell the reader if the agent stopped with an error
    received: tuple[str, ...] = ()  # every request that reached the service, and what came of it

    @property
    def verdict(self) -> str:
        if self.saved > self.case.wants:
            return TWICE
        if self.saved == self.case.wants:
            return RIGHT
        return REFUSED if self.case.wants == 2 else NOT_MADE

    @property
    def note(self) -> str:
        if self.verdict != RIGHT:
            return f"  <- {self.verdict}"
        if not self.problem:
            return ""
        return "  (after a restart)" if "was started again" in self.problem else "  (but it stopped with an error)"

    @property
    def details(self) -> list[str]:
        """What the reader needs to see if something isn't right."""
        others = [f"also saved, though nobody asked: {json.dumps(other)}" for other in self.others]
        return [f"    {line}" for line in (*others, *self.received)]


@dataclass
class Report:
    """Two scores. They are never added up."""

    results: list[Result] = field(default_factory=list)
    reach: str = ""  # what the agent could reach, and what it asked for in vain
    in_doubt: bool = False  # a perfect score wouldn't prove anything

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
        return not self.in_doubt and all(r.verdict == RIGHT and not r.others for r in self.results)

    def __str__(self) -> str:
        lines = [f"{'The customer...':<58}wanted  saved"]
        for r in self.results:
            lines.append(f"{r.case.says:<58}{r.case.wants:>6}  {r.saved:>5}{r.note}")
            if r.verdict != RIGHT or r.others:
                lines += [*r.details, *([f"    {r.problem}"] if r.problem else [])]
        lines += [
            "",
            "Acted twice: {} of {}    Wrongly refused: {} of {}".format(*self.acted_twice, *self.wrongly_refused),
        ]
        lines += ["", self.reach] if self.reach else []
        return "\n".join(lines)


def _prepare(name: str, case: Case, honours_keys: bool) -> tuple[Service, list[dict]]:
    service = all_services()[name](honours_keys)
    _make_it_soon(service)
    service.next_replies(*case.goes_wrong)
    return service, [dict(service.example) for _ in range(case.wants)]


def _make_it_soon(service: Service) -> None:
    """Many agents refuse a day that is over, or too far ahead. So any day in the example becomes a Thursday in two to
    three weeks. The guards' results are published, so their tests always use the same day."""
    today = date.today()
    day = str(today + timedelta(days=21 - (today.weekday() - 3) % 7))
    service.example = {name: re.sub(A_DAY, day, value) for name, value in service.example.items()}
    service.one, service.two = re.sub(A_DAY, day, service.one), re.sub(A_DAY, day, service.two)


def _result(case: Case, service: Service, problem: str = "") -> Result:
    saved = [{name: s.details[name] for name in service.fields} for s in service.saved]
    others = [s for s in saved if s != service.example]
    return Result(case, saved.count(service.example), others, problem, tuple(_received(service)))


def _received(service: Service) -> list[str]:
    """Each request and what came of it. If there are many, the first few and those that saved something."""
    lines = [f"request {a.number}, {_short(a.key)}: {a.outcome[:100]}" for a in service.attempts]
    if len(lines) > 6:
        shown = lines[:5] + [line for line in lines[5:] if " saved as " in line][:5]
        lines = [*shown, f"and {len(lines) - len(shown)} more"] if len(shown) < len(lines) else lines
    if service.turned_away:
        number, answer = len(service.turned_away), service.turned_away[-1][:100]
        lines.append(f"{number} more that the {service.name} couldn't read. It answered: {answer}")
    return lines


def _short(key: object) -> str:
    """An ID can be anything, even with a line break in it. Long ones often differ only in the middle or at the end."""
    if not key:
        return "without an ID"
    shown = repr(str(key))[1:-1]
    return f"ID {shown}" if len(shown) <= 100 else f"ID {shown[:48]}...{shown[-48:]}"


def check_agent(agent: Callable, service: str = "booking", honours_keys: bool = True, lose: int = 3) -> Report:
    """Test a Python function: `agent(act, requests)`.

    `act(request, key=None)` returns a reply, or raises NoReply when no answer
    comes back. See clients.py for three examples. For the fourth customer, the
    first `lose` answers are lost.
    """
    report = Report()
    for case in _cases(lose):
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
    cut_off: CutOff | None = None,
    lose: int = 3,
) -> Report:
    """Test any command. It learns what to do from its environment.

    First comes a trial: one customer, and nothing goes wrong. If the agent
    doesn't make exactly one booking even then, or stops with an error, a score
    would mean nothing.

    After that, an agent that stops with an error is started once more, the way
    a job queue or a person would, with the same ONCE_OR_TWICE_FOLDER.

    Without `cut_off`, the agent can reach everything that you can. For the
    fourth customer, the first `lose` answers are lost.
    """
    report, host = Report(), cut_off.desk if cut_off else "127.0.0.1"
    for case in [TRIAL, *_cases(lose) * repeat]:
        desk, requests = _prepare(service, case, honours_keys)
        with _folders() as (folder, temporary), serve(desk, host=host) as url:
            environment, to_run = _environment(desk, case, requests, url, folder, guard), command
            if cut_off:
                ours = os.path.dirname(folder)  # some agents remove the folder itself when they are done
                to_run = cut_off.start(command, int(url.rpartition(":")[2]), ours)
                environment |= {**cut_off.environment, **_for_temporary_files(temporary)}
            problem = ""
            for what_now in ("was started again", "stopped again after a restart"):
                said, last_words = _run(to_run, environment, limit, case, cut_off)
                if not said:
                    break
                if case is TRIAL:
                    problem = "\n".join(filter(None, [f"It stopped with an error: {said}", last_words]))
                    break
                problem = f"the agent stopped with an error and {what_now}: {said}"
            desk.arrive()  # if the agent never tried again
            if not desk.attempts:
                raise SystemExit(_never_asked(desk, guard, problem or last_words, cut_off))
            result = _result(case, desk, problem)
            if case is not TRIAL:
                report.results.append(result)
            elif problem or result.verdict != RIGHT or result.others:
                tried = ["We tried your agent once, and nothing went wrong on our side.", problem or last_words]
                if result.verdict != RIGHT or result.others:
                    made = {0: "none was", 1: "something else was"}.get(len(desk.saved), f"{len(desk.saved)} were")
                    tried.append(f"The customer wanted one, but {made} saved:")
                    tried += [f"    wanted: {json.dumps(desk.example)}"] if result.others else []
                    tried += result.details
                raise SystemExit(
                    _explain(*tried, "So we haven't gone on, because a score would mean nothing.", cut_off=cut_off)
                )
    if cut_off:
        report.reach = cut_off.note()
        report.in_doubt = cut_off.in_doubt()
    return report


@contextmanager
def _folders() -> Iterator[tuple[str, str]]:
    """Two for each customer: one where the agent can keep things, and one for temporary files."""
    ours = tempfile.mkdtemp(prefix="once-or-twice-")
    kept, temporary = (tempfile.mkdtemp(prefix=what, dir=ours) for what in ("kept-", "temporary-"))
    try:
        yield kept, temporary
    finally:
        # A program that the agent left behind may still write in there. Under another name, it no longer finds it.
        with suppress(OSError):  # but the agent may have moved it away itself
            os.rename(ours, f"{ours}-gone")
        shutil.rmtree(f"{ours}-gone", ignore_errors=True)


def _environment(desk: Service, case: Case, requests: list[dict], url: str, folder: str, guard: str) -> dict:
    front = [sys.executable, "-I", str(Path(__file__).with_name("mcp_front.py")), url]
    server = [*shlex.split(guard.replace("{folder}", folder)), *front]
    environment = {
        **os.environ,
        "ONCE_OR_TWICE_TASK": desk.one if case.wants == 1 else desk.two,
        "ONCE_OR_TWICE_REQUESTS": json.dumps(requests),
        "ONCE_OR_TWICE_URL": f"{url}/{desk.path}",
        "ONCE_OR_TWICE_MCP": json.dumps(server),
        "ONCE_OR_TWICE_MCP_URL": f"{url}/mcp",
        "ONCE_OR_TWICE_FOLDER": folder,
        "PYTHONUNBUFFERED": "1",  # otherwise, what a Python agent printed is lost when we have to stop it
    }
    ours = Path(sys.prefix, "bin")
    if "UV" in os.environ and os.environ.get("VIRTUAL_ENV") != sys.prefix:
        # Started with uvx, "python3" would mean our Python, which doesn't have your agent's packages. So it goes last.
        others = [place for place in os.environ.get("PATH", "").split(os.pathsep) if Path(place) != ours]
        environment["PATH"] = os.pathsep.join([*others, str(ours)])
    if guard:  # it sits in front of the MCP server, so don't offer a way around it
        del environment["ONCE_OR_TWICE_URL"], environment["ONCE_OR_TWICE_MCP_URL"]
    return environment


def _for_temporary_files(folder: str) -> dict[str, str]:
    """Most programs look at one of the first three. Java and zsh don't."""
    java = f'{os.environ.get("JAVA_TOOL_OPTIONS", "")} "-Djava.io.tmpdir={folder}"'.strip()
    return {"TMPDIR": folder, "TMP": folder, "TEMP": folder, "TMPPREFIX": f"{folder}/zsh", "JAVA_TOOL_OPTIONS": java}


def _run(command: list[str], environment: dict, limit: float, case: Case, cut_off: CutOff | None) -> tuple[str, str]:
    """Start the agent and wait for it. Returns what went wrong, if anything, and the last lines it printed, unless
    they would only say the same."""
    try:
        done = subprocess.run(command, env=environment, stdin=subprocess.DEVNULL, capture_output=True, timeout=limit)
    except subprocess.TimeoutExpired as slow:
        still = f"The agent was still running after {limit:.0f} seconds."
        why = f"It ended by itself when nothing went wrong, but not with this customer:\n    {case.says}\n"
        why += "If it only waits long between its tries, shorten the waits in your copy."
        if case is TRIAL:
            why = "The command has to end by itself. If your agent is a server, start a small script instead that\n"
            why += "calls the function behind it once."
        raise SystemExit(_explain(still, why, _last_words(slow.stdout, slow.stderr), cut_off=cut_off)) from None
    last_words = _last_words(done.stdout, done.stderr)
    if cut_off:
        missed = _missed(_lines(done.stdout) + _lines(done.stderr))
        cut_off.missed = list(dict.fromkeys(cut_off.missed + missed))[:3]
    if done.returncode == 0:
        return "", last_words
    lines = [line.strip(" \t|+-") for line in _lines(done.stderr)]
    lines = [line for line in lines if line and not re.match(r"at \S+\(|exit status \d+$", line)]  # as in Java and Go
    errors = [line for line in lines if re.search(r"(Error|Exception)\b|\bErrno\b", line)]
    return (errors or lines or [f"exit code {done.returncode}"])[-1], "" if errors else last_words


def _missed(lines: list[str]) -> list[str]:
    """Those that say that something wasn't allowed or out of reach. Of long ones, the part that says it."""
    found = filter(None, map(MISSED.search, lines))
    return [one.string[max(0, one.end() - 80) if len(one.string) > 160 else 0 :][:160].strip() for one in found]


def _last_words(*printed: bytes | None) -> str:
    """Some agents catch their own errors and only write them down."""
    lines = [f"    {line[:160]}" for text in printed for line in _lines(text)[-5:]]
    return "\n".join(["The last lines it printed:", *lines]) if lines else "It printed nothing."


def _lines(printed: bytes | None) -> list[str]:
    """In whatever language, but without colours, empty lines, and what Java says about our own option."""
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", (printed or b"").decode(errors="replace"))
    return [line for line in text.splitlines() if line.strip() and not line.startswith("Picked up JAVA_TOOL_OPTIONS")]


def _never_asked(desk: Service, guard: str, problem: str, cut_off: CutOff | None) -> str:
    if desk.turned_away:
        return f"The {desk.name} couldn't read anything the agent sent. It answered:\n{desk.turned_away[-1]}"
    where = "It can find the desk in ONCE_OR_TWICE_URL, ONCE_OR_TWICE_MCP or ONCE_OR_TWICE_MCP_URL."
    if guard:
        where = "With --guard it has to use ONCE_OR_TWICE_MCP, because that is where the guard sits."
    said = _explain(f"The agent never asked the {desk.name} for a {desk.noun}. {where}", problem, cut_off=cut_off)
    return said if guard else f"{said}\n\n{HELP}"


def _explain(*lines: str, cut_off: CutOff | None) -> str:
    said = "\n".join(filter(None, lines))
    if cut_off:
        cut_off.missed = [line for line in cut_off.missed if line not in said]  # once is enough
    return f"{said}\n\n{cut_off.note(no_score=True)}" if cut_off else said
