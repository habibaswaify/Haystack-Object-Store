#!/usr/bin/env bash
# runs the official checker including the three failure scenarios: kill store, kill cache,partition store
# while sampling /metrics once per second for the report graph.
#   ./failure_tests.sh -> results/{check.log,result.json,metrics.csv,graph.png}
set -uo pipefail
cd "$(dirname "$0")"
set -a; source ./haystack.env; set +a
OUT=${OUT:-results}; mkdir -p "$OUT"; : > "$OUT/metrics.csv"; : > "$OUT/check.log"

sample() {
  while true; do
    ts=$(date +%s)
    curl -s --max-time 2 "$BASE_URL/metrics" 2>/dev/null \
      | grep -E '^haystack_(cache_hits_total|cache_misses_total|read_latency_p50_seconds|read_latency_p99_seconds) ' \
      | awk -v t="$ts" '{print t","$1","$2}' >> "$OUT/metrics.csv"
    for store in ${STORE_CONTAINERS//,/ }; do
      docker exec "$store" python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/metrics').read().decode())" 2>/dev/null \
        | grep -E '^haystack_store_(read_requests_total|read_success_total|read_not_found_total|read_errors_total|disk_read_ops_total|logical_disk_ops_per_successful_read) ' \
        | awk -v t="$ts" -v store="$store" '{printf "%s,%s:%s,%s\n", t, store, $1, $2}' >> "$OUT/metrics.csv"
    done
    sleep 1
  done
}
sample & SAMPLER=$!
trap 'kill $SAMPLER 2>/dev/null' EXIT

python3 haystack_check.py --base "$BASE_URL" --stores "$STORE_CONTAINERS" \
    --cache "$CACHE_CONTAINER" --network "$NETWORK" --json "$OUT/result.json" 2>&1 \
  | while IFS= read -r line; do echo "$(date +%s) $line"; done | tee "$OUT/check.log"
STATUS=${PIPESTATUS[0]}

sleep 2
if command -v py.exe >/dev/null 2>&1; then
  py.exe -3 scripts/make_graph.py "$OUT" || echo "(graph skipped: pip install matplotlib)"
elif command -v py >/dev/null 2>&1; then
  py -3 scripts/make_graph.py "$OUT" || echo "(graph skipped: pip install matplotlib)"
else
  python3 scripts/make_graph.py "$OUT" || echo "(graph skipped: pip install matplotlib)"
fi
exit "$STATUS"
