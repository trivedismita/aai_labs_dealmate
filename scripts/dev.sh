#!/usr/bin/env bash
# Bring the whole stack up locally: Postgres, migrations, seed data, the API,
# and the Next.js dev server. Safe to re-run — every step is idempotent.
#
#   ./scripts/dev.sh            # set up if needed, then run backend + frontend
#   ./scripts/dev.sh setup      # set up only, start nothing
#   ./scripts/dev.sh backend    # just the API, in the foreground
#   ./scripts/dev.sh frontend   # just the UI, in the foreground
#   ./scripts/dev.sh seed       # re-seed demo deals and the demo account
#   ./scripts/dev.sh reset      # drop the database volume and rebuild from zero
#
# Ctrl-C stops everything it started.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

VENV="$REPO_ROOT/.venv"
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-3000}"
LOG_DIR="$REPO_ROOT/.dev-logs"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
info() { printf '  %s\n' "$*"; }
die()  { printf '\033[31merror:\033[0m %s\n' "$*" >&2; exit 1; }

compose() {
  if docker compose version >/dev/null 2>&1; then docker compose "$@"
  elif command -v docker-compose >/dev/null 2>&1; then docker-compose "$@"
  else die "docker compose is not available — install Docker, or point DATABASE_URL at your own Postgres 16 + pgvector"
  fi
}

ensure_env() {
  if [[ ! -f .env ]]; then
    cp .env.example .env
    info "wrote .env from .env.example"
  fi
  # The browser talks to the API directly, so the frontend needs its own copy of
  # the base URL at build time. Next only reads NEXT_PUBLIC_* from its own dir.
  if [[ ! -f frontend/.env.local ]]; then
    printf 'NEXT_PUBLIC_API_BASE=http://localhost:%s\n' "$BACKEND_PORT" > frontend/.env.local
    info "wrote frontend/.env.local"
  fi
}

ensure_db() {
  bold "database"
  compose up -d db >/dev/null
  for _ in $(seq 1 60); do
    if compose exec -T db pg_isready -U dealmate >/dev/null 2>&1; then
      info "postgres ready on 127.0.0.1:5432"
      return 0
    fi
    sleep 1
  done
  die "postgres did not become ready — check \`docker compose logs db\`"
}

ensure_venv() {
  bold "python"
  if [[ ! -x "$VENV/bin/python" ]]; then
    python3 -m venv "$VENV"
    info "created .venv"
  fi
  # shellcheck disable=SC1091
  source "$VENV/bin/activate"
  if ! python -c "import fastapi, sqlalchemy, alembic, argon2, psycopg2, pgvector" 2>/dev/null; then
    info "installing backend requirements"
    python -m pip install --upgrade pip -q
    python -m pip install -q -r requirements.txt -r backend/requirements.txt
  fi
  info "$(python -V)"
}

ensure_migrations() {
  bold "migrations"
  alembic -c backend/alembic.ini upgrade head 2>&1 | grep -E "Running upgrade|already at" || true
  info "schema at head"
}

ensure_seed() {
  bold "seed data"
  python backend/scripts/seed_dev_data.py "$@" | sed 's/^/  /'
}

ensure_node_modules() {
  bold "node"
  command -v npm >/dev/null 2>&1 || die "npm is not on PATH — install Node 20+"
  if [[ ! -d frontend/node_modules ]]; then
    info "installing frontend dependencies (this takes a minute)"
    (cd frontend && npm install --no-fund --no-audit)
  fi
  info "node $(node -v)"
}

run_backend() {
  # shellcheck disable=SC1091
  source "$VENV/bin/activate"
  # Run from the repo root, not backend/: the app imports both `backend.app.*`
  # and `features.*`.
  exec uvicorn backend.app.main:app --reload --port "$BACKEND_PORT"
}

run_frontend() {
  cd frontend && exec npm run dev -- --port "$FRONTEND_PORT"
}

start_frontend_bg() {
  (cd frontend && npm run dev -- --port "$FRONTEND_PORT") \
    > "$LOG_DIR/frontend.log" 2>&1 &
  printf '%s' "$!"
}

run_both() {
  mkdir -p "$LOG_DIR"
  local backend_pid frontend_pid
  # shellcheck disable=SC1091
  source "$VENV/bin/activate"

  uvicorn backend.app.main:app --reload --port "$BACKEND_PORT" \
    > "$LOG_DIR/backend.log" 2>&1 &
  backend_pid=$!

  frontend_pid=$(start_frontend_bg)

  # A `next dev` that was SIGKILLed leaves its pid recorded, and the next start
  # refuses with "Another next dev server is already running" — then succeeds on
  # the retry, having noticed the pid is dead. Ctrl-C here exits cleanly and
  # never hits this, but a `kill -9` from anywhere else would otherwise leave
  # you staring at an empty port with the reason buried in a log file.
  sleep 4
  if grep -q "Another next dev server is already running" "$LOG_DIR/frontend.log" 2>/dev/null; then
    info "clearing a stale next dev lock and retrying"
    kill "$frontend_pid" 2>/dev/null || true
    frontend_pid=$(start_frontend_bg)
    sleep 4
  fi

  # shellcheck disable=SC2317
  cleanup() {
    printf '\nstopping…\n'
    kill "$backend_pid" "$frontend_pid" 2>/dev/null || true
    wait "$backend_pid" "$frontend_pid" 2>/dev/null || true
    exit 0
  }
  trap cleanup INT TERM

  bold "running"
  info "UI       http://localhost:$FRONTEND_PORT"
  info "API      http://localhost:$BACKEND_PORT"
  info "API docs http://localhost:$BACKEND_PORT/docs"
  info "log in as demo@example.com / dealmate-demo"
  info "logs in $LOG_DIR — Ctrl-C to stop both"
  printf '\n'
  tail -f "$LOG_DIR/backend.log" "$LOG_DIR/frontend.log"
}

case "${1:-run}" in
  setup)
    ensure_env; ensure_db; ensure_venv; ensure_migrations; ensure_seed; ensure_node_modules
    bold "ready — run ./scripts/dev.sh to start"
    ;;
  backend)  ensure_env; ensure_venv; run_backend ;;
  frontend) ensure_env; ensure_node_modules; run_frontend ;;
  seed)     ensure_env; ensure_venv; shift; ensure_seed "$@" ;;
  reset)
    ensure_env
    bold "resetting"
    compose down -v
    ensure_db; ensure_venv; ensure_migrations; ensure_seed
    bold "database rebuilt"
    ;;
  run)
    ensure_env; ensure_db; ensure_venv; ensure_migrations; ensure_seed; ensure_node_modules
    run_both
    ;;
  *) die "unknown command '${1}'. Try: setup | run | backend | frontend | seed | reset" ;;
esac
