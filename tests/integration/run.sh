#!/usr/bin/env bash
set -Eeuo pipefail

verbose=0
while (($#)); do
  case "$1" in
    --verbose) verbose=1 ;;
    --help|-h)
      printf 'Usage: %s [--verbose]\n' "$0"
      exit 0
      ;;
    *)
      printf 'Unknown option: %s\nUsage: %s [--verbose]\n' "$1" "$0" >&2
      exit 2
      ;;
  esac
  shift
done

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_name="system-monitor-integration"
compose=(docker compose --project-name "$project_name" --file "$script_dir/compose.yaml")

cleanup() {
  if ! "${compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1; then
    printf 'Failed to clean up integration containers and volume\n' >&2
    return 1
  fi
}
trap cleanup EXIT

if ! startup_output="$("${compose[@]}" up --build --detach gateway prometheus 2>&1)"; then
  printf 'FAIL: Could not start integration environment\n' >&2
  printf '%s\n' "$startup_output" >&2
  exit 1
fi

test_args=(run --rm --no-deps)
if ((verbose)); then
  test_args+=(--env PEEK_RESPONSE_BODIES=1)
fi

if test_output="$("${compose[@]}" "${test_args[@]}" integration-test 2>&1)"; then
  while IFS= read -r line; do
    case "$line" in
      PASS:*|BODY\ *) printf '%s\n' "$line" ;;
    esac
  done <<< "$test_output"
else
  test_status=$?
  while IFS= read -r line; do
    case "$line" in
      PASS:*|BODY\ *|AssertionError:*) printf '%s\n' "$line" >&2 ;;
    esac
  done <<< "$test_output"
  printf 'FAIL: Integration test exited with status %s\n' "$test_status" >&2
  exit "$test_status"
fi