#!/usr/bin/env python3
"""Bounded restricted-pilot retention, installed as root-owned local code.

Forget only exact expired paired snapshot references; never prune shared data.
Live PNG purge requires a private reviewed-through cutoff and an atomic DBA
scope/ledger/pending guard. No order, state, ledger or credential changes.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import sys

ROOT = Path('/opt/rcat-pos-system')
LIB = Path('/usr/local/lib/rcat-pos')
STATE = Path('/var/lib/rcat-pos-portal-backup')
CONF = Path('/etc/rcat-pos')
POLICY = CONF / 'portal-retention.approved.json'
HOLDS = CONF / 'portal-retention.holds.json'
ROLLOUT = Path('/run/lock/rcat-pos-staging-054.lock')
VERSION = 'restricted-pilot-retention-30-90-v1'
MAX_PAIRS = 4
HEX = re.compile(r'[0-9a-f]{64}')
UUID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')


class Blocked(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Blocked(reason)


def trusted(path, directory=False):
    require(path.resolve(strict=True) == path and path.stat().st_uid == 0
            and path.stat().st_mode & 0o022 == 0
            and (path.is_dir() if directory else path.is_file()), 'UNSAFE_INSTALLED_SOURCE')


def read_private(path, backup):
    backup['protected'](path)
    require(path.stat().st_size <= 65536, 'PRIVATE_CONFIG_INVALID')
    return json.loads(path.read_text())


def write_new(path, value):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'w') as file:
        json.dump(value, file, sort_keys=True)
        file.write('\n')
        file.flush()
        os.fsync(file.fileno())


def hold_controls(value, now):
    require(isinstance(value, dict) and set(value) == {'pauseBackupExpiry', 'heldSnapshotIds', 'slipReviewedThrough'}, 'HOLD_POLICY_INVALID')
    require(type(value['pauseBackupExpiry']) is bool and isinstance(value['heldSnapshotIds'], list)
            and all(isinstance(i, str) and HEX.fullmatch(i) for i in value['heldSnapshotIds']), 'HOLD_POLICY_INVALID')
    reviewed = value['slipReviewedThrough']
    if reviewed is not None:
        require(isinstance(reviewed, str), 'SLIP_REVIEW_CUTOFF_INVALID')
        reviewed = dt.datetime.fromisoformat(reviewed)
        require(reviewed.tzinfo is not None and reviewed <= now - dt.timedelta(days=90), 'SLIP_REVIEW_CUTOFF_INVALID')
        reviewed = reviewed.astimezone(dt.timezone.utc)
    return set(value['heldSnapshotIds']), value['pauseBackupExpiry'], reviewed


def choose_pairs(candidates, held, paused):
    if paused:
        return []
    return [pair for pair in candidates if not held.intersection(pair)][:MAX_PAIRS]


def expire_pairs(rows, candidates, receipt, cid, env, backup, list_rows):
    """Validate live kept recovery pair before deletion, then exact set after.

    No broad forget policy, prune, repair, forced unlock or trash cleanup.
    Partial forget errors are surfaced and remnants become protected incomplete runs.
    """
    if not candidates:
        return 0
    before = {row['id'] for row in rows}
    ids = [sid for pair in candidates for sid in pair]
    require(all(len(pair) == 2 for pair in candidates)
            and 0 < len(ids) <= 2 * MAX_PAIRS and len(ids) == len(set(ids))
            and all(HEX.fullmatch(sid) for sid in ids) and set(ids) <= before
            and not set(ids).intersection({receipt['databaseSnapshot'], receipt['rolesSnapshot']}), 'DELETE_SCOPE_INVALID')
    backup['readback'](env, cid, receipt['rolesSnapshot'], backup['ROLES_FILE'], True)
    backup['readback'](env, cid, receipt['databaseSnapshot'], backup['DB_FILE'], False)
    require({r['id']: r for r in list_rows()} == {r['id']: r for r in rows}, 'REPOSITORY_CHANGED')
    backup['call'](['restic', 'forget', *ids], env, 'exact paired snapshot expiry', 300)
    require({row['id'] for row in list_rows()} == before - set(ids), 'FORGET_POSTCONDITION_FAILED')
    return len(ids) // 2


def database_query(backup, cid, env, sql):
    shell = backup['PSQL_SETUP'] + ('exec psql -X -qAt --no-password -v ON_ERROR_STOP=1 '
                                  '-U rcat_pos_staging_dba -d rcat_pos_staging -c "$1"')
    return json.loads(backup['call'](backup['DOCKER'] + ['exec', cid, 'sh', '-ec', shell, 'sh', sql], env, 'retention database operation', 40))


def inventory_sql(preview_sql):
    return preview_sql.replace("'imagesPresent',", """'storeScope', (SELECT json_agg(json_build_array(tenant_id,store_id) ORDER BY tenant_id,store_id)
        FROM rcat.store_promptpay_receivers WHERE slip_image_retention_days=90),
  'latestExpired', max(s.submitted_at) FILTER (WHERE s.png IS NOT NULL
    AND s.submitted_at<=statement_timestamp()-interval '2160 hours' AND r.slip_image_retention_days=90),
  'imagesPresent',""")


def purge_sql(scope, manifest, reviewed):
    tenant, store = scope
    require(all(UUID.fullmatch(v) for v in scope), 'STORE_SCOPE_INVALID')
    # Only validated UUIDs, trusted migration hashes and parsed UTC timestamp
    # are interpolated. Do not mutate if the approved reviewed cutoff no
    # longer covers ALL current eligible rows or a review is still pending.
    ledger = json.dumps(list(manifest.items()), separators=(',', ':'))
    require(all(re.fullmatch(r'[0-9]{3}_[a-z0-9_]+\.sql', k) and HEX.fullmatch(v) for k,v in manifest.items()), 'SCHEMA_DRIFT')
    cutoff = reviewed.isoformat()
    return f"""
