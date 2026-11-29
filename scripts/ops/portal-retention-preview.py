#!/usr/bin/env python3
"""Read-only inventory for the approved 30d/90d restricted-pilot policy.

No retention execution, deletion, scheduling, backup, deploy, remote writes
(other than normal Restic read locks/cache), or secret/customer identifiers.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import re
import runpy
import sys

ROOT = Path("/opt/rcat-pos-system")
STATE = Path("/var/lib/rcat-pos-portal-backup")
ROLLOUT_LOCK = Path("/run/lock/rcat-pos-staging-054.lock")
POLICY = {"backupDays": 30, "slipDays": 90, "scope": "restricted_pilot"}
RUN = re.compile(r"rcat-pos-backup-[0-9]{8}T[0-9]{12}Z")
HEX = re.compile(r"[0-9a-f]{64}")
BASE_TAGS = {"rcat-pos-staging", "rcat-pos-portal"}
KINDS = {"postgres16": ("database", "/rcat-pos-staging.dump"),
         "rcat-pos-portal-roles": ("roles", "/rcat-pos-staging-roles.sql")}


class Blocked(Exception):
    pass


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise Blocked(reason)


def parse_time(value) -> dt.datetime:
    date = dt.datetime.fromisoformat(value)
    require(date.tzinfo is not None, "SNAPSHOT_TIME_INVALID")
    return date.astimezone(dt.timezone.utc)


def plan_snapshots(rows, receipt, now: dt.datetime, candidate_pairs=None) -> dict:
    """Only exact recognized complete paired runs can be expiry candidates."""
    require(isinstance(rows, list) and bool(rows), "REPOSITORY_INVENTORY_INVALID")
    groups = {}
    seen = set()
    unclassified = []
    tainted_runs = set()
    cutoff = now - dt.timedelta(days=POLICY["backupDays"])
    for row in rows:
        require(isinstance(row, dict), "REPOSITORY_INVENTORY_INVALID")
        sid = row.get("id")
        require(isinstance(sid, str) and HEX.fullmatch(sid) is not None
                and sid not in seen, "SNAPSHOT_ID_INVALID")
        seen.add(sid)
        when = parse_time(row["time"])
        require(when <= now + dt.timedelta(minutes=5), "SNAPSHOT_TIME_INVALID")
        tags = row.get("tags", [])
        require(isinstance(tags, list) and all(isinstance(t, str) for t in tags),
                "SNAPSHOT_TAGS_INVALID")
        labels = set(tags)
        runs = [t for t in labels if RUN.fullmatch(t)]
        kinds = [t for t in labels if t in KINDS]
        if (len(runs) != 1 or len(kinds) != 1 or len(tags) != len(labels)
                or labels != BASE_TAGS | {runs[0], kinds[0]}):
            unclassified.append(when)
            tainted_runs.update(runs)
            continue
        run, tag = runs[0], kinds[0]
        kind, path = KINDS[tag]
        started = dt.datetime.strptime(run.removeprefix("rcat-pos-backup-"),
                                       "%Y%m%dT%H%M%S%fZ").replace(tzinfo=dt.timezone.utc)
        if row.get("paths") != [path] or not started <= when <= started + dt.timedelta(hours=2):
            unclassified.append(when)
            tainted_runs.add(run)
            continue
        groups.setdefault(run, []).append((kind, sid, when))
    complete = {}
    incomplete = []
    for run, members in groups.items():
        if run in tainted_runs or len(members) != 2 or {m[0] for m in members} != {"roles", "database"}:
            incomplete.extend(m[2] for m in members)
        else:
            complete[run] = {kind: (sid, when) for kind, sid, when in members}
    latest = complete.get(receipt["runTag"])
    require(latest is not None
            and latest["database"][0] == receipt["databaseSnapshot"]
            and latest["roles"][0] == receipt["rolesSnapshot"], "VERIFIED_PAIR_MISSING")
    require(all(m[1] > cutoff for m in latest.values()), "VERIFIED_PAIR_EXPIRED")
    candidates = [tuple(m[0] for m in pair.values()) for run, pair in sorted(complete.items())
                  if run != receipt["runTag"] and all(m[1] <= cutoff for m in pair.values())]
    if candidate_pairs is not None:
        candidate_pairs.extend(candidates)
    eligible = len(candidates)
    return {"snapshots": len(rows), "completePairs": len(complete),
            "expiredCandidatePairs": eligible, "expiredCandidateSnapshots": 2 * eligible,
            "retainedRecognizedPairs": len(complete) - eligible,
            "unclassifiedSnapshots": len(unclassified), "incompleteSnapshots": len(incomplete),
            "expiredUnclassifiedOrIncomplete": sum(x <= cutoff for x in unclassified + incomplete),
            "verifiedReceiptPairPresent": True, "remoteReadbackRepeated": False}


# Count ONLY; the real existing DBA function's eligibility cutoff is based on
# submitted_at and approved per-store policy. Pending items are reported apart
# because an operator may need to preserve them/disputes despite expiry.
SQL = """
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '10s';
SET LOCAL lock_timeout = '2s';
SELECT json_build_object(
  'expectedDba', current_user = 'rcat_pos_staging_dba' AND
    current_database() = 'rcat_pos_staging' AND
    EXISTS (SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolsuper),
  'ledger', (SELECT json_agg(json_build_array(version,btrim(checksum)) ORDER BY version)
             FROM rcat_migrations.applied),
  'approvedStores', (SELECT count(*) FROM rcat.store_promptpay_receivers WHERE slip_image_retention_days=90),
  'imagesPresent', count(*) FILTER (WHERE s.png IS NOT NULL),
  'expiredApproved', count(*) FILTER (WHERE s.png IS NOT NULL
       AND s.submitted_at<=statement_timestamp()-interval '2160 hours'
       AND r.slip_image_retention_days=90),
  'expiredAwaitingReview', count(*) FILTER (WHERE s.png IS NOT NULL
       AND s.submitted_at<=statement_timestamp()-interval '2160 hours'
       AND r.slip_image_retention_days=90 AND s.state='submitted'),
  'expiredOutsideApproved', count(*) FILTER(WHERE s.png IS NOT NULL
       AND s.submitted_at<=statement_timestamp()-interval '2160 hours'
       AND r.slip_image_retention_days IS DISTINCT FROM 90)
) FROM rcat.payment_slip_evidence s
LEFT JOIN rcat.store_promptpay_receivers r
  ON r.tenant_id=s.tenant_id AND r.store_id=s.store_id;
