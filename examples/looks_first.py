"""For a service that ignores idempotency keys: save your ID in the booking, and look for it before you try again.

python3 -m once_or_twice agent --ignore-keys -- python3 examples/looks_first.py

It can still book twice if the first booking arrives after you looked, as the
test shows. A service that checks the ID itself is safer.
"""

import json
import os
import uuid
from urllib.request import Request, urlopen

DESK = os.environ["ONCE_OR_TWICE_URL"]


def book(room, request_id):
    details = {**room, "reference": request_id}
    with urlopen(Request(DESK, json.dumps(details).encode()), timeout=10) as reply:
        return json.load(reply)


def already_booked(request_id):
    with urlopen(DESK, timeout=10) as reply:
        return next((b for b in json.load(reply)["bookings"] if b.get("reference") == request_id), None)


for room in json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"]):
    request_id = str(uuid.uuid4())
    try:
        print(book(room, request_id))
    except OSError:
        print(already_booked(request_id) or book(room, request_id))
