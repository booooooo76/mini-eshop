#!/usr/bin/env bash
# Controlled load in phases: normal, high load, errors, recovery, latency, recovery.
# Load runs inside the compose network (no Windows port limits); chaos is set on every instance.
set -euo pipefail
cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1

OUT=cloudwatch/out
mkdir -p "$OUT"
PHASES="$OUT/phases.json"
SCALE="${SCALE:-1}"
echo "[" > "$PHASES"

phase() {
  local name=$1 rps=$2 conc=$3 fail=$4 delay=$5 seconds=$(( $6 * SCALE ))
  bash cloudwatch/chaos.sh "$fail" "$delay" >/dev/null
  local start end
  start=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  echo ">>> $(date +%T) $name: ${rps} req/s, failRate=$fail, delayMs=$delay, ${seconds}s"
  docker compose run --rm --no-deps -v "$(pwd -W 2>/dev/null || pwd)/traffic.py:/app/traffic.py:ro" app1 \
    python traffic.py --url http://nginx/reviews --rps "$rps" -c "$conc" --duration "$seconds" 2>/dev/null \
    | sed -n '2,5p' | sed 's/^/    /'
  end=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  [ "$(wc -l < "$PHASES")" -gt 1 ] && sed -i '$ s/$/,/' "$PHASES"
  printf '  {"name": "%s", "start": "%s", "end": "%s", "rps": %s, "failRate": %s, "delayMs": %s}\n' \
    "$name" "$start" "$end" "$rps" "$fail" "$delay" >> "$PHASES"
}

phase "normal"      30  8  0   0   90
phase "high load"   120 16 0   0   90
phase "errors 20%"  30  8  0.2 0   90
phase "recovery"    30  8  0   0   60
phase "delay 300ms" 30  16 0   300 90
phase "recovery 2"  30  8  0   0   60

echo "]" >> "$PHASES"
bash cloudwatch/chaos.sh 0 0 >/dev/null
echo "phases written to $PHASES"
