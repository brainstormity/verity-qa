#!/usr/bin/env bash
# Installs Verity QA as two systemd services (sample shop + dashboard) for the current user.
# Usage: bash scripts/install-services.sh        (run from the repository root, needs sudo)
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RUN_USER="${SUDO_USER:-$USER}"
cd "$APP_DIR"

[ -f .env ] || { cp .env.example .env; echo "Created .env from .env.example. Review it (HOST=0.0.0.0 to reach it from your network)."; }
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
.venv/bin/python -m playwright install chromium

for unit in verity-shop verity-dashboard; do
  sed -e "s#__APP_DIR__#${APP_DIR}#g" -e "s#__USER__#${RUN_USER}#g" "deploy/systemd/${unit}.service" | sudo tee "/etc/systemd/system/${unit}.service" > /dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now verity-shop verity-dashboard
sleep 3
systemctl --no-pager --lines=0 status verity-shop verity-dashboard || true
echo "Dashboard: http://$(hostname -I | awk '{print $1}'):${DASHBOARD_PORT:-5310}"
