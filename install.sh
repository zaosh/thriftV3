#!/usr/bin/env bash
# install.sh — first-time setup for qstar (run ONCE on a new machine).
#
#   bash install.sh
#
# It checks Docker, generates a secure .env, builds the images, runs database
# migrations, seeds the first login + sample inventory, starts everything, and
# drops a double-click launcher on the desktop. After this, daily use is just:
#
#   bash run.sh          (or double-click the qstar launcher)
#
# Optional: export OPENAI_API_KEY before running to enable CV auto-fill on day 1
# (you can also add it to .env later).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
info()    { echo -e "${CYAN}▶ $*${NC}"; }
success() { echo -e "${GREEN}✓ $*${NC}"; }
warn()    { echo -e "${YELLOW}⚠ $*${NC}"; }
die()     { echo -e "${RED}✗ $*${NC}"; exit 1; }

gen_secret() {  # $1 = number of random bytes (hex output is 2x)
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex "$1"
  else
    python3 -c "import secrets,sys; print(secrets.token_hex(int(sys.argv[1])))" "$1"
  fi
}

echo ""
echo "╔══════════════════════════════════════╗"
echo "║        qstar — First-time setup      ║"
echo "╚══════════════════════════════════════╝"
echo ""

# ── 1. Prerequisites ─────────────────────────────────────────────────────────
info "Checking prerequisites..."
command -v docker >/dev/null 2>&1 || die "Docker is not installed. Install from https://docs.docker.com/get-docker/"
docker info >/dev/null 2>&1       || die "Docker is not running. Start it (e.g. sudo systemctl start docker) and re-run."
docker compose version >/dev/null 2>&1 || die "Docker Compose v2 not found. Update Docker Desktop or install the compose plugin."
success "Docker OK"

# ── 2. .env (generated once, with strong random secrets) ─────────────────────
if [ ! -f "$ROOT/.env" ]; then
  info "Creating .env from .env.example with freshly generated secrets..."
  cp "$ROOT/.env.example" "$ROOT/.env"

  SECRET_KEY="$(gen_secret 32)"     # 64 hex chars (>= 32 char minimum)
  PG_PW="$(gen_secret 18)"
  REDIS_PW="$(gen_secret 18)"

  # Read the (non-secret) user/db names the template ships with.
  # `|| true` keeps a missing line from tripping `set -e` before the fallback.
  PG_USER="$(grep -E '^POSTGRES_USER=' "$ROOT/.env" | cut -d= -f2 || true)"
  PG_DB="$(grep -E '^POSTGRES_DB=' "$ROOT/.env" | cut -d= -f2 || true)"
  PG_USER="${PG_USER:-thrift_user}"; PG_DB="${PG_DB:-thrift_store}"

  sed -i "s|^SECRET_KEY=.*$|SECRET_KEY=${SECRET_KEY}|"             "$ROOT/.env"
  sed -i "s|^POSTGRES_PASSWORD=.*$|POSTGRES_PASSWORD=${PG_PW}|"    "$ROOT/.env"
  sed -i "s|^REDIS_PASSWORD=.*$|REDIS_PASSWORD=${REDIS_PW}|"       "$ROOT/.env"
  # Keep the convenience URLs in .env internally consistent (compose composes its
  # own from the passwords, but this keeps non-docker tooling correct too).
  sed -i "s|^DATABASE_URL=.*$|DATABASE_URL=postgresql+asyncpg://${PG_USER}:${PG_PW}@postgres:5432/${PG_DB}|" "$ROOT/.env"
  sed -i "s|^REDIS_URL=.*$|REDIS_URL=redis://:${REDIS_PW}@redis:6379/0|" "$ROOT/.env"
  chmod 600 "$ROOT/.env" 2>/dev/null || true   # secrets — restrict to owner
  success ".env created with generated SECRET_KEY and database/redis passwords"
else
  success ".env already exists — leaving it untouched"
fi

