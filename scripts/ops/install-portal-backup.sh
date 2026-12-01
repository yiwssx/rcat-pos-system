#!/usr/bin/env bash
# Authorized local operator only; never auto-run from CI or application startup.
# Does not change the historical nonpayment policy or install retention.
set -euo pipefail
set +x
umask 077
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
fail() { printf 'PORTAL_BACKUP_INSTALL=BLOCKED %s\n' "$*" >&2; exit 1; }
[[ "${1:-}" == --apply && "$#" == 1 && "$EUID" == 0 ]] || fail "root and explicit --apply required"
ROOT=/opt/rcat-pos-system
[[ "$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" == "$ROOT" ]] || fail "expected canonical portal checkout"
NAME=rcat-pos-portal-backup
SRC="$ROOT/infra/onprem/systemd"
LIB=/usr/local/lib/rcat-pos
APPROVAL=/etc/rcat-pos/portal-backup.approved
RUNNER="$LIB/portal-scheduled-backup.py"
SERVICE="/etc/systemd/system/$NAME.service"
TIMER="/etc/systemd/system/$NAME.timer"
exec 9>/run/rcat-pos-portal-backup-install.lock
flock -n 9 || fail "installation already running"

# Refuse conflicting known timers, including disabled installed legacy units.
# Do not disable or replace something the operator already configured.
timers=$(systemctl list-unit-files --type=timer --no-legend --no-pager | awk '{print $1}')
while IFS= read -r unit; do
  [[ -n "$unit" && "$unit" != "$NAME.timer" ]] || continue
  if [[ "$unit" =~ (rcat.*pos.*(backup|restic)|(backup|restic).*rcat.*pos) ]]; then
    fail "existing POS backup timer: $unit"
  fi
  if [[ "$unit" =~ (backup|restic|rclone) ]]; then
    text=$(systemctl cat "$unit" "${unit%.timer}.service" 2>/dev/null || true)
    if grep -Eqi 'rcat-pos-system|rcat-pos-backup|rcat_pos_staging|rcat-pos-staging' <<< "$text"; then
      fail "potential existing backup timer: $unit"
    fi
  fi
done <<< "$timers"
# Conventional system and per-user cron definitions; print only file path.
for f in /etc/crontab /etc/cron.d/* /var/spool/cron/* /var/spool/cron/crontabs/*; do
  [[ -f "$f" ]] || continue
  if awk '!/^[[:space:]]*#/ && /rcat-pos-system|rcat-pos-backup|rcat_pos_staging|rcat-pos-staging/ && /backup|restic|pg_dump/ {found=1} END {exit !found}' "$f"; then
    fail "potential existing POS cron backup: $f"
  fi
done
# Existing same-name unit must be our exact installed template; no overrides.
for unit in "$NAME.service" "$NAME.timer"; do
  fragment=$(systemctl show -p FragmentPath --value "$unit" 2>/dev/null || true)
  dropins=$(systemctl show -p DropInPaths --value "$unit" 2>/dev/null || true)
  [[ -z "$dropins" && ( -z "$fragment" || "$fragment" == "/etc/systemd/system/$unit" ) ]] ||
    fail "existing custom unit or override: $unit"
done
check_file() {
  local source=$1 target=$2
  if [[ -e "$target" || -L "$target" ]]; then
    [[ -f "$target" && ! -L "$target" && "$(stat -c %u "$target")" == 0 ]] ||
      fail "existing unsafe target: $target"
    (( (8#$(stat -c %a "$target") & 022) == 0 )) || fail "existing writable target: $target"
    cmp -s "$source" "$target" || fail "existing different file: $target"
  fi
}
check_file "$ROOT/scripts/ops/portal-scheduled-backup.py" "$RUNNER"
check_file "$SRC/$NAME.service.example" "$SERVICE"
check_file "$SRC/$NAME.timer.example" "$TIMER"
if [[ -e "$APPROVAL" || -L "$APPROVAL" ]]; then
  [[ -f "$APPROVAL" && ! -L "$APPROVAL" && "$(stat -c %u "$APPROVAL")" == 0 &&
     "$(stat -c %a "$APPROVAL")" == 600 && "$(cat "$APPROVAL")" == rcat-pos-portal-online-backup-v1 ]] ||
    fail "existing different or unsafe approval"
fi

# Read-only preflight, existing destination and actual quota; no service changes.
python3 "$ROOT/scripts/ops/portal-scheduled-backup.py" check
systemd-analyze calendar '*-*-* 00:00:00 Asia/Bangkok' >/dev/null
systemd-analyze calendar '*-*-* 12:00:00 Asia/Bangkok' >/dev/null
safe_directory() {
  local dir=$1 mode=$2
  if [[ -e "$dir" || -L "$dir" ]]; then
    [[ -d "$dir" && ! -L "$dir" && "$(stat -c %u "$dir")" == 0 ]] ||
      fail "unsafe existing installation directory: $dir"
    (( (8#$(stat -c %a "$dir") & 022) == 0 )) || fail "writable installation directory: $dir"
  else
    install -d -m "$mode" -o root -g root "$dir"
  fi
}
safe_directory "$LIB" 0755
safe_directory /etc/rcat-pos 0700
install -m 0644 -o root -g root "$ROOT/scripts/ops/portal-scheduled-backup.py" "$RUNNER"
install -m 0644 -o root -g root "$SRC/$NAME.service.example" "$SERVICE"
install -m 0644 -o root -g root "$SRC/$NAME.timer.example" "$TIMER"
if [[ ! -e "$APPROVAL" ]]; then printf '%s\n' rcat-pos-portal-online-backup-v1 > "$APPROVAL"; fi
systemd-analyze verify "$SERVICE" "$TIMER"
systemctl daemon-reload
# Reuse a working matching timer without restarting a service or duplicating a schedule.
if systemctl is-enabled --quiet "$NAME.timer" && systemctl is-active --quiet "$NAME.timer"; then
  if systemctl is-failed --quiet "$NAME.service"; then
    fail "existing timer is active but its backup service failed"
  fi
  python3 - <<'PYRECEIPT'
import datetime, json
from pathlib import Path
p = Path("/var/lib/rcat-pos-portal-backup/last-success.json")
try:
    receipt = json.loads(p.read_text())
    age = datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(receipt["verifiedAt"])
    if not receipt["readbackVerified"] or not 0 <= age.total_seconds() <= 86400:
        raise ValueError()
except (OSError, KeyError, ValueError, TypeError):
    raise SystemExit("PORTAL_BACKUP_INSTALL=BLOCKED existing timer has no fresh successful receipt")
PYRECEIPT
  echo "PORTAL_BACKUP_TIMER=ALREADY_ACTIVE"
else
  # Prove actual backup and remote readback before enabling future runs.
  if ! systemctl start "$NAME.service"; then
    journalctl -u "$NAME.service" -n 15 --no-pager
    fail "first backup failed; timer not enabled"
  fi
  systemctl enable --now "$NAME.timer"
fi
systemctl is-enabled --quiet "$NAME.timer"
systemctl is-active --quiet "$NAME.timer"
journalctl -u "$NAME.service" -n 12 --no-pager
systemctl list-timers "$NAME.timer" --all --no-pager
echo "PORTAL_BACKUP_INSTALL=PASS"
