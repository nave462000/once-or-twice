from unittest import TestCase

from .support import ServiceTest


class Booking(ServiceTest, TestCase):
    service = "booking"
