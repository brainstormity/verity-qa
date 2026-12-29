#!/usr/bin/env bash
# Starts the sample shop and the dashboard together for local use. Ctrl+C stops both.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || cp .env.example .env
set -a; . ./.env; set +a
[ -d apps/dashboard/web/dist ] || npm run build

npx tsx apps/shop/src/server.ts &
SHOP=$!
NODE_OPTIONS=--disable-warning=ExperimentalWarning npx tsx apps/dashboard/server/index.ts &
DASH=$!
trap 'kill $SHOP $DASH 2>/dev/null' INT TERM EXIT
echo "ShopLite:  http://${HOST:-127.0.0.1}:${SHOP_PORT:-5300}"
echo "Dashboard: http://${HOST:-127.0.0.1}:${DASHBOARD_PORT:-5310}"
wait
