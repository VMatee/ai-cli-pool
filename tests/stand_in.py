"""What the stand-ins for the servers of Anthropic and OpenAI share. The tests use them instead of the internet.

    python3 stand_in_X.py FOLDER

FOLDER/port           is written when the server is ready
FOLDER/state.json     is read at every request: {"acct-1": {"used5": 10, "reset5": 1766600000, "used7": 5, ...}}
FOLDER/requests.log   gets a line for every question: "acct-1 answer", "acct-1 limit", "acct-1 refused", ...
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FOLDER = Path(sys.argv[1]) if len(sys.argv) > 1 else Path()
lock = threading.Lock()


def state(account):
    now = int(time.time())
    found = json.loads((FOLDER / "state.json").read_text()).get(account, {})
    found = {"used5": 0, "reset5": now + 3600, "used7": 0, "reset7": now + 86400, **found}
    for used, reset, length in (("used5", "reset5", 18000), ("used7", "reset7", 604800)):
        if found[reset] <= now:
            found[used], found[reset] = 0, now + length
    return found


def note(account, what):
    with lock, (FOLDER / "requests.log").open("a") as log:
        log.write(f"{account} {what}\n")


def events(*items):
    """the answer as a stream of (type, data)"""
    return "".join(f"event: {kind}\ndata: {json.dumps({'type': kind, **data})}\n\n" for kind, data in items)


class StandIn(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def body(self):
        return self.rfile.read(int(self.headers.get("content-length") or 0))

    def reply(self, code, content, headers=(), kind="application/json"):
        raw = (content if isinstance(content, str) else json.dumps(content)).encode()
        self.send_response(code)
        for name, value in [("content-type", kind), ("content-length", len(raw)), *headers]:
            self.send_header(name, str(value))
        try:
            self.end_headers()
            self.wfile.write(raw)
        except OSError:
            self.close_connection = True                    # the program did not wait for the answer


def serve(handler, wrap=lambda socket: socket):
    parent = os.getppid()

    def stop_with_the_test():
        while os.getppid() == parent:
            time.sleep(0.5)
        os._exit(0)

    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    server.handle_error = lambda *_: None                   # a program that was closed in the middle of something
    server.socket = wrap(server.socket)
    (FOLDER / "port").write_text(str(server.server_port))
    threading.Thread(target=stop_with_the_test, daemon=True).start()
    server.serve_forever()
