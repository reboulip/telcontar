#!/usr/bin/env bash
# Run each line of a job file as `bench.py <line>` under the shared measurement lock.
# One lock holding is at most ~18 minutes; an unfinished job (exit 3) is run again.
# Usage: ./chunks.sh jobs/<file>.txt
set -u
cd "$(dirname "$0")"
LOCK="${TCT_BENCH_LOCK:-/tmp/tct-poc-bench.lock}"
while IFS= read -r line; do
  [[ -z "$line" || "$line" == \#* ]] && continue
  while :; do
    # shellcheck disable=SC2086
    flock "$LOCK" timeout 1190 .venv/bin/python bench.py $line --budget "${CHUNK:-900}" </dev/null
    code=$?
    sleep 3
    [[ $code -eq 3 ]] || break
  done
  echo "$(date +%T) exit=$code $line"
done <"$1"
