#!/usr/bin/env bash
set -euo pipefail

REMOTE="${DEPLOY_HOST:-deploy@178.105.205.216}"
REMOTE_DIR="/opt/apps/gasnotes-sim"

echo "→ Rsyncing files..."
rsync -az --delete \
  --exclude='.env' --exclude='.git/' --exclude='.github/' --exclude='node_modules/' \
  --exclude='.venv/' --exclude='sim_rooms/' --exclude='tests/' --exclude='__pycache__/' \
  . "$REMOTE:$REMOTE_DIR"

echo "→ Rebuilding and restarting..."
ssh "$REMOTE" "cd $REMOTE_DIR && docker compose -f compose.main.yaml up -d --build"

echo "→ Waiting for health..."
for _ in $(seq 1 30); do
  if ssh "$REMOTE" "curl -fsS http://127.0.0.1:4700/healthz >/dev/null"; then
    echo "✓ Deployed — https://sim.rolinek.at"; exit 0
  fi
  sleep 2
done
echo "✗ Health check failed" >&2; exit 1
