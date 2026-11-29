#!/usr/bin/env bash
# Owner-approved restricted-pilot retention. Initial run is strictly no-op.
set -euo pipefail
set +x
umask 077
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
fail() { printf 'PORTAL_RETENTION_INSTALL=BLOCKED %s\n' "$*" >&2; exit 1; }
[[ "$#" == 1 && "$1" == --apply && "$EUID" == 0 ]] || fail 'root and explicit --apply required'
ROOT=/opt/rcat-pos-system
[[ "$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" == "$ROOT" ]] || fail 'expected canonical portal checkout'
LIB=/usr/local/lib/rcat-pos
CONF=/etc/rcat-pos
NAME=rcat-pos-portal-retention
SRC="$ROOT/infra/onprem/systemd"
SERVICE="/etc/systemd/system/$NAME.service"
TIMER="/etc/systemd/system/$NAME.timer"
exec 9>/run/rcat-pos-portal-retention-install.lock
flock -n 9 || fail 'installation already running'
for dir in "$LIB" "$CONF"; do
  [[ -d "$dir" && ! -L "$dir" && "$(realpath "$dir")" == "$dir" && "$(stat -c %u "$dir")" == 0 ]] || fail 'existing protected directory missing or unsafe'
  (( (8#$(stat -c %a "$dir") & 022) == 0 )) || fail 'existing protected directory writable'
done
check_file() {
  local source=$1 target=$2
  if [[ -e "$target" || -L "$target" ]]; then
    [[ -f "$target" && ! -L "$target" && "$(stat -c %u "$target")" == 0 ]] || fail 'unsafe existing installed file'
    (( (8#$(stat -c %a "$target") & 022) == 0 )) || fail 'writable installed file'
    cmp -s "$source" "$target" || fail 'different existing installed file'
  fi
}
for unit in "$NAME.service" "$NAME.timer"; do
  fragment=$(systemctl show -p FragmentPath --value "$unit" 2>/dev/null || true)
  dropins=$(systemctl show -p DropInPaths --value "$unit" 2>/dev/null || true)
  [[ -z "$dropins" && ( -z "$fragment" || "$fragment" == "/etc/systemd/system/$unit" ) ]] || fail 'custom retention unit or override'
done
for file in portal-scheduled-backup.py portal-watchdog.py; do
  [[ -f "$LIB/$file" ]] || fail 'existing backup/watchdog runner missing'
  check_file "$ROOT/scripts/ops/$file" "$LIB/$file"
done
for file in portal-retention.py portal-retention-preview.py portal-migration-plan.py; do
  check_file "$ROOT/scripts/ops/$file" "$LIB/$file"
done
check_file "$SRC/$NAME.service.example" "$SERVICE"
check_file "$SRC/$NAME.timer.example" "$TIMER"
# Capture the reviewed 054 migration hashes once, not from a mutable checkout
# on future root timer runs. No live database paths or secrets in this file.
manifest=$(mktemp /run/rcat-pos-retention-manifest.XXXXXX)
trap 'rm -f "$manifest"' EXIT
python3 - "$ROOT" > "$manifest" <<'PY'
import json, runpy, sys
from pathlib import Path
root = Path(sys.argv[1])
planner = runpy.run_path(str(root / 'scripts/ops/portal-migration-plan.py'))
print(json.dumps(planner['inventory'](root), sort_keys=True))
PY
check_file "$manifest" "$LIB/portal-retention-manifest.json"
systemd-analyze calendar '*-*-* 02:00:00 Asia/Bangkok' >/dev/null
for file in portal-retention.py portal-retention-preview.py portal-migration-plan.py; do
  [[ -e "$LIB/$file" ]] || install -m 0644 -o root -g root "$ROOT/scripts/ops/$file" "$LIB/$file"
done
[[ -e "$LIB/portal-retention-manifest.json" ]] || install -m 0644 -o root -g root "$manifest" "$LIB/portal-retention-manifest.json"
# Never reset existing approvals/holds, nor start an apply job during install.
python3 -I "$LIB/portal-retention.py" --initialize-noop || fail 'initial no-op scope or review failed; timer not newly enabled'
[[ -e "$SERVICE" ]] || install -m 0644 -o root -g root "$SRC/$NAME.service.example" "$SERVICE"
[[ -e "$TIMER" ]] || install -m 0644 -o root -g root "$SRC/$NAME.timer.example" "$TIMER"
systemd-analyze verify "$SERVICE" "$TIMER"
systemctl daemon-reload
systemctl enable --now "$NAME.timer"
systemctl is-enabled --quiet "$NAME.timer"
systemctl is-active --quiet "$NAME.timer"
systemctl list-timers "$NAME.timer" --all --no-pager
echo 'PORTAL_RETENTION_INSTALL=PASS FIRST_RUN=NOOP'
