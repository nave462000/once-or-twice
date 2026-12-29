"""What we put every guard through, and how it is scored.

Three retries have a twin: a second order that looks just like it. The guard
gets the same calls in the same order, but the right answer is opposite.

    1  after the first is answered    lost_after_guard     one_after_another
    2  while the first is open        late_reply           both_at_once
    3  from a new run of the agent    restarted            later_run

Hints differ, as they would in real life. An agent that gives up on a call says
so (2), and a crash ends without a goodbye (3). Time is a hint too, but here
the second call always comes at once.

Two more retries have no twin:

    4  the agent gave up, the late answer landed, and then it tried again
    5  the tool reported an error, although the thing was saved

The opposite of 5 is an error with nothing saved (failed_before_saving). Holding
the call is a fair answer to both, so we report what happens and don't score it.
"""

from __future__ import annotations

import re
import tempfile
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from .http_front import serve
from .runs import NO_SIGN, Answer, GuardProblem, Pending
from .service import FAIL, GIVE_UP_AFTER, LATE, LOSE, Service

RIGHT, TWICE, REFUSED, NOT_MADE = "right", "acted twice", "wrongly refused", "not made"


class Agent:
    """A scripted agent. It does as told, and always knows whose request it is working on."""

    def __init__(self, service: Service, open_run: Callable, give_names: bool):
        self.service, self.open_run, self.give_names = service, open_run, give_names
        self.answers: list[Answer] = []
        self.run = open_run()

    def start(self, ask: int) -> Pending:
        self.service.serving(f"request-{ask}")
        return self.run.start(self.service.example, f"request-{ask}" if self.give_names else None)

    def call(self, ask: int) -> Answer:
        self.answers.append(self.start(ask).wait())
        return self.answers[-1]

    def restart(self, suddenly: bool) -> None:
        """Start a new run of the agent. A guard inside the agent restarts with it; a web server doesn't."""
        if self.run.dies_with_the_agent:
            self.run.close(suddenly)
            self.run = self.open_run()

    def start_a_slow_call(self) -> Pending:
        """The service saves it, but the answer has to wait."""
        self.service.next_replies(LATE)
        first = self.start(1)
        if not self.service.wait_until(lambda: first.answer or self.service.attempts):
            raise GuardProblem("the first call never reached the service")
        return first

    def let_the_late_answer_land(self, first: Pending, gave_up: bool) -> None:
        self.service.release()
        self.service.wait_until(lambda: first.answer is not None, NO_SIGN if gave_up else GIVE_UP_AFTER)

    def overlap(self, second_ask: int, give_up: bool) -> None:
        """Make a second call while the first one's answer is still on its way."""
        first = self.start_a_slow_call()
        if give_up:
            self.run.give_up(first)
        second = self.start(second_ask)
        self.run.let_guard_decide(second)
        self.let_the_late_answer_land(first, give_up)
        self.answers += [second.wait()] if give_up else [first.wait(), second.wait()]
        if not self.answers[-1].ok:  # told "busy" or "wait": any agent would try once more
            self.call(second_ask)


# The customer wants one. The agent calls again because it heard nothing.


def lost_after_guard(agent: Agent) -> None:
    agent.call(1)  # the guard hears back, but the agent never does
    agent.call(1)


def late_reply(agent: Agent) -> None:
    agent.overlap(1, give_up=True)


def restarted(agent: Agent) -> None:
    agent.call(1)
    agent.restart(suddenly=True)
    agent.call(1)


def gave_up_first(agent: Agent) -> None:
    first = agent.start_a_slow_call()
    agent.run.give_up(first)
    agent.run.let_guard_decide(first)
    agent.let_the_late_answer_land(first, gave_up=True)
    agent.call(1)


def lost_before_guard(agent: Agent) -> None:
    agent.service.next_replies(LOSE)
    agent.call(1)
    agent.call(1)


# The customer wants two, the same in every detail.


def one_after_another(agent: Agent) -> None:
    agent.call(1)
    agent.call(2)


def both_at_once(agent: Agent) -> None:
    agent.overlap(2, give_up=False)


def later_run(agent: Agent) -> None:
    agent.call(1)
    agent.restart(suddenly=False)
    agent.call(2)


# Not scored. Nothing was saved the first time, and no guard could know that.


def failed_before_saving(agent: Agent) -> None:
    agent.service.next_replies(FAIL)
    agent.call(1)
    agent.call(1)


