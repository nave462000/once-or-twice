"""Builds results/index.html from results/results.json."""

from __future__ import annotations

from datetime import date
from html import escape
from pathlib import Path
from string import Template

from . import results
from .guards import Guard, Setup, find
from .results import setup_of
from .situations import NOTHING_SAVED, REFUSED, RETRIES, RIGHT, TWICE, WANTED

PAGE = results.FILE.with_name("index.html")
NUMBERS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]

# How a guard's `if_nothing_was_saved` can start, and what the table says for it.
AFTER_AN_ERROR = {
    "The retry goes through": "let through",
    "The retry is held": "held",
    "The retry is refused": "refused",
    "The retry gets": "given the old error",
}


def day(iso: str) -> str:
    when = date.fromisoformat(iso)
    return f"{when.day} {when:%B %Y}"


def outcome(row: dict, key: str) -> dict:
    return next(o for o in row["situations"] if o["situation"] == key)


def findings(rows: list[dict]) -> dict[str, str]:
    """The numbers in the headline. Stops if the rows no longer say what the page says."""

    def must(true: bool, what: str) -> None:
        if not true:
            raise SystemExit(f"{what} The page says otherwise: rewrite it.")

    guards = [row for row in rows if row["guard"] != "none"]
    without = [row for row in guards if not setup_of(row).ids]
    with_ids = [row for row in guards if setup_of(row).ids]
    clean = [row for row in with_ids if row["acted_twice"][0] == 0]
    desk = next(row for row in rows if row["guard"] == "none" and setup_of(row).ids)
    for row in without:
        for retry, wanted in zip(RETRIES, WANTED):
            wrong = (outcome(row, retry.key)["verdict"] == TWICE) + (outcome(row, wanted.key)["verdict"] == REFUSED)
            must(wrong == 1, f"{row['guard']} got {wrong} sides of a pair wrong.")
    for row in with_ids:
        must(row["wrongly_refused"][0] == 0, f"{row['guard']} refused a second order that had its own ID.")
    for row in clean:
        must(outcome(row, NOTHING_SAVED.key)["verdict"] != RIGHT, f"{row['guard']} let a retry through after an error.")
    must(all(o["verdict"] == RIGHT for o in desk["situations"]), "The desk that checks IDs itself made a mistake.")
    ever = {row["guard"] for row in with_ids if row["acted_twice"][0]}
    never = {row["guard"] for row in with_ids} - ever
    must(ever & {row["guard"] for row in clean} == {"idempotency-lab"}, "Another guard acted twice in only one setup.")
    must(ever - {row["guard"] for row in clean} == {"fessup"}, "Another guard acted twice with IDs.")

    return {
        "without": NUMBERS[len({row["guard"] for row in without})],
        "never": NUMBERS[len(never)],
        "Never": NUMBERS[len(never)].capitalize(),
        "retries": str(len(RETRIES)),
        "wanted": str(len(WANTED)),
    }


def marks(row: dict, situations: list, mistake: str, kind: str) -> str:
    wrong = [outcome(row, s.key)["verdict"] == mistake for s in situations]
    circles = "".join(
        f'<i class="{"wrong" if bad else "fine"}" title="{escape(s.says)}: {"wrong" if bad else "right"}">{n}</i>'
        for n, (s, bad) in enumerate(zip(situations, wrong), 1)
    )
    return (
        f'<td class="score {kind}"><span class="marks" aria-hidden="true">{circles}</span>'
        f'<span class="count"><b>{sum(wrong)}</b> of {len(wrong)}</span></td>'
    )


def after_an_error(setup: Setup) -> str:
    """What a retry gets when nothing was saved the first time, in a word or two."""
    return next(short for start, short in AFTER_AN_ERROR.items() if setup.if_nothing_was_saved.startswith(start))


