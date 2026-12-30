"""The command line. Run `python3 -m once_or_twice` to see what it can do."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from . import results
from .guards import names
from .runs import GuardProblem
from .services import all_services

OPEN = """Your agent could reach the whole internet, so something real may have happened. That's why this is no
clean score. The README explains --allow, which is safer."""

AS_ROOT = "You're running this as root, so your agent can still send mail and schedule jobs on this computer."

AT_HOME = """From this folder, your agent could change every file in your home folder. So start this in the folder with the
copy of your agent. If you are sure, add --write . before the --."""

SHARE = "https://github.com/nave462000/once-or-twice/issues/new?template=result.yml"


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m once_or_twice",
        description="Does your agent act twice? Does your guard turn away real customers?",
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    commands.add_parser("demo", help="see both mistakes, and the fix")

    agent = commands.add_parser(
        "agent", help="test your own agent", usage="python3 -m once_or_twice agent [options] -- COMMAND"
    )
    agent.add_argument(
        "--guard",
        default="",
        help="the command that starts a guard, for agents that use ONCE_OR_TWICE_MCP; {folder} becomes an empty folder",
    )
    agent.add_argument(
        "--ignore-keys", action="store_true", help="make the booking desk ignore idempotency keys, as many services do"
    )
    agent.add_argument(
        "--repeat",
        type=int,
        default=1,
        metavar="N",
        help="run every case N times, for agents that don't always do the same",
    )
    agent.add_argument(
        "--lose",
        type=int,
        default=3,
        metavar="N",
        help="lose N answers in a row for the fourth customer, 3 if you don't say; name the number of times that your "
        "agent's code tries by itself, if it's higher",
    )
    agent.add_argument(
        "--allow",
        action="append",
        default=[],
        metavar="HOST",
        help="let your agent reach this host, such as api.openai.com, or localhost:11434 for a model on this computer; "
        "use it once for each host",
    )
    agent.add_argument(
        "--write",
        action="append",
        default=[],
        metavar="FOLDER",
        help="also let your agent write files in this folder, but only if nothing real can come of it; use it once for "
        "each folder; the folder where you start the test is always open",
    )
    agent.add_argument(
        "--network",
        action="store_true",
        help="as a last resort, let your agent reach everything. Whatever in it still calls a real service then really "
        "does, so this never gives a clean score",
    )
    agent.add_argument("run", nargs=argparse.REMAINDER, metavar="COMMAND", help="the command that starts your agent")

    commands.add_parser("prompt", help="print a prompt that lets a coding assistant set this up for your agent")

    guard = commands.add_parser("guard", help="test your own guard, or a published one that is installed here")
    guard.add_argument("name", metavar="FILE_OR_NAME", help=f"your guard file, or one of: {', '.join(names())}")
    reproduce = commands.add_parser("reproduce", help="reproduce published results in a locked-down container")
    reproduce.add_argument(
        "name", nargs="+", metavar="NAME", choices=["all", *names()], help=f"all, or any of: {', '.join(names())}"
    )
    reproduce.add_argument("--save", action="store_true", help="publish what comes out")
    for command in (agent, guard):
        command.add_argument("--service", default="booking", choices=all_services(), help="the fake service to use")
    for command in (guard, reproduce):
        command.add_argument(
            "--repeat", type=int, default=1, metavar="N", help="run it all N times and insist the runs agree"
        )
        command.add_argument("--json", action="store_true", help="print the full record, with every answer")

    commands.add_parser("page", help="rebuild results/index.html from results/results.json")

    options = parser.parse_args(arguments)
    if not options.command:
        parser.print_help()
        return 0
    chosen = {
        "demo": _demo,
        "agent": _agent,
        "prompt": _prompt,
        "guard": _guard,
        "reproduce": _reproduce,
        "page": _page,
    }
    return chosen[options.command](options)


def _demo(_) -> int:
    from .demo import demo

    print(demo())
    print("\nTest your own agent:  python3 -m once_or_twice agent -- COMMAND")
    print("See the guards:       results/index.html")
    return 0


def _agent(options) -> int:
    from .agents import check_command
    from .cut_off import CutOff
    from .doorman import HERE, known_as, opened_by, split, your_proxies

    command = options.run[1:] if options.run[:1] == ["--"] else options.run
    if not command:
        raise SystemExit("Say how to start your agent:  python3 -m once_or_twice agent -- python3 my_agent.py")
    if not shutil.which(command[0]):
        raise SystemExit(f"Can't start {command[0]!r}. It isn't here, or it isn't a program that can be started.")
    for address in options.allow:
        try:
            host, port = split(address)
        except ValueError:
            host, port = "", 0
        if not host or set("/*@[, ") & set(address) or (known_as(host) == HERE and not port):
            raise SystemExit(f"--allow {address}: name one host, such as api.openai.com, or localhost:11434.")
        yours = [split(proxy.netloc, 80) for proxy in your_proxies().values()]
        if {(known_as(host), port) for host, port in yours} & set(opened_by(address)):
            raise SystemExit(f"--allow {address}: that is your own web proxy, so it would open everything.")
    if options.lose < 1:
        raise SystemExit("--lose: name how many answers to lose, at least 1.")
    for folder in options.write:
        if not os.path.isdir(os.path.expanduser(folder)):
            raise SystemExit(f"--write {folder}: name a folder that exists.")
    if options.network and (options.allow or options.write or options.repeat > 1):
        what = "--network opens everything, so it can't be used with --allow, --write or --repeat. --allow is safer."
        raise SystemExit(what)
    here, home = Path.cwd().resolve(), Path(os.path.expanduser("~")).resolve()
    named = [os.path.expanduser(folder) for folder in options.write]
    if not options.network and here in (home, *home.parents) and here not in [Path(one).resolve() for one in named]:
        raise SystemExit(AT_HOME)
    cut_off = None if options.network else CutOff(options.allow, named)
    if cut_off and not cut_off.keeps_files_apart and hasattr(os, "geteuid") and os.geteuid() == 0:
        print(AS_ROOT, file=sys.stderr)
    keys = not options.ignore_keys
    report = check_command(
        command, options.service, options.guard, keys, options.repeat, cut_off=cut_off, lose=options.lose
    )
    if options.network:
        report.in_doubt = True
        report.reach = OPEN
    print(report)
    if sys.stdout.isatty() and "CI" not in os.environ:  # for a person. We only show the link, and never send anything
        print(f"\nShare your result, if you like:  {SHARE}")
    return 0 if report.all_right else 1


def _prompt(_) -> int:
    print(Path(__file__).with_name("prompt.txt").read_text(encoding="utf-8"), end="")
    return 0


def _guard(options) -> int:
    try:
        rows = results.run_guard(options.name, options.repeat, options.service)
    except (GuardProblem, OSError) as problem:
        hint = f"\nIf it isn't installed here, try:  reproduce {options.name}" if options.name in names() else ""
        raise SystemExit(f"The guard didn't work, so there is no result.\n{problem}{hint}") from None
    print(json.dumps(rows, indent=1) if options.json else results.show(rows))
    return 0


def _reproduce(options) -> int:
    from .reproduce import reproduce

    agreed = True
    for name in names() if "all" in options.name else options.name:
        rows = reproduce(name, options.repeat)
        same, says = results.compare(rows)
        agreed = agreed and same
        print(json.dumps(rows, indent=1) if options.json else f"{results.show(rows)}{says}\n", flush=True)
        if options.save:
            results.save(rows)
    if options.save:
        return _page(options)
    return 0 if agreed else 1


def _page(_) -> int:
    from .page import write

    print(f"Wrote {write()}")
    return 0
