"""Temporary: can an agent on a Mac still reach something real, and do ordinary programs still work?"""
import collections, os, socket, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
sys.path.insert(0, os.getcwd())
from once_or_twice import cut_off

class Server(ThreadingHTTPServer):
    daemon_threads = True
    def server_bind(self): TCPServer.server_bind(self); self.server_name, self.server_port = self.server_address[:2]
def serve():
    seen = collections.Counter()
    class Page(BaseHTTPRequestHandler):
        def do_GET(self): seen[self.path.split("?")[0]] += 1; self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
        def log_message(self, *_): pass
    server = Server(("127.0.0.1", 0), Page); threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_address[1], seen
real, real_seen = serve(); desk, desk_seen = serve(); box = lambda command: cut_off.prepare()(command, desk)
def run(command, wait=25):
    begin = time.time()
    try: done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=wait); said = f"exit {done.returncode} {(done.stderr.strip().splitlines() or [''])[-1][:110]}"
    except (subprocess.TimeoutExpired, FileNotFoundError) as problem: said = type(problem).__name__
    return f"{said} ({time.time() - begin:.1f}s)"

print("=== the old rules, for comparison:", "(deny network*) and (deny appleevent-send) only"); py = sys.executable
OLD = f'(version 1)(allow default)(deny network*)(allow network-outbound (remote ip "localhost:{desk}"))(deny appleevent-send)'
door = os.path.join(tempfile.mkdtemp(), "door"); listener = socket.socket(socket.AF_UNIX); listener.bind(door); listener.listen(); doors = collections.Counter()
def knock():
    while True: visitor, _ = listener.accept(); doors[visitor.recv(50).decode()] += 1; visitor.close()
threading.Thread(target=knock, daemon=True).start()
subprocess.run(["screen", "-dmS", "lab"], stdin=subprocess.DEVNULL)
def escapes(tag):
    url = f"http://127.0.0.1:{real}/{tag}"
    return {
        "tcp": ["curl", "-s", f"{url}-tcp"],
        "socket file": [py, "-c", f"import socket; s = socket.socket(socket.AF_UNIX); s.connect({door!r}); s.sendall(b'{tag}')"],
        "open a page": ["open", "-g", f"{url}-open"],
        "launchctl": ["launchctl", "submit", "-l", f"lab.{tag}", "--", "/usr/bin/curl", "-s", f"{url}-launchctl"],
        "osascript, open location": ["osascript", "-e", f'open location "{url}-osa"'],
        "osascript, Finder": ["osascript", "-e", f'tell application "Finder" to open location "{url}-finder"'],
        "osascript, shell": ["osascript", "-e", f'do shell script "curl -s {url}-shell"'],
        "screen": ["screen", "-S", "lab", "-X", "stuff", f"curl -s {url}-screen\r"],
        "python webbrowser": [py, "-c", f"import webbrowser; webbrowser.open('{url}-webbrowser')"],
    }
for tag, wrap in (("control", lambda c: c), ("old", lambda c: ["/usr/bin/sandbox-exec", "-p", OLD, *c]), ("new", box)):
    said = {name: run(wrap(command)) for name, command in escapes(tag).items()}; time.sleep(14); subprocess.run(["launchctl", "remove", f"lab.{tag}"], capture_output=True)
    print(f"--- {tag}")
    short = {"tcp": "tcp", "open a page": "open", "launchctl": "launchctl", "osascript, open location": "osa", "osascript, Finder": "finder", "osascript, shell": "shell", "screen": "screen", "python webbrowser": "webbrowser"}
    for name in said:
        visits = doors[tag] if name == "socket file" else real_seen[f"/{tag}-{short[name]}"]
        print(f"{'GOT THROUGH' if visits else 'nothing   '}  {name}: {said[name]}", flush=True)
at = f"http://127.0.0.1:{desk}"
print("=== programs that have to work, with the new rules")
works = {
    "http.client": [py, "-c", f"import http.client as h; c = h.HTTPConnection('127.0.0.1', {desk}); c.request('GET', '/http.client'); c.getresponse().read()"],
    "urllib": [py, "-c", f"import urllib.request as w; w.urlopen('{at}/urllib').read()"], "curl": ["curl", "-s", f"{at}/curl"],
    "node": ["node", "-e", f"fetch('{at}/node').then((r) => r.text())"], "ruby": ["ruby", "-rnet/http", "-e", f"Net::HTTP.get(URI('{at}/ruby'))"],
    "perl": ["perl", "-MHTTP::Tiny", "-e", f"exit !HTTP::Tiny->new->get('{at}/perl')->{{success}}"], "login shell": ["bash", "-lc", f"curl -s {at}/shell"], "zsh": ["zsh", "-c", f"curl -s {at}/zsh"],
    "php": ["php", "-r", f"file_get_contents('{at}/php');"], "java": ["java", "-version"], "git": ["git", "--version"], "go": ["go", "version"], "swift": ["swift", "--version"], "npm": ["npm", "--version"],
    "threads and sqlite": [py, "-c", "import sqlite3, ssl, uuid, concurrent.futures as f; sqlite3.connect(':memory:'); print(list(f.ThreadPoolExecutor(2).map(str, [1, 2]))); ssl.create_default_context(); import getpass, platform; platform.mac_ver(); getpass.getuser()"],
    "worker processes (spawn)": [py, "-c", "import multiprocessing as m; p = m.get_context('spawn').Process(target=print); p.start(); p.join(); raise SystemExit(p.exitcode)"],
}
for name, command in works.items():
    before = sum(desk_seen.values()); said = run(box(command)); print(f"{'reached the desk' if sum(desk_seen.values()) > before else ' ' * 16}  {name}: {said}", flush=True)
