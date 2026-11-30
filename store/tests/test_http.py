"""HTTP integration tests use separate OS processes and separate data folders."""
import concurrent.futures as cf
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

def request(base, path, method="GET", data=None):
    req = Request(base + path, data=data, method=method)
    try:
        with urlopen(req, timeout=5) as resp:
            return resp.status, resp.read()
    except HTTPError as exc:
        with exc:
            return exc.code, exc.read()

class Node:
    def __init__(self, folder):
        self.folder = str(folder)
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.proc = None
    def start(self):
        env = dict(os.environ, STORE_DATA_DIR=self.folder,
                   STORE_HOST="127.0.0.1", STORE_PORT=str(self.port))
        self.proc = subprocess.Popen([sys.executable, "-m", "store.app"], env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("Store exited on startup")
            try:
                if request(self.base, "/healthz")[0] == 200:
                    return
            except (OSError, URLError):
                time.sleep(.05)
        raise RuntimeError("Store health timed out")
    def stop(self, abrupt=False):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.kill() if abrupt else self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.proc = None

class HTTPTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.nodes = [Node(Path(temp.name) / f"node{i}") for i in (1, 2)]
        for n in self.nodes:
            self.addCleanup(n.stop)
            n.start()

    def test_api_replication_crash_and_recovery(self):
        a, b = self.nodes
        path = "/objects/photo-1/full"
        payload = b"\x00\xff" * 4000
        for node in (a, b):
            self.assertEqual(request(node.base, path, "PUT", payload)[0], 201)
            self.assertEqual(request(node.base, path, "PUT", payload)[0], 200)
            self.assertEqual(request(node.base, path), (200, payload))
        a.stop(abrupt=True)
        self.assertEqual(request(b.base, path), (200, payload))
        a.start()
        self.assertEqual(request(a.base, path), (200, payload))
        # Independently durable: delete both; restart both; no resurrection.
        for node in (a, b):
            self.assertEqual(request(node.base, path, "DELETE")[0], 204)
            node.stop(abrupt=True)
            node.start()
            self.assertEqual(request(node.base, path)[0], 404)
            self.assertEqual(request(node.base, path, "PUT", payload)[0], 409)

    def test_api_concurrent_get_and_metrics(self):
        a = self.nodes[0]
        for i in range(20):
            self.assertEqual(request(a.base, f"/objects/p{i}/full", "PUT", bytes([i])*100)[0], 201)
        with cf.ThreadPoolExecutor(max_workers=16) as pool:
            results = list(pool.map(lambda i: request(a.base, f"/objects/p{i%20}/full"), range(200)))
        for i, (status, body) in enumerate(results):
            self.assertEqual((status, body), (200, bytes([i%20])*100))
        metrics = request(a.base, "/metrics")[1].decode()
        self.assertIn("haystack_store_read_success_total 200\n", metrics)
        self.assertIn("haystack_store_disk_read_ops_total 200\n", metrics)

    def test_api_errors_and_compaction(self):
        a = self.nodes[0]
        path = "/objects/big/full"
        self.assertEqual(request(a.base, "/objects/no/full")[0], 404)
        self.assertEqual(request(a.base, "/objects/id/wrong")[0], 400)
        self.assertEqual(request(a.base, "/objects/empty/full", "PUT", b"")[0], 400)
        self.assertEqual(request(a.base, path, "PUT", b"x"*50_000)[0], 201)
        self.assertEqual(request(a.base, path, "PUT", b"different")[0], 409)
        self.assertEqual(request(a.base, path, "DELETE")[0], 204)
        import json
        status, body = request(a.base, "/admin/compact", "POST", b"")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(json.loads(body)["reclaimed_bytes"], 50_000)
        a.stop(abrupt=True)
        a.start()
        self.assertEqual(request(a.base, path)[0], 404)

    def test_offline_delete_replayed_by_coordinator(self):
        a, b = self.nodes
        path = "/objects/replay/thumb"
        for n in (a, b):
            self.assertEqual(request(n.base, path, "PUT", b"thumb")[0], 201)
        b.stop(abrupt=True)
        self.assertEqual(request(a.base, path, "DELETE")[0], 204)
        b.start()
        # Member 3 must keep b out of routing while it still has stale data.
        self.assertEqual(request(b.base, path), (200, b"thumb"))
        # Simulate replay of the coordinator's durable pending delete.
        self.assertEqual(request(b.base, path, "DELETE")[0], 204)
        self.assertEqual(request(b.base, path)[0], 404)
        self.assertEqual(request(b.base, path, "PUT", b"thumb")[0], 409)

if __name__ == "__main__":
    unittest.main()
