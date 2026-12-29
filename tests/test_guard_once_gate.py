from unittest import TestCase

from .support import GuardTest


class OnceGate(GuardTest, TestCase):
    guard = "once-gate"
    expect = {"default": (0, 3), "documented": (0, 0)}
