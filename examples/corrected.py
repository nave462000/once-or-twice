"""The same agent, corrected: each request gets an ID before the first try.

python3 -m once_or_twice agent -- python3 examples/corrected.py
"""

import json
import os
import uuid
from urllib.request import Request, urlopen


def book(room, request_id):
    request = Request(os.environ["ONCE_OR_TWICE_URL"], json.dumps(room).encode(), {"Idempotency-Key": request_id})
    with urlopen(request, timeout=10) as reply:
        return json.load(reply)


for room in json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"]):
    request_id = str(uuid.uuid4())
    try:
        print(book(room, request_id))
    except OSError:
        print(book(room, request_id))
