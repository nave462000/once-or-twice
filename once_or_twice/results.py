"""The published results, and how to tell if a new run agrees with them."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import situations
from .guards import Opener, Setup, find
from .service import Service
from .services import all_services

FILE = Path(__file__).parent.parent / "results" / "results.json"
ABOUT = "Written by `python3 -m once_or_twice reproduce all --save`. Please don't edit it by hand."


def every_situation(opener: Opener, setup: Setup, service: type[Service]) -> list[situations.Outcome]:
    def fresh() -> Service:
        return service(setup.service_honours_keys)

    return [situations.play(situation, fresh, opener, setup.names) for situation in situations.ALL]


def run_guard(name: str, repeat: int, service: str = "booking") -> list[dict]:
    """Put each setup of one guard through every situation, `repeat` times."""
    rows = []
    for setup in find(name).GUARD.setups:
        opener = Opener(name, setup)
        runs = [every_situation(opener, setup, all_services()[service]) for _ in range(repeat)]
        seen = {tuple((o.situation, o.verdict, o.saved, o.told.split(":")[0]) for o in run) for run in runs}
        if len(seen) > 1:
            raise SystemExit(f"{name}, {setup.key}: the runs didn't agree, so there is no result.\n{seen}")
        score = situations.Score(runs[0])
        rows.append(
            {
                "guard": name,
                "setup": setup.key,
                "version": find(name).GUARD.version,
                "date": datetime.now(timezone.utc).date().isoformat(),
                "runs": repeat,
                "acted_twice": list(score.acted_twice),
                "wrongly_refused": list(score.wrongly_refused),
                "situations": [{**vars(o), "answers": list(o.answers)} for o in score.outcomes],
            }
        )
    return rows


def setup_of(row: dict) -> Setup:
    """The setup a row is about."""
    return next(setup for setup in find(row["guard"]).GUARD.setups if setup.key == row["setup"])


def published() -> list[dict]:
    return json.loads(FILE.read_text())["rows"] if FILE.exists() else []


def save(rows: list[dict]) -> None:
    """Put these rows in place of the old ones for the same guards."""
    new = {row["guard"] for row in rows}
    kept = [row for row in published() if row["guard"] not in new]
    ordered = sorted(kept + rows, key=lambda row: (row["guard"] != "none", row["guard"]))
    FILE.write_text(json.dumps({"about": ABOUT, "rows": ordered}, indent=1) + "\n")


def compare(rows: list[dict]) -> tuple[bool, str]:
    """Does this run agree with what we published?"""

    def verdicts(some: list[dict]) -> dict:
        return {(row["setup"], o["situation"]): o["verdict"] for row in some for o in row["situations"]}

    old = [row for row in published() if row["guard"] == rows[0]["guard"]]
    if not old:
        return True, "There is no published result to compare with."
    was, now = verdicts(old), verdicts(rows)
    changed = [
        f"{', '.join(at)}: was {was.get(at)}, now {now.get(at)}" for at in {**was, **now} if was.get(at) != now.get(at)
    ]
    if changed:
        return False, f"DIFFERENT from the published result of {old[0]['date']}:\n  " + "\n  ".join(changed)
    return True, f"The same as the published result of {old[0]['date']}."


def show(rows: list[dict]) -> str:
    """The rows for a terminal."""
    lines = []
    for row in rows:
        scores = "acted twice {} of {}, wrongly refused {} of {}".format(*row["acted_twice"], *row["wrongly_refused"])
        label = setup_of(row).label
        lines += [f"{row['guard']}, {label[0].lower()}{label[1:]}: {scores}", ""]
        for heading, group in (
            ("The customer wants one, but the agent calls again:", situations.RETRIES),
            ("The customer wants two of the same:", situations.WANTED),
            ("Not scored:", [situations.NOTHING_SAVED]),
        ):
            lines.append(f"  {heading}")
            for situation in group:
                o = next(o for o in row["situations"] if o["situation"] == situation.key)
                lines.append(f"    {situation.says:<60} wanted {o['wanted']}, saved {o['saved']}  {o['verdict']}")
                if o["verdict"] != situations.RIGHT:
                    lines.append(f"      the agent heard: {o['told'][:150]}")
        lines.append("")
    return "\n".join(lines)
