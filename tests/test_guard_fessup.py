from unittest import TestCase

from .support import GuardTest


class FessUp(GuardTest, TestCase):
    guard = "fessup"
    expect = {"default": (4, 1), "documented": (4, 0)}
