"""Three clients to learn from.

Each gets a `book` function and a list of rooms the customer asked for.
`book(room)` returns a booking, or raises NoReply when no answer comes back.
"""

from __future__ import annotations

import uuid

from .service import NoReply


def books_twice(book, rooms):
    """Tries again when no answer comes.

    The service can't know the second try is a retry, so it books again.
    """
    for room in rooms:
        try:
            book(room)
        except NoReply:
            book(room)


def corrected(book, rooms):
    """Gives each request an ID before the first try, and sends the same ID with the retry.

    The ID has to exist before the first try. With a new ID for each try, a
    retry looks like a new request, which is the first mistake again.
    """
    for room in rooms:
        request_id = str(uuid.uuid4())
        try:
            book(room, key=request_id)
        except NoReply:
            book(room, key=request_id)


def wants_two(book, room):
    """The control. This customer really wants two of the same room.

    Two requests get two IDs, even though every detail is the same.
    """
    corrected(book, [room, dict(room)])
