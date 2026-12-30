"""Do the links to other sites still work?

A page or a site that is gone fails the check. One that is slow, or turns robots
away, doesn't. But if that happens to many of them, the check fails too, because
then it has checked too little.
"""

import html
import http.client
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FILES = [*Path(".").glob("*.md"), *Path("docs").glob("*.md"), Path("results/index.html")]


def links():
    for file in FILES:
        for link in re.findall(r"https?://[^\s)\"<>\]`]+", html.unescape(file.read_text(encoding="utf-8"))):
            yield link.rstrip(".,'").split("#")[0]


def look(link):
    address = urllib.parse.quote(link, safe=":/?&=%+,;@~!$'()*[]")
    request = urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0 (link check)"})
    try:
        with urllib.request.urlopen(request, timeout=30):
            return link, "works"
    except urllib.error.HTTPError as answer:
        return link, "GONE" if answer.code in (404, 410) else f"can't tell ({answer.code})"
    except (OSError, http.client.HTTPException) as problem:
        no_such_site = getattr(getattr(problem, "reason", None), "errno", None) == socket.EAI_NONAME
        return link, "GONE" if no_such_site else f"can't tell ({type(problem).__name__}: {problem})"


def main():
    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(look, sorted(set(links()))))
    print("\n".join(f"{state}: {link}" for link, state in found))
    works = sum(state == "works" for _, state in found)
    if works < len(found) * 2 / 3:
        return f"Only {works} of {len(found)} links could be checked. That's too few to say anything."
    return int(any(state == "GONE" for _, state in found))


if __name__ == "__main__":
    sys.exit(main())
