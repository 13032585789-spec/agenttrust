#!/usr/bin/env bash
# Run agenttrust with secrets from a .env file (KEY=VALUE lines) without printing them.
# usage: scripts/run_with_env.sh /path/to/.env [agenttrust args...]
set -euo pipefail
ENV_FILE="$1"; shift
[ -f "$ENV_FILE" ] || { echo "error: $ENV_FILE not found" >&2; exit 1; }
while IFS= read -r line || [ -n "$line" ]; do
  line="${line%$'\r'}"                       # tolerate Windows line endings
  [[ -z "$line" || "$line" == \#* ]] && continue
  export "${line%%=*}=${line#*=}"
done < "$ENV_FILE"
[ -n "${ANTHROPIC_API_KEY:-}" ] || { echo "error: ANTHROPIC_API_KEY is empty in $ENV_FILE" >&2; exit 1; }
cd "$(dirname "$0")/.."
exec python3 -m agenttrust.core.cli "$@"