BEGIN;
SET LOCAL statement_timeout = '10s';
SET LOCAL lock_timeout = '2s';
LOCK TABLE rcat.store_promptpay_receivers, rcat.payment_slip_evidence IN SHARE ROW EXCLUSIVE MODE;
DO $guard$
BEGIN
  IF current_user <> 'rcat_pos_staging_dba' OR current_database() <> 'rcat_pos_staging'
    OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolsuper)
    OR (SELECT jsonb_agg(jsonb_build_array(version,btrim(checksum)) ORDER BY version) FROM rcat_migrations.applied)
        IS DISTINCT FROM '{ledger}'::jsonb
    OR (SELECT count(*) FROM rcat.store_promptpay_receivers WHERE slip_image_retention_days=90) <> 1
    OR NOT EXISTS (SELECT 1 FROM rcat.store_promptpay_receivers WHERE tenant_id='{tenant}' AND store_id='{store}' AND slip_image_retention_days=90)
    OR EXISTS (SELECT 1 FROM rcat.payment_slip_evidence s
      WHERE s.png IS NOT NULL AND s.submitted_at<=statement_timestamp()-interval '2160 hours'
        AND (s.tenant_id<>'{tenant}' OR s.store_id<>'{store}' OR s.state='submitted'
             OR s.submitted_at>'{cutoff}'::timestamptz)) THEN
    RAISE EXCEPTION 'Retention guard blocked';
  END IF;
