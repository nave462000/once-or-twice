"""The project's own rules, from CONTRIBUTING.md."""

import ast
import sys
from pathlib import Path
from unittest import TestCase, skipUnless

PACKAGE = Path(__file__).parent.parent / "once_or_twice"
FILES = sorted(PACKAGE.rglob("*.py"))


def imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from ((node, name.name) for name in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node, node.module


class Rules(TestCase):
    def test_nothing_sleeps_or_rolls_dice(self):
        for file in FILES:
            used = {name.partition(".")[0] for _, name in imports(ast.parse(file.read_text(encoding="utf-8")))}
            self.assertFalse(used & {"time", "random"}, file.name)

    @skipUnless(hasattr(sys, "stdlib_module_names"), "needs Python 3.10 to know its own standard library")
    def test_only_a_guards_own_file_may_import_it(self):
        for file in FILES:
            tree = ast.parse(file.read_text(encoding="utf-8"))
            for node, name in imports(tree):
                known = name.partition(".")[0] in {*sys.stdlib_module_names, "once_or_twice"}
                inside_wrap = file.parent.name == "guards" and node not in tree.body
                self.assertTrue(known or inside_wrap, f"{file.name} imports {name}")

    def test_it_only_listens_on_this_machine(self):
        for file in FILES:
            text = file.read_text(encoding="utf-8")
            self.assertNotIn("0.0.0.0", text, file.name)
            if file.parent.name != "guards" and file.name != "reproduce.py":
                self.assertNotRegex(text, r"https://", f"{file.name} mentions an address on the internet")
