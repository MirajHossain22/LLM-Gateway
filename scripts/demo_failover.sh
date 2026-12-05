#!/usr/bin/env bash
# Live failover demo using the mock providers (no API keys needed). Needs a running gateway.
set -euo pipefail
BASE=${BASE:-http://localhost:8000}
KEY=${KEY:-sk-gw-platform-demo}
ADMIN=${ADMIN:-admin-demo-key}

ask() {
  curl -s -D - -o /dev/null "$BASE/v1/chat/completions" \
    -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
    -d '{"model":"demo","messages":[{"role":"user","content":"hello gateway"}]}' \
    | tr -d '\r' | grep -iE '^(HTTP|x-gateway-(provider|fallback|attempts))' | paste -sd' ' -
}
toggle() {
  curl -s -X POST "$BASE/admin/providers/$1/fail" -H "Authorization: Bearer $ADMIN" \
    -H 'Content-Type: application/json' -d "{\"fail\": $2}" >/dev/null
}

echo "1) healthy:                  $(ask)"
toggle mock-a true;  echo "2) mock-a is DOWN:           $(ask)"
toggle mock-b true;  echo "3) mock-a and mock-b DOWN:   $(ask)"
toggle mock-c true;  echo "4) everything DOWN:          $(ask)"
toggle mock-a false; toggle mock-b false; toggle mock-c false
echo "5) healed (breakers may take ~30s to close): $(ask)"
echo; echo "Provider/circuit status:"; curl -s "$BASE/admin/status" -H "Authorization: Bearer $ADMIN"; echo
