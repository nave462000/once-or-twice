from unittest import TestCase

from .support import GuardTest


class ReplyOnce(GuardTest, TestCase):
    guard = "replyonce"
    expect = {"default": (0, 0)}