ROLLBACK;
"""
COUNTS = ("approvedStores", "imagesPresent", "expiredApproved",
          "expiredAwaitingReview", "expiredOutsideApproved")


def slip_summary(data, ledger_check) -> dict:
    require(isinstance(data, dict) and data.get("expectedDba") is True, "WRONG_DATABASE_ROLE")
    require(ledger_check(data["ledger"]), "SCHEMA_DRIFT")
    require(all(type(data.get(key)) is int and data[key] >= 0 for key in COUNTS), "SLIP_COUNT_INVALID")
    result = {key: data[key] for key in COUNTS}
    require(result["expiredAwaitingReview"] <= result["expiredApproved"]
            and result["expiredApproved"] + result["expiredOutsideApproved"] <= result["imagesPresent"],
            "SLIP_COUNT_INVALID")
    return result


def operate() -> dict:
    require(os.geteuid() == 0 and Path(__file__).resolve().parents[2] == ROOT, "OPERATOR_SCOPE_REQUIRED")
    backup = runpy.run_path(str(ROOT / "scripts/ops/portal-scheduled-backup.py"))
    watchdog = runpy.run_path(str(ROOT / "scripts/ops/portal-watchdog.py"))
    migration = runpy.run_path(str(ROOT / "scripts/ops/portal-migration-plan.py"))
    backup["protected"](backup["APPROVAL_FILE"])
    require(backup["APPROVAL_FILE"].read_text().strip() == backup["APPROVAL"], "BACKUP_APPROVAL_REQUIRED")
    config = backup["read_config"](ROOT)
    env = backup["child_env"](config, STATE)
    # Existing watchdog validated receipt directory. Existing locks only;
    # protect the inventory against overlapping planned backup/migration work.
    now = dt.datetime.now(dt.timezone.utc)
    watchdog["inspect"](STATE, now)
    require((STATE / "backup.lock").is_file() and ROLLOUT_LOCK.is_file(), "EXPECTED_LOCK_MISSING")
    with backup["lockfile"](STATE / "backup.lock") as lock, backup["lockfile"](ROLLOUT_LOCK) as rollout:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(rollout, fcntl.LOCK_SH | fcntl.LOCK_NB)
        receipt = watchdog["read_receipt"](STATE)
        require(watchdog["receipt_age"](receipt, now) < watchdog["WARNING_SECONDS"], "VERIFIED_PAIR_STALE")
        # Re-use the tested exact local source and existing repository preflight;
        # no backup action or readback replay.
        cid, _ = backup["preflight"](ROOT, env)
        rows = json.loads(backup["call"](["restic", "snapshots", "--json"], env, "snapshot inventory", 120))
        snapshots = plan_snapshots(rows, receipt, now)
        shell = backup["PSQL_SETUP"] + (
            'exec psql -X -qAt --no-password -v ON_ERROR_STOP=1 '
            '-U rcat_pos_staging_dba -d rcat_pos_staging -c "$1"'
        )
        data = json.loads(backup["call"](backup["DOCKER"] + ["exec", cid, "sh", "-ec", shell,
                                                              "sh", SQL], env, "slip inventory", 30))
        expected = migration["inventory"](ROOT)
        slips = slip_summary(data, lambda rows: migration["assess"](
            expected, [tuple(row) for row in rows])["status"] == "ALREADY_APPLIED")
    return {"policy": POLICY, "backup": snapshots, "slips": slips,
            "deletionPerformed": False, "automaticRetentionActivated": False,
            "requiresReview": ["snapshot holds and legacy inventory", "pending/disputed slip holds",
                               "provider trash/physical disposal and exact bounded apply"]}


def main() -> int:
    if sys.argv[1:] != ["--preview"]:
        print("PORTAL_RETENTION_PREVIEW=BLOCKED REASON=PREVIEW_ONLY", file=sys.stderr)
        return 1
    try:
        print(json.dumps(operate(), sort_keys=True))
        print("PORTAL_RETENTION_PREVIEW=PASS NO_DATA_DELETED=yes")
        return 0
    except Blocked as exc:
        print("PORTAL_RETENTION_PREVIEW=BLOCKED REASON=" + str(exc), file=sys.stderr)
    except Exception:
        # No raw exceptions, SQL, snapshot IDs, paths, or secret details.
        print("PORTAL_RETENTION_PREVIEW=BLOCKED REASON=PROTECTED_PREFLIGHT_OR_INVENTORY_FAILED", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
