"""The same agent, corrected: each request gets an ID before the first try, and keeps it, even after a restart.

python3 -m once_or_twice agent -- python3 examples/corrected.py
"""

import json
import os
import uuid
from pathlib import Path
from urllib.request import Request, urlopen


def book(room, request_id):
    request = Request(os.environ["ONCE_OR_TWICE_URL"], json.dumps(room).encode(), {"Idempotency-Key": request_id})
    with urlopen(request, timeout=10) as reply:
        return json.load(reply)


rooms = json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"])
saved = Path(os.environ["ONCE_OR_TWICE_FOLDER"], "ids.json")
if not saved.exists():
    saved.write_text(json.dumps([str(uuid.uuid4()) for _ in rooms]))

for room, request_id in zip(rooms, json.loads(saved.read_text())):
    try:
        print(book(room, request_id))
    except OSError:
        print(book(room, request_id))
