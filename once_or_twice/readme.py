"""The table in README.md. A test keeps it in step with the results."""

from __future__ import annotations

from .guards import find
from .page import day
from .results import setup_of

HEAD = """| Guard | Without IDs: acted twice | Without IDs: wrongly refused | With IDs: acted twice | With IDs: wrongly refused |
|---|---|---|---|---|"""


def scores(rows: list[dict], missing: str) -> list[str]:
    """Four cells: without and with IDs, how often it acted twice and how often it wrongly refused."""
    cells = []
    for ids in (False, True):
        some = [row for row in rows if setup_of(row).ids == ids]
        for score in ("acted_twice", "wrongly_refused"):
            said = ["{} of {}".format(*row[score]) for row in some]
            if len(set(said)) > 1:  # two setups with IDs: say which is which
                said[1:] = [f"{setup_of(row).label}: {text}" for row, text in zip(some[1:], said[1:])]
            cells.append(". ".join(dict.fromkeys(said)) or missing)
    return cells


def table(rows: list[dict]) -> str:
    """A small version of the results table, with its caveat in it."""
    lines = []
    for name in dict.fromkeys(row["guard"] for row in rows):
        guard, some = find(name).GUARD, [row for row in rows if row["guard"] == name]
        if guard.home:
            lines.append([f"[{guard.name}]({guard.home})", *scores(some, "needs an ID")])
        else:  # no guard, and two different booking desks
            titles = ("No guard", "No guard, but the booking desk checks IDs itself")
            lines += [[title, *scores([row], "not tested")] for title, row in zip(titles, some)]
    dates = " and ".join(sorted({day(row["date"]) for row in rows}))
    caveat = (
        f"*Checked {dates} with scripted agents that never lose an ID. A real AI model might lose one. Not a ranking.*"
    )
    return "\n".join([HEAD, *(f"| {' | '.join(cells)} |" for cells in lines), f"| {caveat} | | | | |"])
