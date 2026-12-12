#!/usr/bin/env bash
set -u

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
gateway_url="${GATEWAY_URL:-http://localhost:8000}"
installed_binary="$HOME/.local/bin/node_exporter"
cleanup_failed=0

remove_registration() {
  local description="$1"
  local endpoint="$2"
  local response status body

  if ! response="$(curl --silent --show-error --write-out $'\n%{http_code}' \
    --request DELETE "${gateway_url%/}${endpoint}")"; then
    printf 'Could not reach gateway to remove %s\n' "$description" >&2
    return 1
  fi

  status="${response##*$'\n'}"
  body="${response%$'\n'*}"
  case "$status" in
    200)
      printf 'Removed %s registration\n' "$description"
      ;;
    404)
      printf '%s registration was already absent\n' "$description"
      ;;
    *)
      printf 'Failed to remove %s registration (HTTP %s): %s\n' \
        "$description" "$status" "$body" >&2
      return 1
      ;;
  esac
}

if ! "$script_dir/host-metrics" stop; then
  printf 'Failed to stop host metrics process\n' >&2
  cleanup_failed=1
fi

if ! remove_registration 'node-exporter scrape' \
  '/api/v1/scrapes/?job_name=node-exporter'; then
  cleanup_failed=1
fi

if ! remove_registration 'HighAverageCPUUsage alert' \
  '/api/v1/alerts/?alert_name=HighAverageCPUUsage'; then
  cleanup_failed=1
fi

if [[ -f "$installed_binary" ]]; then
  if rm -- "$installed_binary"; then
    printf 'Removed downloaded node-exporter binary: %s\n' "$installed_binary"
  else
    printf 'Failed to remove node-exporter binary: %s\n' "$installed_binary" >&2
    cleanup_failed=1
  fi
else
  printf 'No user-local node-exporter binary to remove\n'
fi

if ((cleanup_failed)); then
  exit 1
fi
