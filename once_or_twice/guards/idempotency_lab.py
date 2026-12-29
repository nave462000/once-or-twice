"""idempotency-lab: Idempotency-Key handling for a node:http server."""

from pathlib import Path

from . import WEB, Guard, Setup, source_folder

COMMIT = "e0d626bc3c9cf69ea7d7ae40357879ff3a5b9648"
DOCS = f"https://github.com/johanthegoatt/idempotency-lab/blob/{COMMIT}/README.md"

GUARD = Guard(
    name="idempotency-lab",
    maker="Johan Braga",
    home="https://github.com/johanthegoatt/idempotency-lab",
    licence="MIT",
    version="0.1.0, commit e0d626b",
    kind=WEB,
    source=f"git:https://github.com/johanthegoatt/idempotency-lab@{COMMIT}",
    needs=("node",),
    good_at="It follows the IETF draft closely and turns down a request with no key, so nobody can forget it.",
    remembers="for a day, in memory or in a SQLite file.",
    setups=(
        Setup(
            key="default",
            names=True,
            how="The example in its README, in front of the booking desk. The handler throws when the desk doesn't "
            "answer. Inside the service itself, where it's made to live, there would be no answer to lose.",
            caller_must="Send one Idempotency-Key header per customer request, the same on every retry. It won't run without.",
            if_nothing_was_saved="The retry goes through, because the handler's error freed the key.",
            docs=f"{DOCS}#using-the-middleware",
        ),
        Setup(
            key="documented",
            names=True,
            other_label="With a handler that always answers",
            how="Our variation. The handler answers 504 instead of throwing. Its README explains that an answer is saved "
            "and a thrown error frees the key.",
            caller_must="The same key, and a handler that always answers.",
            if_nothing_was_saved="The retry gets the saved error again, for a day.",
            docs=f"{DOCS}#how-a-request-is-decided",
        ),
    ),
)


def command(setup, folder, service_url, tool):
    return ["node", str(Path(__file__).with_suffix(".mjs")), str(source_folder()), service_url, setup]


def add_name(headers, name):
    headers["Idempotency-Key"] = f'"{name}"'
