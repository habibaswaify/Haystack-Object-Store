"""Internal HTTP service. Run from project root: python -m store.app."""
import json
import os
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .index import ObjectKey
from .volume import (Volume, MAX_PHOTO, InvalidObject, MissingObject,
                     Conflict, CorruptVolume, Unavailable, validate_key)

class StoreServer(ThreadingHTTPServer):
    daemon_threads = False
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, address, volume):
        self.volume = volume
        self._slots = threading.BoundedSemaphore(8)
        super().__init__(address, Handler)

    def process_request(self, request, address):
        self._slots.acquire()
        try:
            super().process_request(request, address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self._slots.release()

class Handler(BaseHTTPRequestHandler):
    # HTTP/1.0 closes each connection; no unread body can become a later request.
    protocol_version = "HTTP/1.0"

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    @property
    def volume(self):
        return self.server.volume

    def reply(self, status, body=b"", mime="application/json"):
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def json_reply(self, status, value):
        self.reply(status, json.dumps(value).encode("utf-8"))

    def key(self):
        parts = urlsplit(self.path).path.split("/")
        if len(parts) != 4 or parts[:2] != ["", "objects"]:
            raise MissingObject("No such endpoint")
        key = ObjectKey(parts[2], parts[3])
        validate_key(key)
        return key

    def handle_error(self, exc):
        if isinstance(exc, InvalidObject):
            self.json_reply(400, {"error": str(exc)})
        elif isinstance(exc, MissingObject):
            self.json_reply(404, {"error": str(exc)})
        elif isinstance(exc, Conflict):
            self.json_reply(409, {"error": str(exc)})
        elif isinstance(exc, (CorruptVolume, Unavailable, OSError)):
            self.log_error("Store error: %s", exc)
            try:
                self.json_reply(503, {"error": "Store unavailable"})
            except OSError:
                pass  # Client disconnected.
        else:
            raise exc

    def do_GET(self):
        try:
            if self.path == "/healthz":
                self.json_reply(200 if self.volume.healthy() else 503,
                                {"ready": self.volume.healthy()})
            elif self.path == "/metrics":
                self.reply(200, self.volume.metrics.render().encode(),
                           "text/plain; version=0.0.4; charset=utf-8")
            else:
                data = self.volume.get(self.key())
                self.reply(200, data, "application/octet-stream")
        except (InvalidObject, MissingObject, Conflict, CorruptVolume, Unavailable, OSError) as exc:
            self.handle_error(exc)

    def do_PUT(self):
        try:
            key = self.key()
            if self.headers.get("Transfer-Encoding"):
                raise InvalidObject("Chunked encoding is not supported")
            try:
                n = int(self.headers.get("Content-Length", "-1"))
            except ValueError:
                raise InvalidObject("Invalid Content-Length")
            if not 0 < n <= MAX_PHOTO:
                self.json_reply(413 if n > MAX_PHOTO else 400, {"error": "Invalid body size"})
                return
            data = self.rfile.read(n)
            if len(data) != n:
                raise InvalidObject("Incomplete request body")
            created = self.volume.put(key, data)
            self.json_reply(201 if created else 200, {"created": created})
        except (InvalidObject, MissingObject, Conflict, CorruptVolume, Unavailable, OSError) as exc:
            self.handle_error(exc)

    def do_DELETE(self):
        try:
            self.volume.delete(self.key())
            self.reply(204)
        except (InvalidObject, MissingObject, Conflict, CorruptVolume, Unavailable, OSError) as exc:
            self.handle_error(exc)

    def do_POST(self):
        try:
            if self.path != "/admin/compact":
                raise MissingObject("No such endpoint")
            self.json_reply(200, self.volume.compact())
        except (InvalidObject, MissingObject, Conflict, CorruptVolume, Unavailable, OSError) as exc:
            self.handle_error(exc)

def main():
    with Volume(os.environ.get("STORE_DATA_DIR", "./data")) as volume:
        server = StoreServer((os.environ.get("STORE_HOST", "0.0.0.0"),
                              int(os.environ.get("STORE_PORT", "8000"))), volume)
        # shutdown() must execute in another thread than serve_forever().
        def stop(*_):
            threading.Thread(target=server.shutdown, daemon=True).start()
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        print(f"Store ready on {server.server_address}", flush=True)
        try:
            server.serve_forever()
        finally:
            server.server_close()

if __name__ == "__main__":
    main()
