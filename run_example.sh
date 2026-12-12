#!/usr/bin/env bash
set -euo pipefail

gateway_url="${GATEWAY_URL:-http://localhost:8000}"
prometheus_url="${PROMETHEUS_URL:-http://localhost:9090}"
historical_api_token="${HISTORICAL_API_TOKEN:-token}"
export HISTORICAL_API_TOKEN="$historical_api_token"

printf 'Starting host metrics exporter\n'
"$(dirname -- "${BASH_SOURCE[0]}")/host-metrics" start

printf 'Starting Compose services\n'
docker compose up -d --build --wait --wait-timeout 120
printf 'Compose services are healthy\n'

register_scrape_job() {
  local response status body
  response="$(curl --silent --show-error --write-out $'\n%{http_code}' \
    --request POST "${gateway_url%/}/api/v1/scrapes/" \
    --header 'Content-Type: application/json' \
    --data '{"job_name":"node-exporter","targets":["host.docker.internal:9100"]}')"
  status="${response##*$'\n'}"
  body="${response%$'\n'*}"

  case "$status" in
    201)
      printf '%s\n' "$body"
      ;;
    409)
      if [[ "$body" == *'"job_name is already registered"'* ]]; then
        printf '%s\n' 'node-exporter is already registered'
      else
        printf '%s\n' "$body" >&2
        return 1
      fi
      ;;
    *)
      printf '%s\n' "$body" >&2
      return 1
      ;;
  esac
}

register_cpu_usage_alert() {
  local response status body
  response="$(curl --silent --show-error --write-out $'\n%{http_code}' \
    --request POST "${gateway_url%/}/api/v1/alerts/" \
    --header 'Content-Type: application/json' \
    --data '{
      "alert": "HighAverageCPUUsage",
      "expr": "100 * (1 - avg by (instance) (rate(node_cpu_seconds_total{mode=\"idle\"}[1m]))) > 30",
      "for": "1m",
      "labels": {"severity": "warning"},
      "annotations": {"summary": "Average CPU usage is above 30% for 1 minute"}
    }')"
  status="${response##*$'\n'}"
  body="${response%$'\n'*}"

  case "$status" in
    201)
      printf '%s\n' "$body"
      ;;
    409)
      if [[ "$body" == *'"alert is already registered"'* ]]; then
        printf '%s\n' 'HighAverageCPUUsage is already registered'
      else
        printf '%s\n' "$body" >&2
        return 1
      fi
      ;;
    *)
      printf '%s\n' "$body" >&2
      return 1
      ;;
  esac
}

fetch_historical_data() {
  local start end
  start="$(date -u -d '3 hours ago' +%s)"
  end="$(date -u -d '2 hours ago' +%s)"

  printf 'Fetching historical up data from %s to %s (1-minute step)\n' "$start" "$end"
  curl --fail --silent --show-error --get "${gateway_url%/}/api/v1/historical" \
    --header "Authorization: Bearer $historical_api_token" \
    --data-urlencode 'query=up' \
    --data-urlencode "start=$start" \
    --data-urlencode "end=$end" \
    --data-urlencode 'step=60'
  printf '\n'
}

register_scrape_job
register_cpu_usage_alert
fetch_historical_data

printf '\nPrometheus UI: %s\n' "$prometheus_url"
printf '  Targets: %s/targets\n' "${prometheus_url%/}"
printf '  Alerts:  %s/alerts\n' "${prometheus_url%/}"
cpu_graph_expression='100%20%2A%20%281%20-%20avg%20by%20%28instance%29%20%28rate%28node_cpu_seconds_total%7Bmode%3D%22idle%22%7D%5B1m%5D%29%29%29'
printf '  Graph:   %s/query?g0.expr=%s&g0.tab=1\n' "${prometheus_url%/}" "$cpu_graph_expression"
printf 'Host metrics: http://localhost:9100/metrics\n'