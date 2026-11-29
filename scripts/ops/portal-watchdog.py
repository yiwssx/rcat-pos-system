#!/usr/bin/env python3
"""Read-only local watchdog for the existing restricted pilot backup.

The receipt records archive readback, not an isolated restore, provider quota,
or the current presence of a remote snapshot. No Drive, Docker, database,
configuration, network, service mutation or private data output.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

STATE = Path("/var/lib/rcat-pos-portal-backup")
UNIT = "rcat-pos-portal-backup"
WARNING_SECONDS = 15 * 3600  # 12 h cadence + 90 min service timeout + slack.
RPO_SECONDS = 24 * 3600
MAX_RECEIPT_BYTES = 16384


class Alert(Exception):
    """Only fixed reason codes are passed to this exception."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise Alert(reason)


def unit_state(unit: str, properties: tuple[str, ...]) -> dict[str, str]:
    try:
        result = subprocess.run(
            ["/usr/bin/systemctl", "show", "--no-pager",
             *["--property=" + prop for prop in properties], unit],
            text=True, capture_output=True, timeout=10,
            stdin=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
        )
        require(result.returncode == 0, "SYSTEMD_UNAVAILABLE")
        rows = [line.split("=", 1) for line in result.stdout.splitlines()]
        require(all(len(row) == 2 for row in rows), "SYSTEMD_INVALID")
        values = dict(rows)
        require(len(rows) == len(properties) and set(values) == set(properties),
                "SYSTEMD_INVALID")
        return values
    except (OSError, subprocess.SubprocessError) as exc:
        raise Alert("SYSTEMD_UNAVAILABLE") from exc


def read_receipt(state: Path) -> dict:
    # Use the opened directory fd and O_NOFOLLOW so even a replaced path cannot
    # redirect the root watchdog to a different file. Do not create anything.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    dirfd = os.open(state, flags)
    try:
        info = os.fstat(dirfd)
        require(info.st_uid == os.geteuid() and not info.st_mode & 0o077,
                "RECEIPT_UNSAFE")
        fd = os.open("last-success.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=dirfd)
        with os.fdopen(fd, "rb") as file:
            info = os.fstat(file.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                    and not info.st_mode & 0o077 and 0 < info.st_size <= MAX_RECEIPT_BYTES,
                    "RECEIPT_UNSAFE")
            raw = file.read(MAX_RECEIPT_BYTES + 1)
        require(len(raw) <= MAX_RECEIPT_BYTES, "RECEIPT_INVALID")
        receipt = json.loads(raw)
        require(isinstance(receipt, dict), "RECEIPT_INVALID")
        return receipt
    finally:
        os.close(dirfd)


def receipt_age(receipt: dict, now: dt.datetime) -> int:
    require(receipt.get("readbackVerified") is True, "RECEIPT_UNVERIFIED")
    ids = [receipt.get(k) for k in ("databaseSnapshot", "rolesSnapshot")]
    require(all(isinstance(i, str) and re.fullmatch(r"[0-9a-f]{64}", i) for i in ids)
            and ids[0] != ids[1], "RECEIPT_INVALID")
    require(all(type(receipt.get(k)) is int and receipt[k] > 0
                for k in ("databaseBytes", "roleBytes")), "RECEIPT_INVALID")
    run = receipt.get("runTag")
    require(isinstance(run, str) and re.fullmatch(r"rcat-pos-backup-[0-9]{8}T[0-9]{12}Z", run),
            "RECEIPT_INVALID")
    started = dt.datetime.fromisoformat(receipt["backupStartedAt"])
    verified = dt.datetime.fromisoformat(receipt["verifiedAt"])
    require(started.tzinfo is not None and verified.tzinfo is not None
            and started <= verified <= now + dt.timedelta(minutes=5),
            "RECEIPT_TIME_INVALID")
    require(started.strftime("rcat-pos-backup-%Y%m%dT%H%M%S%fZ") == run
            and started.utcoffset() == dt.timedelta(0), "RECEIPT_TIME_INVALID")
    # The database snapshot is no earlier than backupStartedAt. Use that
    # conservative age, not the later verification time, for the RPO bound.
    return max(0, int((now - started).total_seconds()))


def inspect(state: Path, now: dt.datetime, show=unit_state) -> int:
    timer = show(UNIT + ".timer", ("LoadState", "ActiveState", "SubState", "UnitFileState"))
    require(timer["LoadState"] == "loaded" and timer["ActiveState"] == "active"
            and timer["SubState"] in {"waiting", "running"}
            and timer["UnitFileState"] == "enabled", "BACKUP_TIMER_INACTIVE")
    job = show(UNIT + ".service", ("LoadState", "ActiveState", "Result"))
    require(job["LoadState"] == "loaded", "BACKUP_SERVICE_UNAVAILABLE")
    require(job["ActiveState"] in {"inactive", "activating", "active", "deactivating"}
            and job["Result"] == "success", "BACKUP_SERVICE_FAILED")
    try:
        return receipt_age(read_receipt(state), now)
    except FileNotFoundError as exc:
        raise Alert("RECEIPT_MISSING") from exc
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as exc:
        raise Alert("RECEIPT_INVALID") from exc


def main() -> int:
    try:
        age = inspect(STATE, dt.datetime.now(dt.timezone.utc))
        if age >= RPO_SECONDS:
            raise Alert("RPO_BREACH")
        if age >= WARNING_SECONDS:
            raise Alert("BACKUP_OVERDUE")
        print(f"RCAT_POS_PORTAL_WATCHDOG=PASS AGE_MINUTES={age // 60}")
        return 0
    except Alert as exc:
        # Fixed reason only; never disclose timestamps, snapshots, paths or IDs.
        print("RCAT_POS_PORTAL_WATCHDOG=ALERT REASON=" + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
