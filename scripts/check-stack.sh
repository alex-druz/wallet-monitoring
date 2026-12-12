#!/usr/bin/env bash
# Checks the running stack end to end: the wallet answers, logs of both services reach Loki,
# and Grafana has the dashboard. Used in CI; works locally too after `docker compose up -d`.
set -euo pipefail

LOKI=${LOKI_URL:-http://localhost:3100}
GRAFANA=${GRAFANA_URL:-http://localhost:3000}
WALLET=${WALLET_URL:-http://localhost:8080}

# Waits up to 120 s for a command to succeed
wait_for() {
  local what=$1; shift
  for _ in $(seq 1 60); do
    if "$@" > /dev/null 2>&1; then echo "OK    $what"; return 0; fi
    sleep 2
  done
  echo "FAIL  $what"; return 1
}

# How many log lines Loki has for a query in the last 10 minutes
count_lines() {
  curl -sfG "$LOKI/loki/api/v1/query" \
    --data-urlencode "query=sum(count_over_time($1 [10m]))" |
    python3 -c 'import json, sys; r = json.load(sys.stdin)["data"]["result"]; print(int(float(r[0]["value"][1])) if r else 0)'
}

has_lines() { [ "$(count_lines "$1")" -gt 0 ]; }

wait_for "wallet answers /health" curl -sf "$WALLET/health"
wait_for "Loki is ready" curl -sf "$LOKI/ready"
wait_for "wallet logs arrive in Loki" has_lines '{service="wallet"}'
wait_for "provider logs arrive in Loki" has_lines '{service="provider"}'
wait_for "wallet lines are JSON with the request fields" \
  has_lines '{service="wallet"} | json | event="wallet_request" | transactionId != ""'
wait_for "Grafana has the Wallet overview dashboard" curl -sf "$GRAFANA/api/dashboards/uid/wallet-overview"

echo
echo "Lines in Loki (last 10 min): wallet $(count_lines '{service="wallet"}'), provider $(count_lines '{service="provider"}')"