# Optional: wire an OpenAI key for CV auto-fill (env var, else prompt on a TTY).
CV_STATE="off (color-only; add OPENAI_API_KEY to .env to enable auto-classify)"
CURRENT_KEY="$(grep -E '^OPENAI_API_KEY=' "$ROOT/.env" | cut -d= -f2- || true)"
if [ -z "$CURRENT_KEY" ]; then
  KEY_IN="${OPENAI_API_KEY:-}"
  if [ -z "$KEY_IN" ] && [ -t 0 ]; then
    echo ""
    read -rp "$(echo -e "${CYAN}Optional — paste an OpenAI API key to enable CV auto-fill (Enter to skip): ${NC}")" KEY_IN || true
  fi
  if [ -n "$KEY_IN" ]; then
    # Strip stray CR/whitespace and escape sed-special chars (&, |, \) so an odd
    # paste can't corrupt the line or abort the script.
    KEY_IN="$(printf '%s' "$KEY_IN" | tr -d '\r\n[:space:]')"
    KEY_ESC="$(printf '%s' "$KEY_IN" | sed -e 's/[&|\\]/\\&/g')"
    sed -i "s|^OPENAI_API_KEY=.*$|OPENAI_API_KEY=${KEY_ESC}|" "$ROOT/.env"
    CV_STATE="ON"
  fi
else
  CV_STATE="ON (key already in .env)"
fi

# Optional: point at a network (ZPL/Zebra-compatible) label printer so labels +
# barcodes print automatically at intake. Only prompts if not already configured.
PRINTER_CUR="$(grep -E '^PRINTER_HOST=' "$ROOT/.env" | cut -d= -f2- || true)"
PRINTER_STATE="not set — labels print once PRINTER_HOST in .env points at your printer"
if [ -z "$PRINTER_CUR" ] || [ "$PRINTER_CUR" = "192.168.1.100" ]; then
  if [ -t 0 ]; then
    echo ""
    read -rp "$(echo -e "${CYAN}Optional — your label printer's IP address on the network (Enter to skip): ${NC}")" PRINTER_IN || true
    if [ -n "$PRINTER_IN" ]; then
      PRINTER_IN="$(printf '%s' "$PRINTER_IN" | tr -d '\r\n[:space:]')"
      PRINTER_ESC="$(printf '%s' "$PRINTER_IN" | sed -e 's/[&|\\]/\\&/g')"
      sed -i "s|^PRINTER_HOST=.*$|PRINTER_HOST=${PRINTER_ESC}|" "$ROOT/.env"
      PRINTER_STATE="set to ${PRINTER_IN}:9100 — labels print at intake"
    fi
  fi
else
  PRINTER_STATE="set to ${PRINTER_CUR} — labels print at intake"
fi

# Load .env for the steps below (pg_isready, psql, launcher URL).
set -a
# shellcheck disable=SC1091
source "$ROOT/.env"
set +a
HTTP_PORT="${HTTP_PORT:-80}"
POSTGRES_USER="${POSTGRES_USER:-thrift_user}"
POSTGRES_DB="${POSTGRES_DB:-thrift_store}"

# ── 3. Image storage ─────────────────────────────────────────────────────────
mkdir -p "$ROOT/data/images/temp"
success "Image storage ready"

# ── 4. Build images ──────────────────────────────────────────────────────────
info "Building Docker images (first run downloads deps — can take ~10 min)..."
docker compose build
success "Images built"

# ── 5. Start datastores ──────────────────────────────────────────────────────
info "Starting PostgreSQL and Redis..."
docker compose up -d postgres redis

info "Waiting for PostgreSQL..."
TRIES=0
until docker compose exec -T postgres pg_isready -U "${POSTGRES_USER}" >/dev/null 2>&1; do
  TRIES=$((TRIES + 1))
  [ $TRIES -ge 60 ] && die "PostgreSQL did not become ready. Check: docker compose logs postgres"
  sleep 1
done
sleep 2
success "PostgreSQL ready"

# ── 6. Migrations ────────────────────────────────────────────────────────────
info "Running database migrations..."
docker compose run --rm --no-deps backend \
  sh -c "alembic -c migrations/alembic.ini upgrade head"
success "Migrations applied"

# ── 7. Seed first login (clean start — no demo data) ─────────────────────────
info "Seeding first login (clean start, no demo data)..."
docker compose run --rm --no-deps \
  -v "$ROOT/scripts:/scripts:z" \
  backend \
  sh -c "python /scripts/seed_db.py"

