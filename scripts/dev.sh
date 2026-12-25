#!/usr/bin/env bash
set -euo pipefail

# Was: cd "$(dirname "$0")"          — that's now scripts/, not the root
cd "$(dirname "$0")/.."              # ← go UP one level to the repo root

BACKEND_PID=""
WORKER_PID=""
FRONTEND_PID=""

cleanup() {
  echo ""
  echo "Shutting down..."
  [ -n "$FRONTEND_PID" ] && kill "$FRONTEND_PID" 2>/dev/null || true
  [ -n "$WORKER_PID" ] && kill "$WORKER_PID" 2>/dev/null || true
  [ -n "$BACKEND_PID" ] && kill "$BACKEND_PID" 2>/dev/null || true
  wait 2>/dev/null || true
  exit 0
}
trap cleanup EXIT INT TERM

echo "Starting backend (FastAPI on :8080)..."
(cd backend && uv run fastapi dev --host 127.0.0.1 --port 8080) &
BACKEND_PID=$!

echo "Starting health-data worker..."
(cd backend && uv run python -m app.worker) &
WORKER_PID=$!

echo "Starting frontend (Vite on :5173)..."
(cd frontend && npm run dev) &
FRONTEND_PID=$!

echo ""
echo "Backend:  http://localhost:8080"
echo "Frontend: http://localhost:5173"
echo "Press Ctrl+C to stop all processes."
echo ""

wait
