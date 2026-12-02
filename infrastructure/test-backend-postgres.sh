#!/usr/bin/env bash
set +x
set -euo pipefail

cd "$(dirname "$0")/.."
root=$PWD
umask 077
project="mts-b02-it-$(openssl rand -hex 6)"
temp_dir="$(mktemp -d)"
compose() {
  docker compose -p "$project" --env-file "$temp_dir/compose.env" \
    -f infrastructure/compose.yml -f infrastructure/worker-host.yml "$@"
}
cleanup() {
  local result=$?
  trap - EXIT
  if [[ -e "$temp_dir/compose.env" ]]; then
    compose down --volumes || result=1
  fi
  rm -f -- "$temp_dir/compose.env" "$temp_dir/admin" "$temp_dir/app"
  rmdir -- "$temp_dir"
  exit "$result"
}
trap cleanup EXIT

openssl rand -hex 32 > "$temp_dir/admin"
openssl rand -hex 32 > "$temp_dir/app"
unset B01_POSTGRES_PASSWORD B02_APP_PASSWORD
printf 'B01_POSTGRES_PASSWORD=%s\nB02_APP_PASSWORD=%s\n' \
  "$(cat "$temp_dir/admin")" "$(cat "$temp_dir/app")" > "$temp_dir/compose.env"

compose up -d --wait --wait-timeout 120 db
export B02_PG_INTEGRATION=1 B02_TEST_PORT="${B02_PG_HOST_PORT:-55432}"
export B02_TEST_ADMIN_FILE="$temp_dir/admin" B02_TEST_APP_FILE="$temp_dir/app"
export PYTHONPATH="$root"
uv run --directory backend --frozen python -m unittest discover -s tests -v
