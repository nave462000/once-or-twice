"""The project's own rules, from CONTRIBUTING.md."""

import ast
import re
import shutil
import subprocess
import sys
from pathlib import Path
from unittest import TestCase, skipUnless

from once_or_twice import cli

ROOT = Path(__file__).parent.parent
PACKAGE = ROOT / "once_or_twice"
FILES = sorted(PACKAGE.rglob("*.py"))


def imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from ((node, name.name) for name in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node, node.module


KEYS = r"\b[rs]k_live_\w{10}|gh[pousr]_\w{20}|github_pat_\w{20}|\bsk-[\w-]{20}|\bAKIA[0-9A-Z]{16}|\bAIza[\w-]{30}|\bxox[abp]-|BEGIN [A-Z ]*PRIVATE KEY"


class Rules(TestCase):
    @skipUnless(shutil.which("git") and (ROOT / ".git").exists(), "only git knows which files are the project's own")
    def test_no_keys_and_no_private_addresses(self):
        """People's own addresses stay out of the project. Made-up ones end in example.com."""
        command = ["git", "-c", "safe.directory=*", "ls-files", "-z"]  # the folder may belong to another user
        ours = subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True).stdout
        for file in (ROOT / name for name in ours.split("\0") if name):
            if file.is_file():
                text = file.read_text(encoding="utf-8", errors="replace")
                self.assertFalse(re.search(KEYS, text), f"{file.name} has something that looks like a key")
                for address in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b", text):
                    if address != "git@github.com":  # not a person
                        self.assertRegex(address, r"@example\.com$", f"{file.name} has an email address")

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
            if file.name == "cli.py":  # it shows people one link, and does nothing else with it
                self.assertEqual((text.count(cli.SHARE), text.count("SHARE")), (1, 2))
                text = text.replace(cli.SHARE, "")
            if file.parent.name != "guards" and file.name != "reproduce.py":
                self.assertNotRegex(text, r"https://", f"{file.name} mentions an address on the internet")
