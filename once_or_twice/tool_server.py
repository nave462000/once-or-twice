"""An MCP server whose tool is wrapped by a guard that comes as a Python library.

python -m once_or_twice.tool_server GUARD SETUP FOLDER URL
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from .guards import find
from .mcp_front import Front


class GuardedFront(Front):
    def __init__(self, guard: str, setup: str, folder: str, url: str):
        super().__init__(url)
        self.guarded = find(guard).wrap(setup, Path(folder), self.do, self.act["name"])

    def run_tool(self, params: dict) -> dict:
        if params.get("name") != self.act["name"]:
            return super().run_tool(params)
        return self.guarded(params["arguments"], (params.get("_meta") or {}).get("request_name"))


def main() -> None:
    front = GuardedFront(*sys.argv[1:])
    for line in sys.stdin:
        front.handle(json.loads(line))


if __name__ == "__main__":
    main()
