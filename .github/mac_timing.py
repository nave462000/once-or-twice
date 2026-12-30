"""Temporary: what is slow inside the Mac's sandbox?"""
import subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class Desk(BaseHTTPRequestHandler):
    def do_GET(self): self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *_): pass

begin = time.time(); server = ThreadingHTTPServer(("127.0.0.1", 0), Desk); print(f"{time.time() - begin:6.2f}s  starting a web server")
threading.Thread(target=server.serve_forever, daemon=True).start(); port = server.server_address[1]
STRICT = f'(version 1)(allow default)(deny network*)(allow network-outbound (remote ip "localhost:{port}"))(deny appleevent-send)'
profiles = {
    "no sandbox": None,
    "as it is": STRICT,
    "and it may ask for names": STRICT + '(allow network-outbound (literal "/private/var/run/mDNSResponder"))',
    "without the Apple events line": STRICT.replace("(deny appleevent-send)", ""),
}
programs = {
    "true": ["/usr/bin/true"],
    "python": [sys.executable, "-c", "pass"],
    "import urllib": [sys.executable, "-c", "import urllib.request"],
    "http.client": [sys.executable, "-c", f"import http.client as h; c = h.HTTPConnection('127.0.0.1', {port}); c.request('GET', '/'); c.getresponse().read()"],
    "urllib": [sys.executable, "-c", f"import urllib.request as w; w.urlopen('http://127.0.0.1:{port}/').read()"],
    "urllib, no proxies": [sys.executable, "-c", f"import urllib.request as w; w.build_opener(w.ProxyHandler({{}})).open('http://127.0.0.1:{port}/').read()"],
    "a refused connection": [sys.executable, "-c", "import socket\ntry: socket.create_connection(('127.0.0.1', 9), 3)\nexcept OSError as e: print(e)"],
    "a name lookup": [sys.executable, "-c", "import socket\ntry: socket.getaddrinfo('example.com', 443)\nexcept OSError as e: print(e)"],
    "uuid": [sys.executable, "-c", "import uuid; uuid.uuid4()"],
    "curl": ["curl", "-s", f"http://127.0.0.1:{port}/"],
    "node": ["node", "-e", f"fetch('http://127.0.0.1:{port}/').then((r) => r.text())"],
}
for name, profile in profiles.items():
    for what, command in programs.items():
        begin = time.time()
        try:
            done = subprocess.run((["/usr/bin/sandbox-exec", "-p", profile] if profile else []) + command, capture_output=True, text=True, timeout=45)
            said = (done.stdout.strip() + " " + done.stderr.strip().split("\n")[-1])[:90]
            result = f"exit {done.returncode} {said}"
        except (subprocess.TimeoutExpired, FileNotFoundError) as problem:
            result = type(problem).__name__
        print(f"{time.time() - begin:6.2f}s  {name} | {what} | {result}", flush=True)
