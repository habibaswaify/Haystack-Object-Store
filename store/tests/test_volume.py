import concurrent.futures as cf
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from store.index import ObjectKey
from store.volume import (
    Volume, Conflict, MissingObject, CorruptVolume, InvalidObject, Unavailable,
    SUPERBLOCK, encode_record, PUT, MAX_PHOTO
)

def key(n, variant="full"):
    return ObjectKey(f"photo-{n}", variant)

class VolumeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)

    def test_binary_and_variant_identity(self):
        with Volume(self.dir) as v:
            data = b"\x00\xff\x00\r\n" * 500
            self.assertTrue(v.put(key(1), data))
            self.assertTrue(v.put(key(1, "thumb"), b"tiny"))
            self.assertEqual(v.get(key(1)), data)
            self.assertEqual(v.get(key(1, "thumb")), b"tiny")
            self.assertEqual(list(self.dir.glob("*.dat")), [v.path])
            self.assertIn("haystack_store_logical_disk_ops_per_successful_read 1.000000", v.metrics.render())

    def test_idempotent_and_immutable(self):
        with Volume(self.dir) as v:
            self.assertTrue(v.put(key(1), b"abc"))
            size = v.path.stat().st_size
            self.assertFalse(v.put(key(1), b"abc"))
            self.assertEqual(size, v.path.stat().st_size)
            with self.assertRaises(Conflict):
                v.put(key(1), b"changed")
            with self.assertRaises(InvalidObject):
                v.put(ObjectKey("../invalid", "full"), b"x")

    def test_restart_and_permanent_deletion(self):
        with Volume(self.dir) as v:
            v.put(key(1), b"original")
            v.put(key(1, "thumb"), b"thumb")
            v.put(key(2), b"live")
            v.delete(key(1))
            v.delete(key(1, "thumb"))
            self.assertFalse(v.delete(key(1)))
        with Volume(self.dir) as v:
            for k in [key(1), key(1, "thumb")]:
                with self.assertRaises(MissingObject):
                    v.get(k)
                with self.assertRaises(Conflict):
                    v.put(k, b"stale")
            self.assertEqual(v.get(key(2)), b"live")

    def test_delete_unknown_prevents_delayed_put(self):
        with Volume(self.dir) as v:
            v.delete(key(404))
        with Volume(self.dir) as v:
            with self.assertRaises(Conflict):
                v.put(key(404), b"delayed")

    def test_concurrent_writes_and_reads(self):
        with Volume(self.dir) as v:
            def task(i):
                payload = bytes([i % 256]) * (i + 1024)
                v.put(key(i), payload)
                self.assertEqual(v.get(key(i)), payload)
            with cf.ThreadPoolExecutor(max_workers=16) as pool:
                list(pool.map(task, range(100)))
            with cf.ThreadPoolExecutor(max_workers=16) as pool:
                results = list(pool.map(v.get, [key(i % 100) for i in range(200)]))
            self.assertEqual(results[199], bytes([99]) * (99 + 1024))
        with Volume(self.dir) as v:
            self.assertEqual(len(v.index), 100)

    def test_duplicate_concurrent_writes_append_once(self):
        with Volume(self.dir) as v, cf.ThreadPoolExecutor(max_workers=16) as pool:
            results = list(pool.map(lambda _: v.put(key(1), b"same"), range(30)))
            self.assertEqual(sum(results), 1)
            self.assertEqual(v.path.stat().st_size, len(SUPERBLOCK) + len(encode_record(key(1), PUT, b"same")))

    def test_compaction_reclaims_bytes_and_preserves_tombstones(self):
        with Volume(self.dir) as v:
            v.put(key(1), b"x" * 100_000)
            v.put(key(2), b"keep")
            v.delete(key(1))
            before = v.path.stat().st_size
            info = v.compact()
            self.assertLess(info["after_bytes"], before)
            self.assertGreaterEqual(info["reclaimed_bytes"], 100_000)
            self.assertEqual(v.get(key(2)), b"keep")
            self.assertEqual(v.compact()["reclaimed_bytes"], 0)
        with Volume(self.dir) as v:
            self.assertEqual(v.get(key(2)), b"keep")
            with self.assertRaises(MissingObject):
                v.get(key(1))
            with self.assertRaises(Conflict):
                v.put(key(1), b"late retry")

    def test_reader_snapshot_survives_compaction(self):
        # Delay one reader after fd duplication, compact, then let it read.
        with Volume(self.dir) as v:
            v.put(key(1), b"keep")
            v.put(key(2), b"remove")
            v.delete(key(2))
            entered, proceed = Event(), Event()
            from store import volume as mod
            original = mod.read_exact
            def delayed(fd, length, offset, count=None):
                if count is not None:
                    entered.set()
                    if not proceed.wait(5):
                        raise RuntimeError("Test reader timed out")
                return original(fd, length, offset, count)
            with patch("store.volume.read_exact", side_effect=delayed):
                with cf.ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(v.get, key(1))
                    try:
                        self.assertTrue(entered.wait(5))
                        v.compact()
                    finally:
                        proceed.set()
                    self.assertEqual(future.result(timeout=5), b"keep")

    def test_torn_append_is_repaired(self):
        with Volume(self.dir) as v:
            v.put(key(1), b"valid")
            good_size = v.path.stat().st_size
        with open(self.dir / "volume.dat", "ab") as file:
            file.write(encode_record(key(2), PUT, b"broken")[:-3])
            file.flush()
            os.fsync(file.fileno())
        with Volume(self.dir) as v:
            self.assertEqual(v.path.stat().st_size, good_size)
            self.assertEqual(v.get(key(1)), b"valid")
            with self.assertRaises(MissingObject):
                v.get(key(2))
            v.put(key(2), b"new")

    def test_complete_corrupt_record_fails_closed(self):
        with Volume(self.dir) as v:
            v.put(key(1), b"valid")
        with open(self.dir / "volume.dat", "r+b") as file:
            file.seek(-1, os.SEEK_END)
            byte = file.read(1)
            file.seek(-1, os.SEEK_END)
            file.write(bytes([byte[0] ^ 1]))
        with self.assertRaises(CorruptVolume):
            Volume(self.dir)

    def test_write_fsync_failure_marks_unavailable(self):
        with Volume(self.dir) as v:
            with patch("store.volume.os.fsync", side_effect=OSError("simulated failure")):
                with self.assertRaises(OSError):
                    v.put(key(1), b"x")
            self.assertFalse(v.healthy())
            with self.assertRaises(Unavailable):
                v.get(key(1))

    def test_second_process_lock_rejected(self):
        with Volume(self.dir):
            with self.assertRaises(BlockingIOError):
                Volume(self.dir)

    def test_missing_read_counts_zero_io(self):
        with Volume(self.dir) as v:
            with self.assertRaises(MissingObject):
                v.get(key(1))
            self.assertIn("haystack_store_disk_read_ops_total 0\n", v.metrics.render())

if __name__ == "__main__":
    unittest.main()
