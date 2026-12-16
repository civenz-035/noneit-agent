#!/usr/bin/env bash
# Merge shell env files into one systemd-safe EnvironmentFile.
#
# systemd ignores `export KEY=value` lines (shell syntax), so a vault written
# for shells silently loses every variable in the unit. This helper strips the
# prefix, keeps only KEY=value lines, and writes a 0600 file the unit loads
# last (so it wins over the raw .env / .env.secret).
#
# Usage: make_systemd_env.sh OUT [FILE...]
set -euo pipefail

out="${1:?usage: make_systemd_env.sh OUT [FILE...]}"
shift || true

umask 077
tmp="$(mktemp "${out}.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
: > "$tmp"

for src in "$@"; do
    [ -f "$src" ] || continue
    sed -E 's/^[[:space:]]*export[[:space:]]+//' "$src" \
        | tr -d '\r' \
        | grep -E '^[A-Za-z_][A-Za-z0-9_]*=' >> "$tmp" || true
done

if [ ! -s "$tmp" ]; then
    echo "make_systemd_env: no KEY=value lines found in: $*" >&2
    exit 1
fi

mv -f "$tmp" "$out"
trap - EXIT
chmod 600 "$out"
echo "wrote $out ($(wc -l < "$out") vars, mode $(stat -c %a "$out" 2>/dev/null || echo '?'))"
