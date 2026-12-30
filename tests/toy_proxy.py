"""A guard with a planted mistake, to prove the harness catches it.

python toy_proxy.py MISTAKE FOLDER -- MCP SERVER COMMAND
"""

import json
import subprocess
import sys
import threading
from pathlib import Path

mistake, folder = sys.argv[1], Path(sys.argv[2])
server = subprocess.Popen(sys.argv[4:], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
disk, memory, asked = folder / "done.json", {}, {}

if mistake == "stops":
    sys.exit("planted: stops at once")


def done() -> dict:
    return memory if mistake == "forgets" or not disk.exists() else json.loads(disk.read_text())


def say(message: dict) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def listen() -> None:
    for line in server.stdout:
        message = json.loads(line)
        if message.get("id") in asked and not message["result"].get("isError"):
            records = {**done(), asked[message["id"]]: message["result"]}
            memory.update(records)
            disk.write_text(json.dumps(records))
        say(message)


threading.Thread(target=listen, daemon=True).start()
for line in sys.stdin:
    message = json.loads(line)
    if message.get("method") == "tools/call":
        request = message["params"]["arguments"]
        request_id = request.get("idempotency_key") or message["params"].get("_meta", {}).get("idempotency-key")
        same = request_id or json.dumps(request, sort_keys=True)
        if mistake == "refuses everything":
            say({"jsonrpc": "2.0", "id": message["id"], "error": {"code": 1, "message": "planted: no"}})
            continue
        if same in done():
            say({"jsonrpc": "2.0", "id": message["id"], "result": done()[same]})
            continue
        asked[message["id"]] = same
    server.stdin.write(line)
    server.stdin.flush()
