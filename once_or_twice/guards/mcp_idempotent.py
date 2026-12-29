"""mcp-idempotent: a drop-in proxy that answers a repeated call from its cache."""

from . import PROXY, Guard, Setup, source_folder

COMMIT = "17bb541c00e5a084a26166c4d505e334ee1ce7fc"
DOCS = f"https://github.com/krish-shahh/mcp-idempotent/blob/{COMMIT}/README.md"
AFTER_AN_ERROR = (
    "The retry gets the first error again, for ten minutes. "
    "If the server answers with a protocol error, MCP's other kind, a retry goes through, booked or not."
)

GUARD = Guard(
    name="mcp-idempotent",
    maker="Krish Shah",
    home="https://github.com/krish-shahh/mcp-idempotent",
    licence="MIT",
    version="0.1.0, commit 17bb541",
    kind=PROXY,
    source=f"git:https://github.com/krish-shahh/mcp-idempotent@{COMMIT}",
    install=("npm ci --ignore-scripts --no-audit --no-fund", "npm run build"),
    needs=("node", "redis"),
    good_at="One command in front of any server, with nothing to change. A retry waits for the first call to finish.",
    remembers="for ten minutes, in memory or in Redis.",
    setups=(
        Setup(
            key="default",
            ids=False,
            how="The proxy with no options.",
            caller_must="Nothing.",
            if_nothing_was_saved=AFTER_AN_ERROR,
            docs=f"{DOCS}#quickstart",
        ),
        Setup(
            key="documented",
            ids=True,
            how="The caller sends an idempotency-key in _meta, and the proxy keeps its records in Redis. We ran it from "
            "source, because at this commit the built command stops when asked for Redis.",
            caller_must="Send one idempotency-key per customer request, the same on every retry. Surviving a restart "
            "takes both, the key and Redis.",
            if_nothing_was_saved=AFTER_AN_ERROR,
            docs=f"{DOCS}#how-it-works",
        ),
    ),
)


def command(setup, folder, server, tool):
    if setup == "default":
        return ["node", str(source_folder() / "dist/bin/cli.js"), "--", *server]
    # At this commit the built command stops when asked for Redis ('Dynamic require of "events"').
    # It works from source, so that is how we run it, with the tsx its own dev script uses.
    run = [str(source_folder() / "node_modules/.bin/tsx"), str(source_folder() / "bin/cli.ts")]
    return [*run, "--store", "redis", "--redis-url", str(folder / "redis.sock"), "--", *server]


def add_id(params, request_id):
    params["_meta"] = {"idempotency-key": request_id}
