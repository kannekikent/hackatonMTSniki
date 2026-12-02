#!/usr/bin/env bash
set -euo pipefail
version=8.30.1
archive="gitleaks_${version}_linux_x64.tar.gz"
workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT
url="https://github.com/gitleaks/gitleaks/releases/download/v${version}"
curl --fail --silent --show-error --location --retry 3 --retry-all-errors "$url/$archive" -o "$workdir/$archive"
curl --fail --silent --show-error --location --retry 3 --retry-all-errors "$url/gitleaks_${version}_checksums.txt" -o "$workdir/checksums.txt"
(cd "$workdir"; grep "  $archive$" checksums.txt | sha256sum --check --status)
tar -xzf "$workdir/$archive" -C "$workdir" gitleaks
# Explicit config extends rules embedded in this pinned binary. Do not load
# PR-controlled .gitleaks.toml, inline allow comments or .gitleaksignore.
printf '[extend]\nuseDefault = true\n' > "$workdir/rules.toml"
if [[ -n "${BASE_SHA:-}" && ! "$BASE_SHA" =~ ^0+$ ]]; then
  base="$(git merge-base "$BASE_SHA" "$HEAD_SHA")"
  range="$base..$HEAD_SHA"
else
  range="$HEAD_SHA"
fi
"$workdir/gitleaks" git . --config "$workdir/rules.toml" \
  --log-opts="$range" --redact=100 --no-banner --log-level=error \
  --ignore-gitleaks-allow --gitleaks-ignore-path /dev/null --exit-code=1
