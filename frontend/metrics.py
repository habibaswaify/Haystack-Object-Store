from collections import deque

from prometheus_client import Counter, Gauge, Histogram, generate_latest
# metrics for the frontend

CACHE_HITS = Counter("haystack_cache_hits", "Photo cache hits") # haystack_cache_hits_total
CACHE_MISSES = Counter("haystack_cache_misses", "Photo cache misses")
CACHE_ERRORS = Counter("haystack_cache_errors", "Redis errors that were swallowed ")
STORE_REQUESTS = Counter("haystack_store_requests", "Requests sent to store replicas",
                         ["store", "op", "result"])
READ_LATENCY = Histogram("haystack_read_latency_seconds", "End-to-end GET /photos latency",
                         buckets=(.002, .005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5))
P50 = Gauge("haystack_read_latency_p50_seconds", "Median read latency over the last 2000 reads")
P99 = Gauge("haystack_read_latency_p99_seconds", "p99 read latency over the last 2000 reads")
PENDING = Gauge("haystack_pending_repairs", "Replica writes/deletes waiting to be reconciled")

_window = deque(maxlen=2000)


def observe_read(seconds: float) -> None:
    READ_LATENCY.observe(seconds)
    _window.append(seconds)


def render() -> bytes:
    if _window:
        s = sorted(_window)
        P50.set(s[len(s) // 2])
        P99.set(s[min(len(s) - 1, int(len(s) * 0.99))])
    return generate_latest()
