"""The fake service over the web, on this machine only.

    GET  /           what this is and how to use it
    GET  /bookings   everything saved so far
    POST /bookings   ask for one; an Idempotency-Key header is optional
    POST /mcp        the same service for MCP clients

When an answer is lost, the connection closes with nothing sent. That is what
a dropped connection looks like to any client.
"""

from __future__ import annotations

import json
import socket
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
from urllib.parse import urlsplit

from .mcp_front import VERSIONS, Front
from .service import NoReply, Refused, Service


def describe(service: Service) -> dict:
    """What an agent needs to know, in the shape MCP uses for tools."""
    text = {"type": "string"}
    properties = {**service.fields, **service.optional}
    return {
        "service": service.name,
        "path": f"/{service.path}",
        "example": service.example,
        "tool": {
            "name": service.tool,
            "description": service.does,
            "inputSchema": {
                "type": "object",
                "properties": {name: {**text, "description": what} for name, what in properties.items()},
                "required": list(service.fields),
            },
            "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
        },
    }


class _OneMessage(Front):
    """Answers one MCP message that came in over the web, in the same words as the MCP server over stdio."""

    def __init__(self, service: Service):
        self.service, self.lost = service, False
        self.answer: dict | None = None
        super().__init__("")

    def ask(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        if path == "/":
            return 200, describe(self.service)
        if body is None:
            return 200, {self.service.path: self.service.look_up()}
        try:
            return 201, self.service.act(body, body.pop("idempotency_key", None))
        except Refused as no:
            return 422, {"error": str(no)}
        except NoReply:
            self.lost = True
            raise

    def handle(self, message: dict) -> None:
        if message.get("method") == "tools/call" and "id" in message:
            self.call_tool(message)  # no new thread: every web request already has its own
        else:
            super().handle(message)

    def send(self, message: dict, **answer: dict) -> None:
        self.answer = {"jsonrpc": "2.0", "id": message["id"], **answer}


def _handler(service: Service) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:
            if self.path == "/":
                self._answer(200, describe(service))
            elif self.path == f"/{service.path}":
                self._answer(200, {service.path: service.look_up()})
            elif self.path == "/mcp":  # how an MCP server says that it never sends messages of its own
                self._answer(405, {"error": "try POST /mcp"})
            else:
                self._answer(404, {"error": f"try GET / or GET /{service.path}"})

        def do_POST(self) -> None:
            try:
                body = self._body()
            except ValueError:
                return self._turn_away(400, {"error": "couldn't tell where the request ends"})
            if self.path == "/mcp":
                return self._mcp(body)
            if self.path != f"/{service.path}":
                return self._turn_away(404, {"error": f"try POST /{service.path}"})
            try:
                details = json.loads(body)
                if not isinstance(details, dict):
                    raise ValueError
            except ValueError:
                return self._turn_away(400, {"error": "send one JSON object", "example": service.example})
            key = self.headers.get("Idempotency-Key") or details.pop("idempotency_key", None)
            try:
                self._answer(201, service.act(details, key))
            except Refused as no:
                self._answer(422, {"error": str(no)})
            except NoReply:
                self._hang_up()

        def _body(self) -> bytes:
            if self.headers.get("Transfer-Encoding", "").lower() != "chunked":
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))
            parts = []  # .NET sends JSON in pieces, without saying how long it is
            while size := int(self.rfile.readline().split(b";")[0], 16):
                parts.append(self.rfile.read(size))
                self.rfile.readline()
            while self.rfile.readline().strip():
                pass
            return b"".join(parts)

        def _mcp(self, body: bytes) -> None:
            name = urlsplit(f"//{self.headers.get('Host')}").hostname
            if "Origin" in self.headers or name not in ("localhost", self.connection.getsockname()[0]):
                return self._answer(403, {"error": "this is for programs on this computer, not for web pages"})
            version = self.headers.get("MCP-Protocol-Version")
            if version and version not in VERSIONS:
                refusal = {"error": f"this server speaks MCP {VERSIONS[0]} and older, not {version}"}
                only_asking = self.headers.get("Mcp-Method") == "server/discover"  # which versions we speak
                return self._answer(400, refusal) if only_asking else self._turn_away(400, refusal)
            try:
                front = _OneMessage(service)
                message = json.loads(body)
                if message.get("jsonrpc") != "2.0":
                    raise ValueError
                front.handle(message)
            except (ValueError, AttributeError):
                return self._turn_away(400, {"error": "send one JSON-RPC message, as MCP clients do"})
            if front.lost:
                self._hang_up()
            else:
                self._answer(200 if front.answer else 202, front.answer)

        def _hang_up(self) -> None:
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)

        def _turn_away(self, status: int, content: dict) -> None:
            service.turned_away.append(json.dumps(content))
            self._answer(status, content)

        def _answer(self, status: int, content: dict | None) -> None:
            data = json.dumps(content).encode() if content else b""
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except OSError:  # the caller gave up and hung up first
                self.close_connection = True

        def log_message(self, *_: object) -> None:
            pass

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self) -> None:
        """Without looking up this computer's name. Nobody needs it, and on some Macs that takes half a minute."""
        TCPServer.server_bind(self)
        self.server_name, self.server_port = str(self.server_address[0]), self.server_address[1]

    def handle_error(self, *_: object) -> None:  # hang-ups are part of the test
        pass


@contextmanager
def serve(service: Service, port: int = 0, host: str = "127.0.0.1"):
    """Run the service until the `with` block ends. Yields its address."""
    server = _Server((host, port), _handler(service))
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        yield f"http://{host}:{server.server_address[1]}"
    finally:
        service.release()
        server.shutdown()
        server.server_close()
