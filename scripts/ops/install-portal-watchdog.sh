#!/usr/bin/env bash
# Installs only the approved watchdog. No backup, DB, app or external alert action.
set -euo pipefail
set +x
umask 077
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
fail() { printf 'PORTAL_WATCHDOG_INSTALL=BLOCKED %s\n' "$*" >&2; exit 1; }
[[ "$#" == 1 && "${1:-}" == --apply && "$EUID" == 0 ]] || fail "root and explicit --apply required"
ROOT=/opt/rcat-pos-system
[[ "$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" == "$ROOT" ]] || fail "expected canonical portal checkout"
NAME=rcat-pos-portal-watchdog
LIB=/usr/local/lib/rcat-pos
RUNNER="$LIB/portal-watchdog.py"
SRC="$ROOT/infra/onprem/systemd"
SERVICE="/etc/systemd/system/$NAME.service"
TIMER="/etc/systemd/system/$NAME.timer"
exec 9>/run/rcat-pos-portal-watchdog-install.lock
flock -n 9 || fail "installation already running"
# The previously approved backup installation must already exist. Do not
# initialize directories or modify that installation to make the monitor pass.
[[ -d "$LIB" && ! -L "$LIB" && "$(stat -c %u "$LIB")" == 0 ]] || fail "existing backup library missing or unsafe"
(( (8#$(stat -c %a "$LIB") & 022) == 0 )) || fail "existing backup library writable"
check_file() {
  local source=$1 target=$2
  if [[ -e "$target" || -L "$target" ]]; then
    [[ -f "$target" && ! -L "$target" && "$(stat -c %u "$target")" == 0 ]] || fail "unsafe existing watchdog file"
    (( (8#$(stat -c %a "$target") & 022) == 0 )) || fail "writable existing watchdog file"
    cmp -s "$source" "$target" || fail "different existing watchdog file"
  fi
}
for unit in "$NAME.service" "$NAME.timer"; do
  fragment=$(systemctl show -p FragmentPath --value "$unit" 2>/dev/null || true)
  dropins=$(systemctl show -p DropInPaths --value "$unit" 2>/dev/null || true)
  [[ -z "$dropins" && ( -z "$fragment" || "$fragment" == "/etc/systemd/system/$unit" ) ]] || fail "custom watchdog unit or override"
done
check_file "$ROOT/scripts/ops/portal-watchdog.py" "$RUNNER"
check_file "$SRC/$NAME.service.example" "$SERVICE"
check_file "$SRC/$NAME.timer.example" "$TIMER"
python3 "$ROOT/scripts/ops/portal-watchdog.py" || fail "existing backup not healthy; do not change backup service"
systemd-analyze calendar '*-*-* *:00/15:00' >/dev/null
install -m 0644 -o root -g root "$ROOT/scripts/ops/portal-watchdog.py" "$RUNNER"
install -m 0644 -o root -g root "$SRC/$NAME.service.example" "$SERVICE"
install -m 0644 -o root -g root "$SRC/$NAME.timer.example" "$TIMER"
systemd-analyze verify "$SERVICE" "$TIMER"
systemctl daemon-reload
systemctl start "$NAME.service" || fail "watchdog check failed; timer not enabled by this invocation"
systemctl enable --now "$NAME.timer"
systemctl is-enabled --quiet "$NAME.timer"
systemctl is-active --quiet "$NAME.timer"
systemctl list-timers "$NAME.timer" --all --no-pager
echo "PORTAL_WATCHDOG_INSTALL=PASS"
