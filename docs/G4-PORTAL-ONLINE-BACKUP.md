# Restricted Staging portal — online encrypted backup

**Tracking:** [#81](https://github.com/yiwssx/rcat-pos-system/issues/81). The 28 Nov 2026 operator log records migration 054, a fresh Google Drive/Restic database snapshot, an isolated PostgreSQL 16 restore (matching the original bootstrap DBA), matching table/sequence and role membership checks, and a successful portal rollout. See [operator evidence](https://github.com/yiwssx/rcat-pos-system/issues/81#issuecomment-7237847546). On 29 Nov the owner directed proceeding with the recommended automated backup-only stage. This is not a new application release, Production approval, broader payment approval, or approval to delete data.

## Backup-only scope

- Use the existing encrypted repository configured in protected `.env.portal`: the existing `rcat-pos-backup:` Google Drive remote and its existing restricted rclone/Restic credentials. Never initialize a repository, reconnect OAuth, copy secrets, reset a password, change a receiver, stop services, or run a migration.
- Target only the running local Docker `rcat-pos-staging` PostgreSQL service explicitly labelled as the canonical portal Compose file. Do not change the legacy non-payment-only `onprem-operations.sh` gate or `RCAT_POS_BACKUP_POLICY_APPROVED` policy. A separate local root-owned backup-only approval file records the operator's explicit activation.
- Execute a consistent online PostgreSQL custom-format dump, without stopping the API/customer. PostgreSQL role metadata (without role passwords) is saved in its own encrypted snapshot linked to the database snapshot by the same run tag. Preserve separately protected access credentials for actual disaster recovery; the backup is not a credential export.
- Restic must use `--stdin-from-command` (0.18.1 installed on target per prior operator evidence); failed producer exits cannot publish a successful incomplete backup. Read back both exact snapshot IDs. Parse the full custom archive to `/dev/null` with `pg_restore --file=/dev/null` **without a database destination**. This is archive verification, not a full new isolated restore drill. The earlier isolated restore proof is separate; future isolated recovery qualification is still needed as the schema/environment changes.
- Schedule 00:00 and 12:00 **Asia/Bangkok**, with missed-run catch-up. First do a real verified online backup before enabling the timer. Check existing known local timers and conventional cron entries; if another potential POS backup is detected, block rather than replace or schedule twice. Custom external schedulers not discoverable from those checks remain an operator responsibility.
- Check actual existing Drive free quota whenever reported; reject less than 256 MiB free or insufficient headroom for a conservative 30-day projection (60 full copies of the last successful database and role archives, before dedup). On 29 Nov the operator returned an empty JSON object from `rclone about rcat-pos-backup: --json`; omitted quota is NOT evidence of infinite storage. For a successful valid quota response lacking both `free` and `total`, measure the exact existing Restic remote:path using `rclone size --json --fast-list` before and after each backup. Apply a **512 MiB repository budget**, retaining the same minimum 256 MiB headroom and 30-day growth gate. This is a conservative measured operational gate, not a backend hard quota or guaranteed free Drive space; a large single backup or external activity can exceed the estimate. If quota/size is malformed, inaccessible, too low, or readback/upload fails, block. The first real backup/readback is still required before enabling the schedule. Do not buy storage or change account configuration. Do not increase the budget or delete backups automatically; review capacity separately if the job stops. See [rclone about](https://rclone.org/commands/rclone_about/) and [rclone size](https://rclone.org/commands/rclone_size/).
- No snapshot deletion or expiry. No order, outbox, audit, slip or media cleanup. Previously selected 14 daily/4 weekly/3 monthly retention is still not activated; reconcile backup-specific personal-data retention separately before broader release. Do not run Restic forget/prune or forced unlock.
- The job has a private root-only receipt (`/var/lib/rcat-pos-portal-backup/last-success.json`), logs a fixed success/failure marker and surfaces failed systemd service state and journal alerts. The receipt is only replaced after both readbacks pass. No external email/chat alert destination has been authorized or configured. A backup success receipt is not a payment result or full G4/G6 signoff.

## Install on the existing authorized IOT host

After exact reviewed source is merged, run only from `/opt/rcat-pos-system` as the existing operator, with the already deployed portal still running:

```bash
cd /opt/rcat-pos-system
git pull --ff-only origin main
sudo -H bash scripts/ops/install-portal-backup.sh --apply </dev/null
```

Use only the reviewed revision containing these files. The installer copies the runner and uninstalled templates into root-owned local paths and checks protected configuration, calendar syntax, and an initial real backup. It will not overwrite different existing files or unit drop-ins. It will not enable a new timer if the initial backup or the capacity gate fails. It does not deploy new API/customer images. The application release and migration remain unchanged.

Success: `RCAT_POS_PORTAL_BACKUP=PASS` and `PORTAL_BACKUP_INSTALL=PASS`, (for omitted quota, `DRIVE_CAPACITY=UNREPORTED` is expected alongside measured repository headroom), enabled/active timer with next Bangkok slot. If already installed with identical files, reuse the active timer only with a fresh successful receipt. On failure, keep the POS running and report sanitized job output; do not rerun deployment, reinitialize the repository, alter protection/credentials, or clear old snapshots. Confirm separately that no untracked external backup service is competing.

## Operator inspection and stop

```bash
sudo systemctl list-timers rcat-pos-portal-backup.timer --all
sudo journalctl -u rcat-pos-portal-backup.service -n 25 --no-pager
sudo cat /var/lib/rcat-pos-portal-backup/last-success.json
```

The receipt may contain internal snapshot identifiers, never publish these or raw customer data in a public tracker. For authorized pause, disable the **timer only** with `sudo systemctl disable --now rcat-pos-portal-backup.timer` (does not remove backups or change application services). Coordinate future schema-changing rollout scripts with the same existing rollout lock, or explicitly pause the backup timer for the migration window. Recovery must use a separately approved isolated restore path, never overwrite the running database.

## Tests/evidence

Existing Foundation operations test entry includes isolated synthetic command fixtures for protected approval, source/remote binding, capacity, producer failure, full readback failure, and preservation of the last successful receipt. Timer examples remain uninstalled by CI. No real database, Drive credentials, production data, scheduler or paid services are used in tests.
