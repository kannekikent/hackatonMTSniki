#!/usr/bin/env bash
set -euo pipefail
# All jobs use the event's immutable merge SHA and base, never a moving main.
# Strict branch protection requires a new event/check run if main advances.
source_sha="${CI_SOURCE_SHA:-$(git rev-parse HEAD)}"
base_sha="${CI_BASE_SHA:-$source_sha}"
[[ "$source_sha" =~ ^[0-9a-f]{40}$ && "$base_sha" =~ ^[0-9a-f]{40}$ ]]
[[ "$(git rev-parse HEAD)" == "$source_sha" ]] || { echo 'Wrong source snapshot'; exit 1; }
git merge-base --is-ancestor "$base_sha" "$source_sha"
git diff --quiet
git diff --cached --quiet
git config user.name 'CI snapshot (not published)'
git config user.email 'ci-snapshot@users.noreply.github.com'
export GIT_AUTHOR_DATE="$(git show -s --format=%cI "$source_sha")"
export GIT_COMMITTER_DATE="$GIT_AUTHOR_DATE"
for revision in "${INTEGRATION_REF:-}" "${ADDITIONAL_REF:-}"; do
  if [[ -n "$revision" ]]; then
    [[ "$revision" =~ ^[0-9a-f]{40}$ ]] || { echo 'Expected immutable integration SHA'; exit 1; }
    git fetch --no-tags origin "$revision"
    git merge --no-ff --no-edit -m "CI fixed snapshot integrate $revision" "$revision"
  fi
done
printf 'Event source: %s\nEvent base: %s\n' "$source_sha" "$base_sha"
printf 'Snapshot commit: %s\nSnapshot tree: %s\n' "$(git rev-parse HEAD)" "$(git write-tree)"
git log -3 --format='%H %s'
