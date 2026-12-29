"""once-gate: at most once per action, and a person decides when it can't tell."""

import sys

from . import PROXY, Guard, Setup

DOCS = "https://github.com/feenmile/once-gate/blob/c35c09e46e2c0286094f20e9cb4f7052fae1df0e/README.md"

GUARD = Guard(
    name="once-gate",
    maker="Feenmile",
    home="https://github.com/feenmile/once-gate",
    licence="MIT",
    version="0.2.1",
    kind=PROXY,
    source="pypi:once-gate==0.2.1",
    install=("pip install --only-binary :all: once-gate==0.2.1",),
    good_at="It never re-runs an action it isn't sure about. To free one, a person has to write down what they checked.",
    remembers="for good, in a SQLite file.",
    setups=(
        Setup(
            key="default",
            ids=False,
            how="The proxy as its README starts it.",
            caller_must="Nothing.",
            if_nothing_was_saved="The retry is held until a person checks and releases it.",
            docs=f"{DOCS}#use-it-as-an-mcp-proxy",
        ),
        Setup(
            key="documented",
            ids=True,
            how="The caller adds an idempotency_key argument.",
            caller_must="Send one idempotency_key per customer request, the same on every retry.",
            if_nothing_was_saved="The retry is held until a person checks and releases it.",
            docs=f"{DOCS}#use-it-as-an-mcp-proxy",
        ),
    ),
)


def command(setup, folder, server, tool):
    files = ["--db", str(folder / "claims.db"), "--ledger", str(folder / "actions.jsonl")]
    return [sys.executable, "-m", "oncegate", "proxy", *files, "--tools", tool, "--", *server]


def add_id(params, request_id):
    params["arguments"]["idempotency_key"] = request_id
