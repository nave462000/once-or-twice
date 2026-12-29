"""oncecall: a test bench for retries that also comes with a protecting proxy."""

import json
import shlex

from . import PROXY, Guard, Setup

COMMIT = "7bb383ab30da3054954ea1e390bfaaece15633bd"
DOCS = f"https://github.com/JASHD12/oncecall/blob/{COMMIT}"

GUARD = Guard(
    name="oncecall proxy",
    maker="JASHD12",
    home="https://github.com/JASHD12/oncecall",
    licence="MIT",
    version="0.1.1, commit 7bb383a",
    kind=PROXY,
    source=f"git:https://github.com/JASHD12/oncecall@{COMMIT}",
    install=("pip install /guard",),
    good_at="It marks every repeat in the answer's metadata and prints the exact command to settle a held call. Its docs say plainly that a second call on purpose counts as a retry.",
    remembers="until it stops, by default. Its docs show how to keep requests for good, in SQLite or Postgres.",
    setups=(
        Setup(
            key="default",
            ids=False,
            how="A config that only lists the tool. Requests are kept in memory.",
            caller_must="Nothing.",
            if_nothing_was_saved="The retry is held until a person checks and releases it.",
            docs=f"{DOCS}/audit/PROXY_ROUND.md",
        ),
        Setup(
            key="documented",
            ids=True,
            how="Like the example in its docs: a store file, and business_key set to the argument that holds the order's reference.",
            caller_must="Put the order's own reference in the call, the same on every retry.",
            if_nothing_was_saved="The retry is held until a person checks and releases it.",
            docs=f"{DOCS}/docs/examples/proxy-payments.toml",
        ),
    ),
)


def command(setup, folder, server, tool):
    config = folder / "oncecall.toml"
    if setup == "default":
        config.write_text(f"[tool.{tool}]\n")
    else:
        store = json.dumps(str(folder / "oncecall.db"))
        config.write_text(f'store = {store}\n[tool.{tool}]\nbusiness_key = ["reference"]\n')
    return ["oncecall", "proxy", "--config", str(config), "--upstream-stdio", shlex.join(server)]


def add_id(params, request_id):
    params["arguments"]["reference"] = request_id
