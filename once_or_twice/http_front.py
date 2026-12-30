"""The fake service over plain HTTP, on this machine only.

    GET  /           what this is and how to use it
    GET  /bookings   everything saved so far
    POST /bookings   ask for one; an Idempotency-Key header is optional

When an answer is lost, the connection closes with nothing sent. That is what
a dropped connection looks like to any HTTP client.
"""

from __future__ import annotations

import json
import socket
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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


def _handler(service: Service) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:
            if self.path == "/":
                self._answer(200, describe(service))
            elif self.path == f"/{service.path}":
                self._answer(200, {service.path: service.look_up()})
            else:
                self._answer(404, {"error": f"try GET / or GET /{service.path}"})

        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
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
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)

        def _turn_away(self, status: int, content: dict) -> None:
            service.turned_away.append(json.dumps(content))
            self._answer(status, content)

        def _answer(self, status: int, content: dict) -> None:
            data = json.dumps(content).encode()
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

    def handle_error(self, *_: object) -> None:  # hang-ups are part of the test
        pass


@contextmanager
def serve(service: Service, port: int = 0):
    """Run the service until the `with` block ends. Yields its address."""
    server = _Server(("127.0.0.1", port), _handler(service))
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        service.release()
        server.shutdown()
        server.server_close()
