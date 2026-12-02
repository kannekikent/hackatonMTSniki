#!/usr/bin/env bash
set +x
set -euo pipefail
if ! compgen -G 'backend/tests/test_postgres*.py' > /dev/null; then
  if [[ -f backend/migrate.py || -n "${INTEGRATION_REF:-}" ]]; then
    echo 'Required B02 PostgreSQL suite missing'; exit 1
  fi
  echo 'NOT APPLICABLE: current source has no PostgreSQL suite (B01). No tests skipped.'
  exit 0
fi
temp_dir="$(mktemp -d)"
export COMPOSE_PROJECT_NAME="coord03-pg-${GITHUB_RUN_ID:-local}-${GITHUB_RUN_ATTEMPT:-1}"
compose() { docker compose -f infrastructure/compose.yml -f infrastructure/worker-host.yml "$@"; }
cleanup() {
  result=$?
  trap - EXIT
  if (( result != 0 )); then
    python scripts/ci_diagnostics.py docker compose -f infrastructure/compose.yml -f infrastructure/worker-host.yml ps --all || echo 'Diagnostic unavailable'
    python scripts/ci_diagnostics.py docker compose -f infrastructure/compose.yml -f infrastructure/worker-host.yml logs --no-color --tail=80 db || echo 'Logs unavailable'
  fi
  compose down --volumes --remove-orphans || result=1
  rm -f "$temp_dir/admin" "$temp_dir/app"
  rmdir "$temp_dir"
  exit "$result"
}
trap cleanup EXIT
umask 077
export B01_POSTGRES_PASSWORD="$(openssl rand -hex 32)"
export B02_APP_PASSWORD="$(openssl rand -hex 32)"
printf '::add-mask::%s\n::add-mask::%s\n' "$B01_POSTGRES_PASSWORD" "$B02_APP_PASSWORD"
printf '%s' "$B01_POSTGRES_PASSWORD" > "$temp_dir/admin"
printf '%s' "$B02_APP_PASSWORD" > "$temp_dir/app"
compose up -d --wait --wait-timeout 120 db
export B02_PG_INTEGRATION=1 B02_TEST_PORT=55432
export B02_TEST_ADMIN_FILE="$temp_dir/admin" B02_TEST_APP_FILE="$temp_dir/app"
export PYTHONPATH="$PWD"
uv run --directory backend --frozen python ../scripts/ci_unittest.py tests --pattern 'test_postgres*.py' --min-tests 10
# The same required integration suite must fail when real PostgreSQL is unavailable.
compose stop db
python scripts/ci_expect_failure.py postgres-unavailable --exit-code 1 --contains 'connection refused' -- uv run --directory backend --frozen python ../scripts/ci_unittest.py tests --pattern 'test_postgres*.py' --min-tests 10
