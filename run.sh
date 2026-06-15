#!/usr/bin/env bash
# run.sh — start qstar for daily use.  First time on a machine? run: bash install.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; CYAN='\033[0;36m'; NC='\033[0m'

[ -f "$ROOT/.env" ] || { echo -e "${RED}No .env found — run: bash install.sh${NC}"; exit 1; }

# shellcheck disable=SC1091
# `|| true` so a missing HTTP_PORT line can't trip `set -e` before the :-80 fallback.
HTTP_PORT="$(grep -E '^HTTP_PORT=' "$ROOT/.env" | cut -d= -f2 || true)"; HTTP_PORT="${HTTP_PORT:-80}"

echo -e "${GREEN}▶ Starting qstar...${NC}"
if ! docker compose up -d; then
  echo -e "${RED}✗ Failed to start.${NC} If the error mentions port ${HTTP_PORT} is in use,"
  echo -e "  set a different ${CYAN}HTTP_PORT${NC} in .env (e.g. HTTP_PORT=8080) and re-run."
  exit 1
fi

# Wait briefly for the web UI to answer.
for _ in $(seq 1 30); do
  curl -sf "http://localhost:${HTTP_PORT}/" >/dev/null 2>&1 && break
  sleep 1
done

URL="http://localhost:${HTTP_PORT}"
echo -e "${GREEN}✓ Running → ${CYAN}${URL}${NC}"
command -v xdg-open >/dev/null 2>&1 && xdg-open "$URL" >/dev/null 2>&1 &
disown 2>/dev/null || true
