"""No guard at all, to compare with. The second setup is the fix that needs no guard."""

from . import PROXY, Guard, Setup

GUARD = Guard(
    name="No guard",
    kind=PROXY,
    setups=(
        Setup(
            key="default",
            names=False,
            how="The agent talks straight to the booking desk.",
            caller_must="Nothing.",
            if_nothing_was_saved="The retry goes through.",
        ),
        Setup(
            key="documented",
            names=True,
            other_label="The desk honours names",
            how="The booking desk itself honours an Idempotency-Key, as many payment APIs do.",
            caller_must="Send one key per customer request, the same on every retry.",
            if_nothing_was_saved="The retry goes through.",
            service_honours_keys=True,
        ),
    ),
)


def command(setup, folder, server, tool):
    return server


def add_name(params, name):
    params["arguments"]["idempotency_key"] = name
