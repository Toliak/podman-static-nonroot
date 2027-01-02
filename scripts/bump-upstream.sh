#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"

lock=${UPSTREAM_LOCK:-upstream.lock}

usage() {
  printf 'usage: %s [--no-verify] <vX.Y.Z>\n' "${0##*/}" >&2
}

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
  usage
  exit 0
fi

verify=1
if [[ ${1:-} == --no-verify ]]; then
  verify=0
  shift
fi
if [[ $# -ne 1 ]]; then
  usage
  exit 2
fi

version=${1#v}
version="v$version"
if [[ ! $version =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  printf 'invalid upstream version: %s\n' "$1" >&2
  exit 2
fi

read_lock_value() {
  local key=$1
  awk -F= -v key="$key" '$1 == key {sub(/^[^=]*=/, ""); print; exit}' "$lock" 2>/dev/null || true
}

repo=${UPSTREAM_REPO:-$(read_lock_value UPSTREAM_REPO)}
if [[ -z $repo ]]; then
  printf 'missing UPSTREAM_REPO (set it or add it to %s)\n' "$lock" >&2
  exit 1
fi

ref=$(git ls-remote "$repo" "refs/tags/$version^{}" | awk 'NR == 1 {print $1}')
if [[ -z $ref ]]; then
  ref=$(git ls-remote "$repo" "refs/tags/$version" | awk 'NR == 1 {print $1}')
fi
if [[ ! $ref =~ ^[0-9a-f]{40}$ ]]; then
  printf 'tag %s not found in %s\n' "$version" "$repo" >&2
  exit 1
fi

tmp=$(mktemp)
bak=$(mktemp)
trap 'rm -f "$tmp" "$bak"' EXIT
cp -p "$lock" "$bak"

{
  printf '# Pinned upstream source. Update with: make bump-upstream VERSION=vX.Y.Z\n'
  printf 'UPSTREAM_REPO=%s\n' "$repo"
  printf 'UPSTREAM_VERSION=%s\n' "$version"
  printf 'UPSTREAM_REF=%s\n' "$ref"
  printf 'PKG_RELEASE=1\n'
} > "$tmp"
chmod 644 "$tmp"
mv "$tmp" "$lock"
printf 'pinned upstream %s at %s\n' "$version" "$ref"

if (( verify )); then
  if ! make fetch || ! make all; then
    mv "$bak" "$lock"
    printf 'verification failed; restored %s\n' "$lock" >&2
    exit 1
  fi
fi
