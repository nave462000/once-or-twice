"""agent-once: holds a call it can't account for, and lets a finished one run again."""

from . import PROXY, Guard, Setup, source_folder

COMMIT = "45bade00c5751b02cb5d7c63929b1998238a6d42"
DOCS = f"https://github.com/ajibadedapo/agent-once/blob/{COMMIT}/docs"

GUARD = Guard(
    name="agent-once",
    maker="Hammed Ajibade",
    home="https://github.com/ajibadedapo/agent-once",
    licence="Apache-2.0",
    version="0.1.0, commit 45bade0",
    kind=PROXY,
    source=f"git:https://github.com/ajibadedapo/agent-once@{COMMIT}",
    install=("npm ci --ignore-scripts --no-audit --no-fund", "npm run build"),
    needs=("node",),
    good_at="It listens when an agent says it gave up, and it lets a finished call run again, because that may be on "
    "purpose. It documents every such decision.",
    remembers="for a day, in a SQLite file. A new run counts as the same work for two minutes, unless the session "
    "or the request has its own ID.",
    setups=(
        Setup(
            key="default",
            ids=False,
            how="The proxy with no config file.",
            caller_must="Nothing.",
            if_nothing_was_saved="The retry is held. For a booking, the agent can check and settle it itself. For tools "
            "named like a payment or a message, a person has to.",
            docs=f"{DOCS}/how-it-works.md#the-decision",
        ),
        Setup(
            key="documented",
            ids=True,
            how="The caller sends an intent key in _meta.",
            caller_must="Send one intent key per customer request, the same on every retry.",
            if_nothing_was_saved="The retry is held. For a booking, the agent can check and settle it itself. For tools "
            "named like a payment or a message, a person has to.",
            docs=f"{DOCS}/mcp-proxy.md#sessions-and-intent-keys",
        ),
    ),
)


def command(setup, folder, server, tool):
    return ["node", str(source_folder() / "packages/agent-once/dist/cli/main.js"), "mcp", "--", *server]


def add_id(params, request_id):
    params["_meta"] = {"io.github.ajibadedapo/agent-once-intent": request_id}
