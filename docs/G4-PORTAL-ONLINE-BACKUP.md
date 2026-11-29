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

## Local watchdog — separate from backup installation

The restricted pilot already has an active 00:00/12:00 backup and the first scheduled run passed ([live evidence](https://github.com/yiwssx/rcat-pos-system/issues/81#issuecomment-7259483293)). The watchdog closes a different gap: a disabled/missing timer or stale verified receipt can otherwise stay unnoticed even if no new backup failure is logged.

- Read-only local check every 15 minutes. Validate the exact existing backup timer's enabled/active state, service result and protected paired role/database receipt. Signal `BACKUP_OVERDUE` at 15 hours (12-hour cadence + job timeout/slack) and `RPO_BREACH` at 24 hours, conservatively measured from backup start, not completion. A missing, unreadable/malformed, insecure, contradictory or unexpected future receipt and failed/inactive backup units also signal failure. Do not rerun an actual backup merely to test this checker.
- Only fixed reason/status codes and age in minutes enter the journal. No snapshot IDs, account/recipient details, credentials or raw error output. No access to Drive, database, network or Docker; no deletion, restart, self-heal or new application image. This is local systemd/journal detection, **not delivered external notification**, live remote snapshot audit, full isolated restore, or proof that the host itself is reachable.
- After exact source is reviewed/merged and the operator authorizes local installation, from the existing canonical checkout:

  ```bash
  cd /opt/rcat-pos-system
  git pull --ff-only origin main
  sudo -H bash scripts/ops/install-portal-watchdog.sh --apply </dev/null
  ```

  The standalone installer checks the existing backup state first. It refuses conflicting watchdog files/overrides and enables only the watchdog timer after a successful check. `PORTAL_WATCHDOG_INSTALL=PASS` confirms installation, not external alert delivery. Do not rerun the backup installer or deploy the application. An already-active watchdog uses the same unit name (no second timer). If it fails, inspect the fixed reason in `sudo journalctl -u rcat-pos-portal-watchdog.service -n 10 --no-pager`; resolve the actual cause, not by suppressing alerts, increasing the age bound or deleting backups. To pause an authorized watchdog installation, disable **only** `rcat-pos-portal-watchdog.timer`. Monitoring of the watchdog/host from outside the host and an authorized recipient/channel still require separate evidence. Root-only local diagnostics must not be copied to a public issue containing private host or customer data.

## Retention decision before any destructive maintenance

The owner chose the 90-day per-store slip image access/expiry policy; migration 050 already prevents normal image retrieval after this cutoff and provides a bounded DBA-only image purge (not the runtime API). Current full encrypted PostgreSQL backups also retain slip PNG bytes; expiry of normal access does not erase historical backup copies. Recovering an old snapshot can reintroduce expired payloads. Restore must remain isolated until expiry/access policy and any approved purge have been reapplied. Preserve financial/audit metadata, replay/digest records, Orders and payment states. No general order/ledger delete.

The earlier proposed 14 daily / 4 weekly / 3 monthly snapshot selection is not an approved maximum age for private images nor active deletion authority. **Recommendation for a new owner decision:** keep the current 12-hour backups, consider a rolling 30-day maximum for full sensitive database/role pairs instead of monthly copies, and separately approve the bounded 90-day live image purge with monitored daily execution. This reduces old sensitive copies while keeping the 24-hour RPO target; it does not promise erasure at day 90 everywhere. At a daily purge cadence, retained logical backup images could persist roughly 90 + 1 + 30 days even before failed jobs, holds, provider trash/version retention, database physical remnants or separately held copies are considered. If a strict 90-day total image lifetime is required, a different backup/media lifecycle design is needed. Policy authority, dispute/hold exceptions, role scope, existing historical snapshot inventory/pair integrity, Drive deletion/trash semantics, dry-run exact keep/remove counts and current recoverable pair verification must be reviewed before any actual purge, forget or prune. The existing capacity gate remains unchanged. No retention deletion is implemented or activated by this watchdog.

### 30 Nov 2026 — owner approved restricted-pilot policy; preview before apply

Owner approved rolling 30-day full DB/roles backup retention (superseding the earlier candidate daily/weekly/monthly schedule), and the scoped 90-day live slip image purge. This is not approval to delete unclassified backups, held/disputed evidence, financial metadata, or Orders. Actual backup disposal must account for Drive trash/provider retention; purging PostgreSQL payloads does not immediately erase physical replicas/pages. Do not claim a 90-day global erasure guarantee.

The new read-only inventory is the first protected operation, not a destructive maintenance job. With the accepted backup/watchdog unchanged, run once from the exact reviewed checkout as the operator:
```bash
sudo -H python3 scripts/ops/portal-retention-preview.py --preview
```
It validates the approved existing backup-only connection, exact running PostgreSQL 16 project/manifest identity, protected receipt age (under 15h), live presence of both recorded snapshot IDs and exact 054 migration ledger/checksums. It takes existing backup and rollout locks nonblockingly. It lists repository metadata without modifying snapshots and returns only counts; an eligible pair has exactly two matching scheduled run-tagged snapshots, known tags and file paths, and **both** snapshot times older than/equal to the rolling 30-day boundary. Unknown tags, legacy/malformed paths, missing members/duplicates within a run, and any additional unclassified object sharing a run tag protect the affected run. Unknown/incomplete/expired unknown counts are separately reported; never use a broad `forget --keep-within` on this shared historical repository. The verified pair is always protected. A live metadata presence check does not repeat the full readback or isolated restore. Ordinary Restic read locks/cache may be used.

The database query uses a read-only repeatable-read transaction, strict timeouts, the existing protected local DBA, checks actual DBA role and migration ledger, and reports only counts: images present, expired under approved per-store 90-day policy, expired still awaiting review, and expired outside the approved store policy. It cannot call the purge function. Return aggregate output only, no raw private identifiers. One approved store is the current pilot expectation; zero/multiple stores, disputed/pending evidence, expired legacy snapshots, or unexpected scope need review before execution. A reviewable plan must specify how known holds are maintained, how unclassified historical snapshots are handled and how remote deletion/trash behavior is proved. Actual apply must be a separate bounded, fail-closed operation with current preconditions and explicit safeguards for the retained verified pair. No installation/scheduler, retention mutation, payment changes, new backup, or app deployment in this step.
