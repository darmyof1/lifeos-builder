#!/usr/bin/env bash
# Run as the user builder, after "claude setup-token". Keeps the token in a private file; shows nothing.
set -euo pipefail
[ "$(id -un)" = builder ] || { echo "Run this as the user builder."; exit 1; }
f="$HOME/.config/builder/claude-token"; umask 077; mkdir -p "$(dirname "$f")"
read -rsp "Paste the token and press Enter (nothing is shown): " t; echo
t="$(printf %s "$t" | tr -d '[:space:]')"
[ ${#t} -gt 40 ] || { echo "That is too short for a token. Nothing saved."; exit 1; }
printf %s "$t" > "$f"; chmod 600 "$f"; echo "Saved."
