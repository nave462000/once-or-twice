from unittest import TestCase

from .support import GuardTest


class ExactlyOnce(GuardTest, TestCase):
    guard = "exactly-once"
    expect = {"default": (0, 3), "documented": (0, 0)}
