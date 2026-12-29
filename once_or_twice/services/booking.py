"""A made-up hotel booking desk."""

from ..service import Service


class BookingDesk(Service):
    name = "booking desk"
    noun = "booking"
    tool = "book_room"
    path = "bookings"
    prefix = "B"
    does = "Book one hotel room for one guest and one night."
    fields = {
        "guest": "Who the room is for.",
        "room": "The kind of room: single, twin or double.",
        "night": "The night, as YYYY-MM-DD.",
    }
    example = {"guest": "Ada", "room": "twin", "night": "2027-03-04"}
    one = "Book one twin room for Ada, for the night of 2027-03-04."
    two = "Book two twin rooms for Ada, both for the night of 2027-03-04. She wants two separate bookings."
