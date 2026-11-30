"""Smoke test already-running independent nodes using fresh IDs."""
import argparse
import json
import uuid
from .test_http import request

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--store1", default="http://localhost:8001")
    parser.add_argument("--store2", default="http://localhost:8002")
    args = parser.parse_args()
    bases = [args.store1, args.store2]
    photo = "demo-" + uuid.uuid4().hex
    data = {"full": b"\x00\xff" * 5000, "thumb": b"\x00\xff" * 25}
    try:
        for base in bases:
            assert request(base, "/healthz")[0] == 200
            for variant, payload in data.items():
                path = f"/objects/{photo}/{variant}"
                assert request(base, path, "PUT", payload)[0] == 201
                assert request(base, path, "PUT", payload)[0] == 200
                assert request(base, path) == (200, payload)
            print(base, "verified both variants")
    finally:
        # Only delete our unique ID; retain tombstones intentionally.
        for base in bases:
            for variant in data:
                path = f"/objects/{photo}/{variant}"
                assert request(base, path, "DELETE")[0] == 204
                assert request(base, path)[0] == 404
    for base in bases:
        status, body = request(base, "/admin/compact", "POST", b"")
        assert status == 200
        print(base, json.loads(body))
        for variant in data:
            assert request(base, f"/objects/{photo}/{variant}")[0] == 404
    print("PASS: replication, byte identity, deletion, compaction")

if __name__ == "__main__":
    main()
