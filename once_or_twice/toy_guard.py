"""A guard small enough to read in one go, for the demo and the tests.

With no name to go on, it compares the details. That stops a retry, and it
stops a customer who wants two of the same thing.
"""

from __future__ import annotations

import json


def compares_details(act):
    """Wrap `act(details, key)` so the same request runs once."""
    done: dict[str, dict] = {}

    def guarded(details, key=None):
        same = key or json.dumps(details, sort_keys=True)
        if same not in done:
            done[same] = act(details, key)
        return done[same]

    return guarded
