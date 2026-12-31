"""The program of a release in tests/power: answers as a healthy guard and web program do, and moves nothing."""

import json
import socketserver
import threading
from pathlib import Path

RUN = Path("/run/rospider")
VERSION = Path(__file__).with_name("version").read_text().strip()


class Guard(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        for line in self.rfile:
            asked = json.loads(line)
            if asked["t"] == "hello":
                self.say({"t": "hello", "release": VERSION})
                self.say({"t": "state", "supply": "off", "measured": []})
            else:
                self.say({"t": "result", "id": asked["id"], "ok": True})

    def say(self, message: dict[str, object]) -> None:
        self.wfile.write(json.dumps(message).encode() + b"\n")


class Web(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        self.rfile.readline()
        self.wfile.write(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n")


for path, handler in (("guard/watch.sock", Guard), ("guard/service.sock", Guard), ("web/api.sock", Web)):
    (RUN / path).unlink(missing_ok=True)
    server = socketserver.ThreadingUnixStreamServer(str(RUN / path), handler)
    threading.Thread(target=server.serve_forever).start()
