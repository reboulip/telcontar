#!/usr/bin/env bash
# Audit the locked runtime closure with pip-audit (ci.yml job `audit`, release.yml job `build`).
# .github/pip-audit-exceptions.txt names each accepted advisory: `ID  # reason, review by YYYY-MM-DD`.
# An exception whose review date has passed fails the audit, so nobody keeps one by forgetting it.
set -euo pipefail
file=.github/pip-audit-exceptions.txt
today=$(date -u +%F)
expired=$(grep -E '^[A-Za-z0-9-]+ ' "$file" | grep -oE '^[A-Za-z0-9-]+|review by [0-9-]+' \
  | paste - - | awk -v t="$today" '{ d = $NF; if (d < t) print $1 " (review by " d ")" }' || true)
if [ -n "$expired" ]; then
  echo "pip-audit exceptions past their review date ($today):" >&2
  echo "$expired" >&2
  exit 1
fi
uv export --frozen --all-extras --no-dev --no-emit-project --format requirements-txt -o requirements-audit.txt
ignores=$(grep -oE '^[A-Za-z0-9-]+' "$file" | sed 's/^/--ignore-vuln /' | tr '\n' ' ')
# shellcheck disable=SC2086
uvx pip-audit==2.10.1 --disable-pip -r requirements-audit.txt $ignores
