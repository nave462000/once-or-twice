from unittest import TestCase

from .support import GuardTest


class AgentOnce(GuardTest, TestCase):
    guard = "agent-once"
    expect = {"default": (1, 2), "documented": (0, 0)}