END $guard$;
SELECT json_build_object('purged',rcat_private.purge_expired_payment_slip_images('{tenant}','{store}',100));
COMMIT;
"""


def operate(initialize=False):
    require(os.geteuid() == 0 and Path(__file__).resolve().parent == LIB, 'INSTALLED_OPERATOR_SCOPE_REQUIRED')
    for path in (LIB, CONF):
        trusted(path, True)
    for name in ('portal-scheduled-backup.py', 'portal-watchdog.py', 'portal-retention-preview.py', 'portal-migration-plan.py', 'portal-retention-manifest.json'):
        trusted(LIB / name)
    backup = runpy.run_path(str(LIB / 'portal-scheduled-backup.py'))
    watchdog = runpy.run_path(str(LIB / 'portal-watchdog.py'))
    preview = runpy.run_path(str(LIB / 'portal-retention-preview.py'))
    migration = runpy.run_path(str(LIB / 'portal-migration-plan.py'))
    manifest = json.loads((LIB / 'portal-retention-manifest.json').read_text())
    backup['protected'](backup['APPROVAL_FILE'])
    require(backup['APPROVAL_FILE'].read_text().strip() == backup['APPROVAL'], 'BACKUP_APPROVAL_REQUIRED')
    now = dt.datetime.now(dt.timezone.utc)
    watchdog['inspect'](STATE, now)
    require((STATE / 'backup.lock').is_file() and ROLLOUT.is_file(), 'EXPECTED_LOCK_MISSING')
    with backup['lockfile'](STATE / 'backup.lock') as lock, backup['lockfile'](ROLLOUT) as rollout:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(rollout, fcntl.LOCK_SH | fcntl.LOCK_NB)
        receipt = watchdog['read_receipt'](STATE)
        require(watchdog['receipt_age'](receipt, now) < watchdog['WARNING_SECONDS'], 'VERIFIED_PAIR_STALE')
        config = backup['read_config'](ROOT)
        env = backup['child_env'](config, STATE)
        # Force trash behavior even if the existing remote config disables it.
        # Never request permanent Drive deletion or empty the account trash.
        env['RCLONE_DRIVE_USE_TRASH'] = 'true'
        cid, _ = backup['preflight'](ROOT, env)
        repo = json.loads(backup['call'](['restic', 'cat', 'config'], env, 'repository identity'))
        require(isinstance(repo.get('id'), str) and HEX.fullmatch(repo['id']), 'REPOSITORY_IDENTITY_INVALID')
        fingerprint = hashlib.sha256((env['RESTIC_REPOSITORY'] + '\n' + repo['id']).encode()).hexdigest()
        def list_rows():
            return json.loads(backup['call'](['restic', 'snapshots', '--json'], env, 'snapshot inventory', 120))
        rows = list_rows()
        candidates = []
        summary = preview['plan_snapshots'](rows, receipt, now, candidates)
        data = database_query(backup, cid, env, inventory_sql(preview['SQL']))
        slips = preview['slip_summary'](data, lambda applied: migration['assess'](manifest, [tuple(row) for row in applied])['status'] == 'ALREADY_APPLIED')
        scopes = data['storeScope']
        require(isinstance(scopes, list) and len(scopes) == slips['approvedStores'] == 1 and isinstance(scopes[0], list) and len(scopes[0]) == 2
                and all(isinstance(v, str) and UUID.fullmatch(v) for v in scopes[0]), 'STORE_SCOPE_INVALID')
        approved = {'version': VERSION, 'repositoryFingerprint': fingerprint, 'storeScope': scopes[0]}
        if initialize:
            # Initial install must be a NO-OP; never forget/purge during setup.
            require(not candidates and slips['expiredApproved'] == 0 and slips['expiredOutsideApproved'] == 0, 'INITIAL_REVIEW_REQUIRED')
            if not POLICY.exists():
                write_new(POLICY, approved)
            if not HOLDS.exists():
                write_new(HOLDS, {'pauseBackupExpiry': False, 'heldSnapshotIds': [], 'slipReviewedThrough': None})
        require(read_private(POLICY, backup) == approved, 'RETENTION_APPROVAL_OR_SCOPE_CHANGED')
        held, paused, reviewed = hold_controls(read_private(HOLDS, backup), now)
        expired = slips['expiredApproved']
        purged = 0
        slip_review = bool(slips['expiredOutsideApproved'] or slips['expiredAwaitingReview'] or (expired and paused))
        if expired:
            latest = preview['parse_time'](data['latestExpired'])
            slip_review = slip_review or reviewed is None or latest > reviewed
        # A pending or unreviewed expired image may also need older backup
        # evidence. Preserve all pairs until that review is resolved.
        chosen = choose_pairs(candidates, held, paused or slip_review)
        removed = 0 if initialize else expire_pairs(rows, chosen, receipt, cid, env, backup, list_rows)
        if expired and not initialize and not slip_review:
            result = database_query(backup, cid, env, purge_sql(scopes[0], manifest, reviewed))
            purged = result['purged']
            require(type(purged) is int and 0 <= purged <= min(100, expired), 'PURGE_RESULT_INVALID')
        return {'forgottenPairs': removed, 'legacyOrIncompleteHeld': summary['unclassifiedSnapshots'] + summary['incompleteSnapshots'],
                'expiredLegacyOrIncompleteHeld': summary['expiredUnclassifiedOrIncomplete'], 'eligiblePairsRemaining': len(candidates) - removed,
                'purgedImages': purged, 'expiredImagesRemaining': expired - purged,
                'slipReviewRequired': slip_review, 'prunePerformed': False, 'providerErasureVerified': False,
                'initialNoOp': initialize}


def main():
    os.umask(0o077)
    if sys.argv[1:] not in (['--initialize-noop'], ['--apply']):
        print('PORTAL_RETENTION=BLOCKED REASON=EXPLICIT_MODE_REQUIRED', file=sys.stderr)
        return 1
    try:
        out = operate(sys.argv[1:] == ['--initialize-noop'])
        print(json.dumps(out, sort_keys=True), flush=True)
        if out['slipReviewRequired'] or out['expiredLegacyOrIncompleteHeld']:
            print('PORTAL_RETENTION=REVIEW_REQUIRED', file=sys.stderr)
            return 1
        print('PORTAL_RETENTION=PASS', flush=True)
        return 0
    except Blocked as exc:
        print('PORTAL_RETENTION=BLOCKED REASON=' + str(exc), file=sys.stderr)
    except Exception:
        print('PORTAL_RETENTION=BLOCKED REASON=PROTECTED_OPERATION_FAILED', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
