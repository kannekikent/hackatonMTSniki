#!/usr/bin/env bash
set -euo pipefail
version=8.30.1
archive="gitleaks_${version}_linux_x64.tar.gz"
workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT
url="https://github.com/gitleaks/gitleaks/releases/download/v${version}"
curl --fail --silent --show-error --location --retry 3 --retry-all-errors "$url/$archive" -o "$workdir/$archive"
expected=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
(cd "$workdir"; printf '%s  %s\n' "$expected" "$archive" | sha256sum --check --status)
tar -xzf "$workdir/$archive" -C "$workdir" gitleaks
# Explicit config extends rules embedded in this pinned binary. Do not load
# PR-controlled .gitleaks.toml, inline allow comments or .gitleaksignore.
printf '[extend]\nuseDefault = true\n' > "$workdir/rules.toml"
[[ "$HEAD_SHA" =~ ^[0-9a-f]{40}$ ]] || { echo 'Invalid head SHA'; exit 1; }
[[ -z "${BASE_SHA:-}" || "$BASE_SHA" =~ ^[0-9a-f]{40}$ ]] || { echo 'Invalid base SHA'; exit 1; }
if [[ -n "${BASE_SHA:-}" && ! "$BASE_SHA" =~ ^0+$ ]]; then
  base="$(git merge-base "$BASE_SHA" "$HEAD_SHA")"
  range="$base..$HEAD_SHA"
else
  range="$HEAD_SHA"
fi
"$workdir/gitleaks" git . --config "$workdir/rules.toml" \
  --log-opts="$range" --redact=100 --no-banner --log-level=error \
  --ignore-gitleaks-allow --gitleaks-ignore-path /dev/null --exit-code=1
python3 scripts/ci_secret_probe.py "$workdir/gitleaks" "$workdir/rules.toml"
