"""once (agent-once on PyPI): runs each distinct call at most once per scope."""

from . import PROXY, Guard, Setup

DOCS = "https://github.com/frogscooper/once/blob/5a49d013af4946a14cd6f949e9f0cad74015e27e/docs"

GUARD = Guard(
    name="once",
    maker="frogscooper",
    home="https://github.com/frogscooper/once",
    licence="MIT",
    version="0.4.0",
    kind=PROXY,
    source="pypi:agent-once==0.4.0",
    install=("pip install --only-binary :all: agent-once==0.4.0",),
    good_at="It works as a decorator or a proxy. Its docs tell you to set a scope, because without one the same call "
    "'only ever runs once, for good'.",
    remembers="for good, in SQLite or Postgres, unless you set a time limit. We used SQLite.",
    setups=(
        Setup(
            key="default",
            ids=False,
            how="The proxy with no scope. The examples in its docs set one.",
            caller_must="Nothing.",
            if_nothing_was_saved="The retry is refused, because the first try counts as failed. A person can reset it.",
            docs=f"{DOCS}/quickstart.md",
        ),
        Setup(
            key="documented",
            ids=True,
            how="The proxy with --scope-arg set to the argument that holds the order's reference.",
            caller_must="Put the order's own reference in the call, the same on every retry.",
            if_nothing_was_saved="The retry is refused, because the first try counts as failed. A person can reset it.",
            docs=f"{DOCS}/integrations/mcp.md#mcp-proxy-any-third-party-server",
        ),
    ),
)


def command(setup, folder, server, tool):
    scope = ["--scope-arg", "reference"] if setup == "documented" else []
    return ["once", "mcp-proxy", "--db", str(folder / "once.db"), *scope, "--", *server]


def add_id(params, request_id):
    params["arguments"]["reference"] = request_id
