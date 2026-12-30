"""Before a release: does its tag name the version, and do the README's links also work on PyPI?

It rewrites links to files in this project, in this copy only, because PyPI doesn't have the files.
"""

import re
import sys
from pathlib import Path

HOME = "https://github.com/nave462000/once-or-twice/blob/{tag}/"


def main(tag):
    version = re.search(r'^version = "(.+)"$', Path("pyproject.toml").read_text(encoding="utf-8"), flags=re.M)[1]
    if tag != f"v{version}":
        return f"The release is called {tag}, but pyproject.toml says version {version}. The tag has to be v{version}."
    readme = Path("README.md")
    text, count = re.subn(r"\]\((?!https?://|#)", "](" + HOME.format(tag=tag), readme.read_text(encoding="utf-8"))
    readme.write_text(text, encoding="utf-8")
    print(f"Version {version}. {count} links in the README now point to GitHub.")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