def guard_rows(name: str, rows: list[dict]) -> str:
    guard: Guard = find(name).GUARD
    title = f'<a href="{guard.home}">{escape(guard.name)}</a>' if guard.home else escape(guard.name)
    command = f"python3 -m once_or_twice {'guard' if name == 'none' else 'reproduce'} {name}"
    about = f"<strong>{title}</strong><span>{escape(guard.version)}</span>" + (
        f"<span>by {escape(guard.maker)}</span>" if guard.maker else ""
    )
    lines = []
    for number, row in enumerate(rows):
        setup = setup_of(row)
        docs = f' <a href="{setup.docs}">docs</a>' if setup.docs else ""
        head = (
            f'<th scope="rowgroup" rowspan="{len(rows)}">{about}<span>checked {day(row["date"])}</span><code>{command}</code></th>'
            if number == 0
            else ""
        )
        lines.append(
            f'<tr>{head}<td class="setup"><b>{escape(setup.label)}</b> {escape(setup.how)}{docs}</td>'
            f"{marks(row, RETRIES, TWICE, 'twice')}{marks(row, WANTED, REFUSED, 'refused')}"
            f'<td class="after" data-label="If nothing was booked, a retry is">{after_an_error(setup)}</td>'
            f'<td data-label="The caller has to">{escape(setup.caller_must)}</td></tr>'
        )
    return f"<tbody>{''.join(lines)}</tbody>"


def what_it_says(rows: list[dict]) -> str:
    """How a guard's answer reads when it turns down a request the customer wanted."""
    told = {o["told"] for row in rows for o in row["situations"] if o["verdict"] == REFUSED}
    if not told:
        return ""
    if all("only in data" in text for text in told):
        how = "marked as a repeat only in its metadata, which a model may not see"
    elif all("marked as a repeat" in text for text in told):
        how = "marked as a repeat"
    elif any("marked as a repeat" in text for text in told):
        how = "sometimes marked as a repeat and sometimes not"
    else:
        how = "with nothing to say it's old"
    busy = (
        " If the first call is still open, it says so first." if any("error at first" in text for text in told) else ""
    )
    return f"When it refuses, the agent gets the old answer, {how}.{busy}"


def after_a_failure(guard: Guard) -> str:
    """The same as `after_an_error`, in full."""
    says = [setup.if_nothing_was_saved[0].lower() + setup.if_nothing_was_saved[1:] for setup in guard.setups]
    first = f"If nothing was booked the first time, {says[0]}"
    return first if len(set(says)) == 1 else f"{first} {guard.setups[1].label}, {says[1]}"


def about_guard(name: str, rows: list[dict]) -> str:
    guard: Guard = find(name).GUARD
    rest = " ".join(
        filter(None, [f"It remembers a request {guard.remembers}", after_a_failure(guard), what_it_says(rows)])
    )
    return (
        f'<div><dt><a href="{guard.home}">{escape(guard.name)}</a> <span>{escape(guard.kind)}, {escape(guard.licence)}</span></dt>'
        f"<dd><b>{escape(guard.good_at)}</b> {escape(rest)}</dd></div>"
    )


def build(rows: list[dict]) -> str:
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["guard"], []).append(row)
    guards = {name: some for name, some in grouped.items() if name != "none"}
    template = Template(Path(__file__).with_name("page.html").read_text(encoding="utf-8"))
    dates = sorted({row["date"] for row in rows})
    return template.substitute(
        findings(rows),
        date=day(dates[-1]),
        dates=f"on {day(dates[0])}" if len(dates) == 1 else f"between {day(dates[0])} and {day(dates[-1])}",
        runs=min(row["runs"] for row in rows),
        baseline=guard_rows("none", grouped["none"]),
        table="\n".join(guard_rows(name, some) for name, some in guards.items()),
        about="\n".join(about_guard(name, some) for name, some in guards.items()),
    )


def write() -> Path:
    PAGE.write_text(build(results.published()), encoding="utf-8")
    return PAGE
