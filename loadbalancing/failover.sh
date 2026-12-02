#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

URL="${1:-http://localhost:8090/reviews}"
VICTIM="${VICTIM:-app2}"
DOWN_AT="${DOWN_AT:-10}"
UP_AT="${UP_AT:-25}"
TOTAL="${TOTAL:-40}"

echo "Traffic to $URL for ${TOTAL}s; stop $VICTIM at ${DOWN_AT}s, start it at ${UP_AT}s"
python traffic.py --url "$URL" --duration "$TOTAL" -c 4 --timeline &
TRAFFIC=$!

sleep "$DOWN_AT"
echo ">>> $(date +%T) docker compose stop $VICTIM"
docker compose stop "$VICTIM" >/dev/null 2>&1
echo ">>> $(date +%T) $VICTIM stopped"

sleep $((UP_AT - DOWN_AT))
echo ">>> $(date +%T) docker compose start $VICTIM"
docker compose start "$VICTIM" >/dev/null 2>&1
echo ">>> $(date +%T) $VICTIM started"

wait "$TRAFFIC"
