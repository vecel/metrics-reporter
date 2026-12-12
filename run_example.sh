#!/usr/bin/env bash
set -euo pipefail

gateway_url="${GATEWAY_URL:-http://localhost:8000}"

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

register_scrape_job
register_cpu_usage_alert