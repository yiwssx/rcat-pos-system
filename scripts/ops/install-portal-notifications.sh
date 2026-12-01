#!/usr/bin/env bash
# Dedicated GitHub App credential and fixed issue-only notifier. Never re-use
# deployment-control credentials, run an application operation or read a slip.
set -euo pipefail
set +x
umask 077
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
fail() { printf 'PORTAL_NOTIFICATIONS_INSTALL=BLOCKED %s\n' "$*" >&2; exit 1; }
[[ "$#" == 4 && "$1" == --apply && "$EUID" == 0 && "$2" =~ ^[1-9][0-9]*$ && "$3" =~ ^[1-9][0-9]*$ ]] || fail 'root, app ID, installation ID and private PEM required'
ROOT=/opt/rcat-pos-system
[[ "$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" == "$ROOT" ]] || fail 'expected canonical portal checkout'
LIB=/usr/local/lib/rcat-pos
CONF=/etc/rcat-pos/portal-notifications
STATE=/var/lib/rcat-pos-portal-notifications
NAME=rcat-pos-portal-notifications
SRC="$ROOT/infra/onprem/systemd"
SERVICE="/etc/systemd/system/$NAME.service"
TIMER="/etc/systemd/system/$NAME.timer"
exec 9>/run/rcat-pos-portal-notifications-install.lock
flock -n 9 || fail 'installation already running'
for dir in "$LIB" /etc/rcat-pos; do
  [[ -d "$dir" && ! -L "$dir" && "$(realpath "$dir")" == "$dir" && "$(stat -c %u "$dir")" == 0 ]] || fail 'protected parent missing or unsafe'
  (( (8#$(stat -c %a "$dir") & 022) == 0 )) || fail 'protected parent writable'
done
for dir in "$CONF" "$STATE"; do
  if [[ ! -e "$dir" && ! -L "$dir" ]]; then install -d -m 0700 -o root -g root "$dir"; fi
  [[ -d "$dir" && ! -L "$dir" && "$(realpath "$dir")" == "$dir" && "$(stat -c %u:%a "$dir")" == 0:700 ]] || fail 'private directory unsafe'
done
check_file() {
  local source=$1 target=$2
  if [[ -e "$target" || -L "$target" ]]; then
    [[ -f "$target" && ! -L "$target" && "$(stat -c %u "$target")" == 0 ]] || fail 'unsafe installed file'
    (( (8#$(stat -c %a "$target") & 022) == 0 )) || fail 'writable installed file'
    cmp -s "$source" "$target" || fail 'different installed file'
  fi
}
[[ -f "$LIB/portal-watchdog.py" ]] || fail 'existing watchdog missing'
check_file "$ROOT/scripts/ops/portal-watchdog.py" "$LIB/portal-watchdog.py"
for unit in "$NAME.service" "$NAME.timer"; do
  fragment=$(systemctl show -p FragmentPath --value "$unit" 2>/dev/null || true)
  dropins=$(systemctl show -p DropInPaths --value "$unit" 2>/dev/null || true)
  [[ -z "$dropins" && ( -z "$fragment" || "$fragment" == "/etc/systemd/system/$unit" ) ]] || fail 'custom notification unit or override'
done
check_file "$ROOT/scripts/ops/portal-notifications.py" "$LIB/portal-notifications.py"
check_file "$SRC/$NAME.service.example" "$SERVICE"
check_file "$SRC/$NAME.timer.example" "$TIMER"
# Validate a private regular source owned by the invoking operator, never print
# or export its bytes. Root-owned installed key and IDs are immutable on retry.
python3 -I - "$2" "$3" "$4" "$CONF" <<'PY'
import json, os, stat, sys
from pathlib import Path
try:
    app, installation, source, target = sys.argv[1:]
    owner = int(os.environ.get("SUDO_UID", "0"))
    with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        info = os.fstat(f.fileno())
        assert info.st_uid == owner and stat.S_ISREG(info.st_mode) and not info.st_mode & 0o077
        assert 0 < info.st_size <= 16384
        key = f.read(16385)
    assert len(key) <= 16384 and key.startswith((b"-----BEGIN RSA PRIVATE KEY-----", b"-----BEGIN PRIVATE KEY-----"))
    root = Path(target)
    for name, value in (("app.pem", key),
                        ("app.json", (json.dumps({"appId":int(app),"installationId":int(installation)},sort_keys=True)+"\n").encode())):
        p = root / name
        if p.exists() or p.is_symlink():
            assert p.resolve(strict=True) == p and p.is_file() and p.stat().st_uid == 0 and stat.S_IMODE(p.stat().st_mode) == 0o600
            assert p.read_bytes() == value
        else:
            with os.fdopen(os.open(p, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as f:
                f.write(value)
                f.flush()
                os.fsync(f.fileno())
except Exception:
    raise SystemExit("PORTAL_NOTIFICATIONS_INSTALL=BLOCKED PRIVATE_APP_CONFIGURATION_INVALID")
PY
systemd-analyze calendar '*-*-* *:00/15:00' >/dev/null
[[ -e "$LIB/portal-notifications.py" ]] || install -m 0644 -o root -g root "$ROOT/scripts/ops/portal-notifications.py" "$LIB/portal-notifications.py"
# Initial genuine bot delivery verifies identity, exact repo, permissions and
# comment acceptance; no false incident simulation or forced maintenance job.
python3 -I "$LIB/portal-notifications.py" --test || fail 'test notification not verified; timer not newly enabled'
[[ -e "$SERVICE" ]] || install -m 0644 -o root -g root "$SRC/$NAME.service.example" "$SERVICE"
[[ -e "$TIMER" ]] || install -m 0644 -o root -g root "$SRC/$NAME.timer.example" "$TIMER"
systemd-analyze verify "$SERVICE" "$TIMER"
systemctl daemon-reload
systemctl enable --now "$NAME.timer"
systemctl is-enabled --quiet "$NAME.timer"
systemctl is-active --quiet "$NAME.timer"
systemctl list-timers "$NAME.timer" --all --no-pager
echo 'PORTAL_NOTIFICATIONS_INSTALL=PASS'
