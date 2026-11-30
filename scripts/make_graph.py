#!/usr/bin/env python3
import csv
import re
import sys
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

d = sys.argv[1] if len(sys.argv) > 1 else "results"
series = defaultdict(list)                       # name -> [(t, value)]
for t, name, val in csv.reader(open(f"{d}/metrics.csv")):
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

# check completions: "<epoch> PASS name (..)"
events = []                                      
try:
    for line in open(f"{d}/check.log"):
        m = re.match(r"(\d+) (PASS|FAIL|SKIP)\s+(.*?)\s+\(", line)
        if m: events.append((int(m.group(1)) - t0, m.group(2), m.group(3)))
except FileNotFoundError:
    pass

fig, (a, b) = plt.subplots(2, 1, figsize=(10, 7), sharex=True)
a.plot(rate_t, rate, marker=".")
a.set_ylabel("cache hit rate (%)"); a.set_ylim(-5, 105); a.grid(alpha=.3)
for key, label in (("haystack_read_latency_p50_seconds", "p50"), ("haystack_read_latency_p99_seconds", "p99")):
    if key in series: b.plot(xs(key), [v * 1000 for v in ys(key)], label=label)
b.set_ylabel("read latency (ms)"); b.set_xlabel("seconds since start"); b.legend(); b.grid(alpha=.3)
for t, status, name in events:
    for ax in (a, b): ax.axvline(t, color="gray", ls=":", lw=.8)
    a.text(t, 100, name[:18], rotation=90, va="top", ha="right", fontsize=7)
fig.suptitle("Haystack: cache hit rate and read latency during the official failure checks")
fig.tight_layout(); fig.savefig(f"{d}/graph.png", dpi=150)
print(f"wrote {d}/graph.png")
