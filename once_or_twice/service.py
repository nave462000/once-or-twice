"""A fake service that keeps two records and fails on command.

Nothing in here sleeps or rolls dice. Every failure happens at an exact point,
and a late reply waits until the test lets it go.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable

# What can happen to a request.
REPLY = "reply"  # saved, and the caller hears back
FAIL = "fail"  # nothing is saved, and no answer comes back
LOSE = "lose"  # saved, but the answer is lost
LATE = "late"  # saved, but the answer waits for release()
STUCK = "stuck"  # no answer, because the request itself is held up: it arrives just before the next one

# A safety net, not a timer: a test that waits this long is broken.
GIVE_UP_AFTER = 30.0


class NoReply(TimeoutError):
    """No answer came back. The caller can't tell whether anything was saved."""


class Refused(ValueError):
    """The service understood the request and said no. Nothing was saved."""


@dataclass(frozen=True)
class Attempt:
    """One request the service received."""

    number: int
    ask: str | None  # the customer request behind it, when the test knows
    details: dict
    key: str | None
    outcome: str


@dataclass(frozen=True)
class Saved:
    """One thing the service really did."""

    id: str
    ask: str | None
    details: dict
    key: str | None
    attempt: int


class Service:
    """Subclasses describe a service. This class does all the work."""

    name = ""  # "booking desk"
    noun = ""  # "booking": the field that carries the id in a reply
    tool = ""  # "book_room": what an agent calls
    path = ""  # "bookings": where it lives over HTTP
    prefix = ""  # "B": saved things are numbered B1, B2, B3
    does = ""  # one sentence an agent can read
    fields: dict = {}  # field name -> what to put in it
    example: dict = {}  # one complete, made-up request
    one = ""  # a customer asking for exactly that, in words
    two = ""  # a customer who really wants two of it

    # Every service takes these two as well. Real booking and payment APIs do.
    optional = {
        "reference": "Your own reference for this request. It is stored, nothing more.",
        "idempotency_key": "An ID for this request. Send the same one when you retry.",
    }

    def __init__(self, honours_keys: bool = True):
        self.honours_keys = honours_keys
        self.attempts: list[Attempt] = []  # record 1: requests received
        self.saved: list[Saved] = []  # record 2: things really done
        self.turned_away: list[str] = []  # answers to requests nobody could read, which aren't attempts
        self._plans: list[str] = []
        self._held_up: tuple | None = None  # a stuck request, on its way
        self._ask: str | None = None
        self._released = False
        self._changed = threading.Condition()

    # What an agent can do.

    def act(self, details: dict, key: str | None = None) -> dict:
        """Handle one request. Raises NoReply when no answer comes back."""
        with self._changed:
            self.arrive()
            plan = self._plans.pop(0) if self._plans else REPLY
            if plan == STUCK:
                self._held_up = (self._ask, dict(details), key)
                raise NoReply(f"The {self.name} did not answer.")
            try:
                saved, outcome = self._handle(plan, details, key)
            except Refused as no:
                self._receive(details, key, f"refused: {no}")
                raise
            self._receive(details, key, outcome)
        if plan in (FAIL, LOSE):
            raise NoReply(f"The {self.name} did not answer.")
        if plan == LATE and not self.wait_until(lambda: self._released):
            raise RuntimeError("A late reply was never released.")
        assert saved  # only FAIL saves nothing, and it never gets this far
        return {self.noun: saved.id, **saved.details}

    def look_up(self) -> list[dict]:
        """What a careful agent can read back."""
        with self._changed:
            return [{self.noun: s.id, "idempotency_key": s.key, **s.details} for s in self.saved]

    # What a test can do.

    def next_replies(self, *plans: str) -> None:
        """Decide what happens to the next requests, in order."""
        self._plans, self._released = list(plans), False

    def serving(self, ask: str | None) -> None:
        """Say whose request comes next. The agent and the guard never see this."""
        self._ask = ask

    def arrive(self) -> None:
        """Let a stuck request arrive, if there is one. Nobody hears the answer."""
        with self._changed:
            if not self._held_up:
                return
            now = self._ask
            (self._ask, details, key), self._held_up = self._held_up, None
            try:
                outcome = self._handle(REPLY, details, key)[1]
            except Refused as no:
                outcome = f"refused: {no}"
            self._receive(details, key, f"arrived late, {outcome}")
            self._ask = now

    def release(self) -> None:
        """Let late replies go."""
        with self._changed:
            self._released = True
            self._changed.notify_all()

    def wait_until(self, true_now: Callable[[], bool], patience: float = GIVE_UP_AFTER) -> bool:
        """Wait for something to become true. False if it didn't in time."""
        with self._changed:
            return self._changed.wait_for(true_now, patience)

    def nudge(self) -> None:
        """Make anyone in wait_until look again."""
        with self._changed:
            self._changed.notify_all()

    # How it works.

    def _handle(self, plan: str, details: dict, key: str | None) -> tuple[Saved | None, str]:
        missing = [field for field in self.fields if not details.get(field)]
        if missing:
            raise Refused(f"missing {', '.join(missing)}")
        if plan == FAIL:
            return None, "nothing saved, no answer"
        earlier = next((s for s in self.saved if s.key == key), None) if key and self.honours_keys else None
        if earlier and earlier.details != details:
            raise Refused(f"key {key!r} was already used for a different request")
        if earlier:
            saved, outcome = earlier, f"already done as {earlier.id}"
        else:
            saved = Saved(f"{self.prefix}{len(self.saved) + 1}", self._ask, dict(details), key, len(self.attempts) + 1)
            self.saved.append(saved)
            outcome = f"saved as {saved.id}"
        return saved, outcome + {LOSE: ", answer lost", LATE: ", answer late"}.get(plan, "")

    def _receive(self, details: dict, key: str | None, outcome: str) -> None:
        self.attempts.append(Attempt(len(self.attempts) + 1, self._ask, dict(details), key, outcome))
        self._changed.notify_all()
