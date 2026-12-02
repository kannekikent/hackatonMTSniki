#!/usr/bin/env bash
set -euo pipefail
# Checkout defaults to GitHub's PR merge ref, never the head branch alone.
# Merge the latest main as well in case it advanced after the event was queued.
git config user.name 'CI snapshot (not published)'
git config user.email 'ci-snapshot@users.noreply.github.com'
git fetch --no-tags origin main
git merge --no-edit FETCH_HEAD
if [[ -n "${INTEGRATION_REF:-}" ]]; then
  [[ "$INTEGRATION_REF" =~ ^[0-9a-f]{40}$ ]] || { echo 'Expected immutable integration SHA'; exit 1; }
  git fetch --no-tags origin "$INTEGRATION_REF"
  git merge --no-edit FETCH_HEAD
fi
printf 'Snapshot commit: %s\nSnapshot tree: %s\n' "$(git rev-parse HEAD)" "$(git write-tree)"
git log -3 --format='%H %s'
