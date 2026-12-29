from unittest import TestCase

from .support import GuardTest


class Once(GuardTest, TestCase):
    guard = "once"
    expect = {"default": (0, 3), "documented": (0, 0)}
