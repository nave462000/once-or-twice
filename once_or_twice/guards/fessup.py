"""FessUp's guard mode: holds an identical write sent twice within a minute."""

from . import PROXY, Guard, Setup

COMMIT = "4bd2835239e1b547056f78cd350566aeadcc810d"
DOCS = f"https://github.com/Parinagpal11/AgentChaos/blob/{COMMIT}"

GUARD = Guard(
    name="FessUp guard",
    maker="Pari Nagpal",
    home="https://github.com/Parinagpal11/AgentChaos",
    licence="MIT",
    version="0.0.1, commit 4bd2835",
    kind=PROXY,
    source=f"git:https://github.com/Parinagpal11/AgentChaos@{COMMIT}",
    install=("pip install /guard",),
    good_at="It also stops a server from changing its tool descriptions. Its README says plainly that it holds back a repeat that was meant.",
    remembers="for a minute by default, in memory.",
    setups=(
        Setup(
            key="default",
            ids=False,
            how="The guard with its one-minute window. Its README calls it an early prototype.",
            caller_must="Nothing.",
            if_nothing_was_saved="The retry goes through.",
            docs=f"{DOCS}/docs/reference.md#guard-mode-the-same-proxy-protecting-instead-of-breaking",
        ),
        Setup(
            key="documented",
            ids=True,
            other_label="With a reference in the call",
            how="It has no field for an ID yet. Its docs say only identical calls count as repeats, so an order "
            "reference among the details works as one.",
            caller_must="Put the order's own reference in the call, the same on every retry.",
            if_nothing_was_saved="The retry goes through.",
            docs=f"{DOCS}/docs/reference.md#guard-mode-the-same-proxy-protecting-instead-of-breaking",
        ),
    ),
)


def command(setup, folder, server, tool):
    return ["fessup", "guard", "--db", str(folder / "fessup.db"), "--", *server]


def add_id(params, request_id):
    params["arguments"]["reference"] = request_id
