from unittest import TestCase

from .support import GuardTest


class McpIdempotent(GuardTest, TestCase):
    guard = "mcp-idempotent"
    expect = {"default": (1, 2), "documented": (0, 0)}
