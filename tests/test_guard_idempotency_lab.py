from unittest import TestCase

from .support import GuardTest


class IdempotencyLab(GuardTest, TestCase):
    guard = "idempotency-lab"
    expect = {"default": (1, 0), "documented": (0, 0)}
