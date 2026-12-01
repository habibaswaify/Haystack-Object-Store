#!/usr/bin/env python3
import csv
import re
import sys
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

out_dir = sys.argv[1] if len(sys.argv) > 1 else "results"
series = defaultdict(list)                       # name -> [(t, value)]
for t, name, val in csv.reader(open(f"{out_dir}/metrics.csv")):
    series[name].append((int(t), float(val)))
t0 = min(t for s in series.values() for t, _ in s)

def xs(name): return [t - t0 for t, _ in series[name]]
def ys(name): return [v for _, v in series[name]]

hits, miss = series["haystack_cache_hits_total"], series["haystack_cache_misses_total"]
rate_t, rate = [], []
for i in range(1, min(len(hits), len(miss))):
    dh, dm = hits[i][1] - hits[i-1][1], miss[i][1] - miss[i-1][1]
    if dh + dm > 0:
        rate_t.append(hits[i][0] - t0); rate.append(100 * dh / (dh + dm))

def store_series(store, metric):
    name = f"{store}:{metric}"
    return series[name] if name in series else []

stores = sorted({
    name.split(":", 1)[0]
    for name in series
    if ":" in name
})

# check completions: "<epoch> PASS name (..)"
events = []                                      
try:
    for line in open(f"{out_dir}/check.log"):
        m = re.match(r"(\d+) (PASS|FAIL|SKIP)\s+(.*?)\s+\(", line)
        if m: events.append((int(m.group(1)) - t0, m.group(2), m.group(3)))
except FileNotFoundError:
    pass

fig, (a, b, c, d) = plt.subplots(4, 1, figsize=(10, 11), sharex=True)
a.plot(rate_t, rate, marker=".")
a.set_ylabel("cache hit rate (%)"); a.set_ylim(-5, 105); a.grid(alpha=.3)
for key, label in (("haystack_read_latency_p50_seconds", "p50"), ("haystack_read_latency_p99_seconds", "p99")):
    if key in series: b.plot(xs(key), [v * 1000 for v in ys(key)], label=label)
b.set_ylabel("read latency (ms)"); b.legend(); b.grid(alpha=.3)
for store in stores:
    success = store_series(store, "haystack_store_read_success_total")
    not_found = store_series(store, "haystack_store_read_not_found_total")
    errors = store_series(store, "haystack_store_read_errors_total")
    if success:
        c.plot([t - t0 for t, _ in success], [v for _, v in success],
               marker=".", label=f"{store} successful reads")
    if not_found:
        c.plot([t - t0 for t, _ in not_found], [v for _, v in not_found],
               marker=".", label=f"{store} not found")
    if errors:
        c.plot([t - t0 for t, _ in errors], [v for _, v in errors],
               marker=".", label=f"{store} errors")
c.set_ylabel("store read totals"); c.set_xlabel("seconds since start")
if stores: c.legend(fontsize=8)
c.grid(alpha=.3)
for store in stores:
    disk_ops = store_series(store, "haystack_store_disk_read_ops_total")
    logical_ops = store_series(store, "haystack_store_logical_disk_ops_per_successful_read")
    if disk_ops:
        d.plot([t - t0 for t, _ in disk_ops], [v for _, v in disk_ops],
               marker=".", label=f"{store} disk read ops")
    if logical_ops:
        d.plot([t - t0 for t, _ in logical_ops], [v for _, v in logical_ops],
               marker=".", label=f"{store} logical ops/read")
d.set_ylabel("store disk operations"); d.set_xlabel("seconds since start")
if stores: d.legend(fontsize=8)
d.grid(alpha=.3)
for t, status, name in events:
    for ax in (a, b, c, d): ax.axvline(t, color="gray", ls=":", lw=.8)
    a.text(t, 100, name[:18], rotation=90, va="top", ha="right", fontsize=7)
fig.suptitle("Haystack: frontend cache, latency, and store metrics during the official failure checks")
fig.tight_layout(); fig.savefig(f"{out_dir}/graph.png", dpi=150)
print(f"wrote {out_dir}/graph.png")
