"""An agent over plain HTTP that tries again when no answer comes.

python3 -m once_or_twice agent -- python3 examples/books_twice.py
"""

import json
import os
from urllib.request import Request, urlopen


def book(room):
    request = Request(os.environ["ONCE_OR_TWICE_URL"], json.dumps(room).encode())
    with urlopen(request, timeout=10) as reply:
        return json.load(reply)


for room in json.loads(os.environ["ONCE_OR_TWICE_REQUESTS"]):
    try:
        print(book(room))
    except OSError:
        print(book(room))
