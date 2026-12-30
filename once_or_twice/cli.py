"""The command line. Run `python3 -m once_or_twice` to see what it can do."""

from __future__ import annotations

import argparse
import json
import shutil

from . import results
from .guards import names
from .runs import GuardProblem
from .services import all_services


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
        "--network",
        action="store_true",
        help="let your agent use the network, for example to reach its AI model. Careful: whatever in it still calls a "
        "real service then really does",
    )
    agent.add_argument("run", nargs=argparse.REMAINDER, metavar="COMMAND", help="the command that starts your agent")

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
    chosen = {"demo": _demo, "agent": _agent, "guard": _guard, "reproduce": _reproduce, "page": _page}
    return chosen[options.command](options)


def _demo(_) -> int:
    from .demo import demo

    print(demo())
    print("\nTest your own agent:  python3 -m once_or_twice agent -- COMMAND")
    print("See the guards:       results/index.html")
    return 0


def _agent(options) -> int:
    from .agents import check_command
    from .cut_off import prepare

    command = options.run[1:] if options.run[:1] == ["--"] else options.run
    if not command:
        raise SystemExit("Say how to start your agent:  python3 -m once_or_twice agent -- python3 my_agent.py")
    if not shutil.which(command[0]):
        raise SystemExit(f"There is no program called {command[0]!r} here.")
    start = None if options.network else prepare()
    report = check_command(
        command, options.service, options.guard, not options.ignore_keys, options.repeat, start=start
    )
    print(report)
    return 0 if report.all_right else 1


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
