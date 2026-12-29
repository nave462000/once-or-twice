"""The part of README.md that must match the results. A test keeps them in step."""

from __future__ import annotations

from .guards import find
from .page import day
from .results import setup_of

HEAD = """| Guard | Without names: acted twice | Without names: wrongly refused | With names: acted twice | With names: wrongly refused |
|---|---|---|---|---|"""


def table(rows: list[dict]) -> str:
    """A small version of the results table, with its caveat in it."""
    lines = [HEAD]
    for name in dict.fromkeys(row["guard"] for row in rows):
        guard = find(name).GUARD
        cells = [
            f"[{guard.name}]({guard.home})" if guard.home else "No guard. On the right, the desk itself honours names"
        ]
        for names in (False, True):
            some = [row for row in rows if row["guard"] == name and setup_of(row).names == names]
            for score in ("acted_twice", "wrongly_refused"):
                said = ["{} of {}".format(*row[score]) for row in some]
                if len(set(said)) > 1:  # two setups with names: say which is which
                    said[1:] = [f"{setup_of(row).label}: {text}" for row, text in zip(some[1:], said[1:])]
                cells.append(". ".join(dict.fromkeys(said)) or "won't run without")
        lines.append(f"| {' | '.join(cells)} |")
    dates = " and ".join(sorted({day(row["date"]) for row in rows}))
    caveat = f"*Checked {dates} with scripted callers that never lose a name. A real model might. Not a ranking.*"
    return "\n".join([*lines, f"| {caveat} | | | | |"])
