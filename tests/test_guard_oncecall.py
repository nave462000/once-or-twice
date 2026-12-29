from unittest import TestCase

from .support import GuardTest


class Oncecall(GuardTest, TestCase):
    guard = "oncecall"
    expect = {"default": (1, 2), "documented": (0, 0)}
