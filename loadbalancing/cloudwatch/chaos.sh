#!/usr/bin/env bash
# usage: bash chaos.sh <failRate 0..1> <delayMs>     e.g. chaos.sh 0.2 0, chaos.sh 0 300, chaos.sh 0 0
set -euo pipefail
FAIL="${1:-0}"
DELAY="${2:-0}"
for port in 8091 8092 8093; do
  curl -s -X POST "localhost:$port/chaos" -H "Content-Type: application/json" \
    -d "{\"failRate\": $FAIL, \"delayMs\": $DELAY}"
  echo
done
