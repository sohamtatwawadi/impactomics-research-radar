#!/usr/bin/env bash
# Start ImpactOmics Research Radar locally:   ./run.sh          (this computer only)
#                                              ./run.sh --lan    (phones on the same Wi-Fi; needs RADAR_PASSWORD)
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  echo "First run: creating Python environment..."
  if command -v uv >/dev/null 2>&1; then uv venv -q -p 3.12 .venv && uv pip install -q -p .venv -r requirements.txt
  else python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; fi
fi
[ -f .env ] && set -a && . ./.env && set +a

if ! curl -sf "${OLLAMA_URL:-http://localhost:11434}/api/tags" >/dev/null; then
  echo "Note: Ollama is not running - papers will be collected without AI summaries."
  echo "      Start it with:  brew services start ollama"
fi

if [ "${1:-}" = "--lan" ]; then
  if [ -z "${RADAR_PASSWORD:-}" ]; then echo "Set RADAR_PASSWORD in .env before using --lan." >&2; exit 1; fi
  IP=$(ipconfig getifaddr en0 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}')
  echo "Open on your phone (same Wi-Fi): http://${IP}:8000   (user: any, password: RADAR_PASSWORD)"
  exec .venv/bin/python -m radar serve --lan
fi
echo "Open http://localhost:8000"
exec .venv/bin/python -m radar serve