# Verify the seed actually created at least one user — otherwise login is impossible.
USER_COUNT="$(docker compose exec -T postgres \
  psql -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -tAc "SELECT COUNT(*) FROM users" 2>/dev/null \
  | tr -d '[:space:]' || true)"
case "${USER_COUNT}" in
  ''|*[!0-9]*) die "Could not read user count from the database — check: docker compose logs" ;;
esac
[ "${USER_COUNT}" -lt 1 ] && die "Seeding did not create any users — login would be impossible. Check: docker compose logs"
success "Database seeded (${USER_COUNT} users present)"

# ── 8. Start everything ──────────────────────────────────────────────────────
info "Starting all services..."
docker compose up -d

# ── 9. Wait for the app ──────────────────────────────────────────────────────
info "Waiting for the app to answer (degraded health is OK — CV/printer optional)..."
TRIES=0
until curl -sf "http://localhost:${HTTP_PORT}/api/health" >/dev/null 2>&1; do
  TRIES=$((TRIES + 1))
  [ $TRIES -ge 90 ] && { warn "App not ready after 180s — check: docker compose logs backend"; break; }
  sleep 2
done
[ $TRIES -lt 90 ] && success "App is up"

# ── 10. Desktop launcher (one-click daily run) ───────────────────────────────
LAUNCHER="$ROOT/qstar.desktop"
cat > "$LAUNCHER" <<EOF
[Desktop Entry]
Type=Application
Name=qstar
Comment=Start qstar and open it in the browser
Exec=bash -c "cd '$ROOT' && bash run.sh"
Icon=utilities-terminal
Terminal=true
Categories=Utility;
EOF
chmod +x "$LAUNCHER"
if [ -d "$HOME/Desktop" ]; then
  cp "$LAUNCHER" "$HOME/Desktop/qstar.desktop" 2>/dev/null && chmod +x "$HOME/Desktop/qstar.desktop" 2>/dev/null || true
  gio set "$HOME/Desktop/qstar.desktop" metadata::trusted true 2>/dev/null || true
  success "Desktop launcher installed (double-click 'qstar' to start each day)"
else
  success "Launcher created at $LAUNCHER"
fi

# ── Done ─────────────────────────────────────────────────────────────────────
echo ""
echo -e "${GREEN}╔══════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║              qstar is ready!                     ║${NC}"
echo -e "${GREEN}╚══════════════════════════════════════════════════╝${NC}"
echo ""
echo -e "  App:      ${CYAN}http://localhost:${HTTP_PORT}${NC}"
echo -e "  API docs: ${CYAN}http://localhost:${HTTP_PORT}/api/docs${NC}"
echo ""
echo -e "  Login:"
echo -e "    ${YELLOW}admin${NC}  / admin1234   (admin — full access)"
echo -e "    ${YELLOW}staff1${NC} / staff1234   (staff — intake + checkout)"
echo -e "    ${RED}Change these passwords before real use.${NC}"
echo ""
echo -e "  CV auto-fill:  ${CYAN}${CV_STATE}${NC}"
echo -e "  Label printer: ${CYAN}${PRINTER_STATE}${NC}"
echo ""
echo -e "  Daily use:   ${CYAN}bash run.sh${NC}  (or double-click the qstar launcher)"
echo -e "  Pause:       ${CYAN}docker compose stop${NC}   (keeps containers; auto-restarts on reboot)"
echo -e "  Logs:        ${CYAN}docker compose logs -f${NC}"
echo -e "  Change a password: ${CYAN}docker compose exec backend python manage.py change_password --username admin --password <new>${NC}"
echo -e "  Load sample data (evaluation only): ${CYAN}docker compose run --rm --no-deps -v \"$ROOT/scripts:/scripts:z\" backend python /scripts/seed_db.py --with-demo${NC}"
echo ""
echo -e "  ${YELLOW}To survive a power cycle, make sure Docker starts on boot:${NC}"
echo -e "    ${CYAN}sudo systemctl enable docker${NC}   (skip on Docker Desktop — it manages its own autostart)"
echo ""

command -v xdg-open >/dev/null 2>&1 && xdg-open "http://localhost:${HTTP_PORT}" >/dev/null 2>&1 || true
