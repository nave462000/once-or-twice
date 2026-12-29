"""The two-minute tour: each mistake once, with its fix."""

from __future__ import annotations

from .clients import books_twice, corrected, wants_two
from .service import LOSE
from .services.booking import BookingDesk
from .toy_guard import compares_details

ROOM = BookingDesk.example


def _line(who: str, desk: BookingDesk, mistake: str) -> str:
    ids = [saved.id for saved in desk.saved]
    booked = f"{len(ids)} booking{'s' if len(ids) > 1 else ''}: {', '.join(ids)}"
    return f"   {who:<34} {booked:<22} {mistake}".rstrip()


def ada(client) -> BookingDesk:
    """Ada wants one room. It is booked, but the answer gets lost."""
    desk = BookingDesk()
    desk.next_replies(LOSE)
    client(desk.act, [ROOM])
    return desk


def grace(give_names: bool) -> tuple[BookingDesk, list[str]]:
    """Grace wants two of the same room, and there is a guard in the way."""
    desk = BookingDesk(honours_keys=False)
    guard, told = compares_details(desk.act), []

    def book(room, key=None):
        reply = guard(room, key if give_names else None)
        told.append(reply["booking"])
        return reply

    wants_two(book, {**ROOM, "guest": "Grace"})
    return desk, told


def demo() -> str:
    refused, told = grace(give_names=False)
    allowed, _ = grace(give_names=True)
    return "\n".join(
        [
            "1. Ada wants one twin room. It gets booked, but the answer is lost.",
            "",
            _line("An agent that just tries again", ada(books_twice), "<- booked twice"),
            _line("An agent that names the request", ada(corrected), ""),
            "",
            "   The fix: name the request before the first try, and send the same",
            "   name with every retry. Now the desk can tell it is the same one.",
            "",
            "2. Grace wants two twin rooms, the same night, on purpose.",
            "",
            _line("A guard that compares the details", refused, "<- wrongly refused"),
            _line("The same guard, given the names", allowed, ""),
            "",
            f"   Without names, Grace's agent was told {told[0]}, then {told[1]} again.",
            "   Both answers looked like success, so nobody noticed.",
        ]
    )
