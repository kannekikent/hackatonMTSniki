#!/usr/bin/env bash
set +x
set -euo pipefail
export COMPOSE_PROJECT_NAME="coord03-smoke-${GITHUB_RUN_ID:-local}-${GITHUB_RUN_ATTEMPT:-1}"
export B01_POSTGRES_PASSWORD="$(openssl rand -hex 32)"
export B02_APP_PASSWORD="$(openssl rand -hex 32)"
printf '::add-mask::%s\n::add-mask::%s\n' "$B01_POSTGRES_PASSWORD" "$B02_APP_PASSWORD"
compose() { docker compose -f infrastructure/compose.yml "$@"; }
cleanup() {
  result=$?
  trap - EXIT
  if (( result != 0 )); then
    python scripts/ci_diagnostics.py docker compose -f infrastructure/compose.yml ps --all || echo 'Diagnostic unavailable'
    python scripts/ci_diagnostics.py docker compose -f infrastructure/compose.yml logs --no-color --tail=80 || echo 'Logs unavailable'
  fi
  compose down --volumes --remove-orphans || result=1
  exit "$result"
}
trap cleanup EXIT
compose config --quiet
compose build --no-cache
compose up -d --wait --wait-timeout 180
python scripts/ci_compose_health.py
python scripts/ci_container_negative.py