@dataclass(frozen=True)
class Situation:
    play: Callable[[Agent], None]
    wants: int
    says: str

    @property
    def key(self) -> str:
        return self.play.__name__


RETRIES = [
    Situation(lost_after_guard, 1, "The guard's answer never reached the agent"),
    Situation(late_reply, 1, "The agent tried again before the late answer landed"),
    Situation(restarted, 1, "The agent was killed, started again and redid the step"),
    Situation(gave_up_first, 1, "The agent gave up, the answer landed, then it tried again"),
    Situation(lost_before_guard, 1, "The tool reported an error, although it was saved"),
]
WANTED = [
    Situation(one_after_another, 2, "One after the other"),
    Situation(both_at_once, 2, "Both at the same moment"),
    Situation(later_run, 2, "The second straight away, in a new run"),
]
NOTHING_SAVED = Situation(failed_before_saving, 1, "The tool reported an error, and nothing was saved")
ALL = [*RETRIES, *WANTED, NOTHING_SAVED]


@dataclass(frozen=True)
class Outcome:
    """What happened in one situation."""

    situation: str
    wanted: int
    saved: int
    verdict: str
    told: str  # what the agent heard at the end, summed up
    answers: tuple[str, ...]  # and every answer in full, so anyone can check


@dataclass
class Score:
    """Two scores. They are never added up."""

    outcomes: list[Outcome] = field(default_factory=list)

    def _count(self, situations: list[Situation], verdict: str) -> tuple[int, int]:
        keys = {s.key for s in situations}
        return sum(o.situation in keys and o.verdict == verdict for o in self.outcomes), len(keys)

    @property
    def acted_twice(self) -> tuple[int, int]:
        return self._count(RETRIES, TWICE)

    @property
    def wrongly_refused(self) -> tuple[int, int]:
        return self._count(WANTED, REFUSED)

    def of(self, key: str) -> Outcome:
        return next(o for o in self.outcomes if o.situation == key)


def judge(situation: Situation, service: Service) -> str:
    """Compare what was saved with what the customer asked for, one request at a time.

    Totals aren't enough. A guard that lets the retry through and then blocks
    the second request ends up with the right number for the wrong reasons.
    """
    done = Counter(saved.ask for saved in service.saved)
    asked = [f"request-{n + 1}" for n in range(situation.wants)]
    if any(done[ask] > 1 for ask in asked):
        return TWICE
    if all(done[ask] == 1 for ask in asked):
        return RIGHT
    return NOT_MADE if situation is NOTHING_SAVED else REFUSED


def tell(service: Service, answers: list[Answer]) -> str:
    """Sum up what the agent heard in the end."""
    last = answers[-1]
    if not last.ok:
        return f"error: {' '.join(last.text.split())[:300]}"
    if not service.saved:
        return "success, although nothing was saved"
    ids = re.findall(rf"\b{service.prefix}\d+\b", last.text)
    first = service.saved[0]
    if not ids or ids[-1] != first.id or first.attempt != 1:
        return "a normal answer"
    busy = "an error at first, then " if len(answers) == 3 else ""
    original = next((answer for answer in answers[:-1] if answer.ok), None)
    if original is None:
        return f"{busy}{first.id} again"
    if last.words != original.words:
        return f"{busy}{first.id} again, marked as a repeat"
    if last.extras != original.extras:
        return f"{busy}{first.id} again, marked as a repeat only in data around the text"
    return f"{busy}{first.id} again, with nothing to say it was a repeat"


def play(situation: Situation, make_service: Callable[[], Service], open_guard: Callable, give_names: bool) -> Outcome:
    """Run one situation from a clean start. `open_guard(service, url, folder)` starts one run."""
    service = make_service()
    with tempfile.TemporaryDirectory(prefix="once-or-twice-") as folder, serve(service) as url:
        try:
            agent = Agent(service, lambda: open_guard(service, url, Path(folder)), give_names)
            try:
                situation.play(agent)
            finally:
                service.release()
                agent.run.close()
        finally:
            getattr(open_guard, "finish", lambda: None)()
        if situation is not NOTHING_SAVED and not service.saved:
            raise GuardProblem(f"nothing was ever booked: {agent.answers[0].text[:500]}")
        heard = [replace(answer, text=answer.text.replace(folder, "FOLDER")) for answer in agent.answers]
        return Outcome(
            situation.key,
            situation.wants,
            len(service.saved),
            judge(situation, service),
            tell(service, heard),
            tuple(answer.text[:600] for answer in heard),
        )
