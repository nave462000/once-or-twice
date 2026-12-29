"""The fake service as an MCP server over stdio.

    python -I mcp_front.py http://127.0.0.1:PORT

It passes every tool call on to the service over HTTP, the way most MCP
servers wrap an API. This file needs nothing else from the project, because
some proxies start a server with a nearly empty environment.
"""

from __future__ import annotations

import http.client
import json
import sys
import threading
from urllib.parse import urlsplit

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


class Front:
    def __init__(self, url: str):
        self.address = urlsplit(url).netloc
        self.about = self.ask("GET", "/")[1]
        self.path = self.about["path"]
        self.act = self.about["tool"]
        self.look = {
            "name": "list" + self.path.replace("/", "_"),
            "description": f"Everything the {self.about['service']} has saved so far.",
            "inputSchema": {"type": "object", "properties": {}},
            "annotations": {"readOnlyHint": True},
        }
        self.writing = threading.Lock()

    def ask(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        connection = http.client.HTTPConnection(self.address)
        try:
            connection.request(method, path, json.dumps(body) if body is not None else None)
            reply = connection.getresponse()
            return reply.status, json.loads(reply.read())
        finally:
            connection.close()

    def run_tool(self, params: dict) -> dict:
        """Do what one tool call asks. Overridden where a guard wraps the tool."""
        if params.get("name") == self.act["name"]:
            return self.do(params.get("arguments") or {})
        if params.get("name") == self.look["name"]:
            return self.ask("GET", self.path)[1]
        raise ValueError(f"no tool named {params.get('name')!r}")

    def do(self, details: dict) -> dict:
        try:
            status, reply = self.ask("POST", self.path, details)
        except (OSError, http.client.HTTPException) as gone:
            message = f"The {self.about['service']} did not answer. The request may or may not have gone through."
            raise TimeoutError(message) from gone
        if status >= 400:
            raise ValueError(reply["error"])
        return reply

    def call_tool(self, message: dict) -> None:
        try:
            answer, failed = json.dumps(self.run_tool(message.get("params") or {})), {}
        except Exception as problem:  # MCP servers report a failed tool as a result, not as a crash
            answer, failed = f"{type(problem).__name__}: {problem}", {"isError": True}
        self.send(message, result={"content": [{"type": "text", "text": answer}], **failed})

    def handle(self, message: dict) -> None:
        method = message.get("method")
        if "id" not in message:
            return  # a notification, or an answer: neither needs a reply
        if method == "tools/call":
            # On its own thread, so one late answer doesn't hold up the rest.
            threading.Thread(target=self.call_tool, args=(message,), daemon=True).start()
        elif method == "initialize":
            asked = (message.get("params") or {}).get("protocolVersion")
            self.send(
                message,
                result={
                    "protocolVersion": asked if asked in VERSIONS else VERSIONS[0],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": self.about["service"], "version": "1"},
                },
            )
        elif method == "tools/list":
            self.send(message, result={"tools": [self.act, self.look]})
        elif method == "ping":
            self.send(message, result={})
        else:
            self.send(message, error={"code": -32601, "message": f"no method {method!r}"})

    def send(self, message: dict, **answer: dict) -> None:
        with self.writing:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": message["id"], **answer}) + "\n")
            sys.stdout.flush()


def main() -> None:
    front = Front(sys.argv[1])
    for line in sys.stdin:
        if line.strip():
            front.handle(json.loads(line))


if __name__ == "__main__":
    main()
