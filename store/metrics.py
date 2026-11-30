"""Thread-safe Prometheus text counters, no external dependency."""
from threading import Lock

class StoreMetrics:
    def __init__(self):
        self._lock = Lock()
        self._values = {
            "haystack_store_read_requests_total": 0,
            "haystack_store_read_success_total": 0,
            "haystack_store_read_not_found_total": 0,
            "haystack_store_read_errors_total": 0,
            "haystack_store_disk_read_ops_total": 0,
            "haystack_store_success_disk_read_ops_total": 0,
            "haystack_store_bytes_returned_total": 0,
            "haystack_store_compactions_total": 0,
            "haystack_store_compacted_bytes_total": 0,
        }

    def record_read(self, result: str, ops: int, size: int = 0):
        with self._lock:
            self._values["haystack_store_read_requests_total"] += 1
            self._values["haystack_store_disk_read_ops_total"] += ops
            self._values[f"haystack_store_read_{result}_total"] += 1
            if result == "success":
                self._values["haystack_store_success_disk_read_ops_total"] += ops
                self._values["haystack_store_bytes_returned_total"] += size

    def record_compaction(self, reclaimed: int):
        with self._lock:
            self._values["haystack_store_compactions_total"] += 1
            self._values["haystack_store_compacted_bytes_total"] += reclaimed

    def render(self) -> str:
        with self._lock:
            values = dict(self._values)
        # Application-level pread calls, not measured physical device I/O.
        n = values["haystack_store_read_success_total"]
        avg = values["haystack_store_success_disk_read_ops_total"] / n if n else 0
        lines = []
        for name, value in values.items():
            lines.extend((f"# TYPE {name} counter", f"{name} {value}"))
        name = "haystack_store_logical_disk_ops_per_successful_read"
        lines.extend((
            "# HELP " + name + " Mean pread calls per successful Store GET since startup.",
            f"# TYPE {name} gauge", f"{name} {avg:.6f}"
        ))
        return "\n".join(lines) + "\n"
