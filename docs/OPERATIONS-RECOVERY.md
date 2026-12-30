# Operational safety, maintenance and recovery
Use only within separately authorized scope; [#81](https://github.com/yiwssx/rcat-pos-system/issues/81) is actual Restricted Pilot acceptance, [#82](https://github.com/yiwssx/rcat-pos-system/issues/82) its historical policy, [#13](https://github.com/yiwssx/rcat-pos-system/issues/13) its closed master. Current single-origin portal is [Single-entry portal](SINGLE-ENTRY-PORTAL.md); old three-origin staging is compatibility history, not a deployment recipe. Nonpayment automation is separately governed by [deployment-control #75](https://github.com/yiwssx/rcat-deployment-control/issues/75) and [HDA-08](HDA08-POS-NONPAYMENT-STAGE.md).

## Decision and evidence boundaries

- Owner-approved targets (not observed measurements): menu p95 ≤ 2.5s, order p95 ≤ 3s, backup RPO ≤ 24h and isolated restore RTO ≤ 4h. Historic 5xx/SSE/readiness numeric proposals were not approved.
- Stock is manually sold out and consumed only at merchant acceptance. Do not silently change stock allocation, financial semantics, credentials, or proxy scope.
- Prior offsite proposal of 14 daily/4 weekly/3 monthly was superseded 30 Nov by rolling 30-day full DB/roles backup and separately approved scoped 90-day slip lifecycle (see detailed portal maintenance below). Unknown/held/incomplete pairs are protected; no arbitrary pruning. Early snapshots about C2 missing or #81 open are historical, not a reason to rerun completed gates.
- Health is liveness; readiness is scoped dependency health; neither authorizes runtime promotion or payment. Read-only status and approvals are separate. No identical re-run of accepted host/CI or staged pilot; verify only genuine changed boundary. See [Lean evidence](LEAN-EVIDENCE-DELIVERY.md).

## Legacy three-origin architecture and first-install reference
Earlier G4 architecture, exact commands, initial-install guard, staged order and old qualification checklist remain at immutable originals under “Original source records.” They are historical, not current instructions. Never run first-install probes against an existing stack; never bypass exact host, security, migration backup or authorization gates.

## Incident handling and recovery proof

Original contract: [G4-OPERATIONS-RUNBOOK](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G4-OPERATIONS-RUNBOOK.md). Historical implementation/CI statements describe that increment, not live status. Where later policy above conflicts, later policy takes precedence.

**Scope:** RCAT POS hardware-free Order/merchant platform, **no real money**.
Review date: 5 Nov 2026. Related #8, #10, #11, #13, PR #61–#64.
This is an operational checklist and evidence map; CI is **not** approval to
deploy production or receive actual PromptPay funds.

## Application contracts

| Endpoint / control | Guaranteed behavior | Source |
| --- | --- | --- |
| `GET /api/health` | Liveness only; remains HTTP 200 when DB offline. The response explicitly says `productionReady:false`, `paymentEnabled:false`. | Existing Foundation tests |
| `GET /api/ready` | HTTP 200 only when both restricted PostgreSQL roles can connect and auth/Order/Outbox schema exist. Otherwise generic HTTP 503, no raw DB error. `Cache-Control:no-store`. This is **non-payment** readiness, not production signoff. | G4 Browser/HTTP E2E + Google-only production-mode CI |
| `POST /api/auth/login` | Disabled (404) unless explicit `ENABLE_DEVELOPMENT_AUTH=true` outside production. Production startup rejects the flag even when DB configured. | G4 Google-only CI |
| Google Workspace | Signed Google ID token + nonce/PKCE, immutable subject, `@rcat.ac.th` domain. Real OAuth client setup and provider reachability are **not** tested by mock CI. | PR #53; G4 Google-only start-route CI |
| `X-Request-Id` | Server-generated random UUID on responses. JSON request trace logs include only method, fixed route group, status code, duration, disconnect/finish; no raw paths, tokens, query, cookies, IP or body. | G4 telemetry unit tests |
| Merchant SSE | Advisory wake signal, store-scoped unacknowledged Outbox; DB cursor, not `Last-Event-ID`, controls replay. 32/instance cap, HTTP 503 overflow, 3-second poll, bounded frame write; HTTP/proxy disconnect forces reconciliation. | PR #63 + G4 nginx/slow-reader checks |
| Payments | Order state `not_requested`; no payable QR, bank integration, merchant receiving credentials or receipts. | G2–G4 tests |

## Backup and restore drill (test-only automated)

GitHub workflow `G4 PostgreSQL Recovery and Integrity` uses disposable
PostgreSQL 16 `rcat_ci_test` and `rcat_ci_restore`. The script
`scripts/ops/ci-backup-restore.sh` **refuses** execution unless CI,
loopback, PostgreSQL superuser and exact disposable DB name match. It:

1. Applies 25 checksummed migrations, seeds two distinct tenants and creates
   two committed, unpaid Orders, five Outbox events, three audit transitions.
2. Executes physical logical custom archive `pg_dump -Fc` and independently
   restores into a fresh second database with `pg_restore --exit-on-error`.
3. Compares row count and canonical JSONB hash in **every** tenant, private
   and migration table, including session digests and inventory.
4. Re-runs the checksum-enforcing migration runner against the restored DB.
5. Verifies immutable satang values, `not_requested` Payment, Outbox feed
   replay with a restored staff session, append-only audit and tenant RLS.
6. Deletes local archive and disposable restored database even after failure.

This validates **logical restore integrity**. It does **not** validate
WAL/PITR, offsite encryption/retention, multi-volume storage, backup jobs
on a host, restore time target under Production data volumes, or disaster
failover. Those require infrastructure signoff under #11.

## Incident decision tree

**S1 — Missing Orders / UI desynchronization:** Check `/ready`, DB
connectivity, stored `orders` and `order_outbox_events`, staff ack cursor,
SSE 503/reconnect and nginx `proxy_buffering off`. Authoritative Orders
prevail over an SSE frame or a merchant browser cache. Never reconstruct
orders from notifications alone. If gap is found, stop new Order intake at
the gateway before a data restore; preserve audit evidence.

**S1 — Cross-tenant or auth boundary:** Disable affected staff sessions
using approved administrative process, rotate exposed credentials and guest
table tokens, retain audit/trace metadata without publishing personal data.
Review reverse proxy and RLS policy; do not restore an unsafe snapshot into
the live database without security signoff.

**S2 — Database unavailable:** `/health` may be green while `/ready` is
503; take the node out of traffic. Check PostgreSQL reachability, roles,
storage and migration ledger. Restore from a verified encrypted snapshot to
a **new isolated database**; verify checksums, foreign-key constraints,
tenant RLS, Orders, Outbox, session invalidation strategy, and migration
drift before an authorized cutover. Do not attempt automatic destructive
restore or silently overwrite the existing database.

**S2 — SSE proxy buffering/reconnect:** Verify idle timeout at least 45s
(greater than 15s heartbeat), `proxy_buffering off`,
`proxy_cache off`, keepalive, and 503 cap. Reconnect using a new
connection; re-fetch authoritative inbox and commit ack only after
coverage. Inspect `X-Request-Id` logs for status and duration, never
record bearer tracking tokens.

**Security reporting:** use private vulnerability reporting, not public
GitHub issues. Do not paste login cookies, visit tokens, OAuth secrets or
customer details into CI artifacts or support tickets.

## Suggested monitoring and alert policy (NOT yet attached to a host)

These are **operator targets**, not claims of active alarms:

- /api/ready HTTP 503 on two successive checks over ~60s: page on-call,
  stop routing Orders to that instance.
- 5xx rate above 1% for 5 minutes (exclude expected 404, 409 and deliberate
  SSE 503-cap probes): review recent releases and DB connectivity.
- Surge of `auth` 401/403 or `guest` 404 in request group metrics:
  investigate brute-force/QR abuse without disclosing request tokens.
- Staff SSE stream saturation (32 per instance), reconnect storms, outbox
  backlog/oldest unacknowledged event age: page when real backlog persists.
  Backend and durable store metrics exporters still need staging integration.
- Backup freshness, checksum/restore drill failures: do not approve release.
  Do not treat a successful dump file as a proven restore.
- Secret rotation, third-party mail transport and production Google OAuth
  have separate manual signoff, never inferred from mocked CI.

## G4 closeout versus staging/production gates

| Area | Automated evidence | External signoff remaining |
| --- | --- | --- |
| Tenant isolation, Order/stock concurrency and QR revocation | PR #61–#63 and database suite | Real traffic and edge limits |
| 32 SSE connections, replay, proxy restart, slow-reader write(false) | PR #63–#64 | Multi-replica prolonged soak / physical mobile sleep |
| Backup/restore RLS, Order, Audit and Outbox | G4 Recovery CI | Backup scheduling, encryption, offsite retention, host RPO/RTO |
| Auth, CSRF, Google subject binding, password-login guard | Unit/DB/HTTP CI | Live OAuth client/provider and domain/TLS |
| Request IDs and safe JSON logs | Unit/HTTP CI | Central logs, alerts, paging and operational ownership |
| Checkout, Merchant operations and no paid false positives | Chromium/HTTP CI | Staging UAT / accessibility |
| G5 payment and G6 Production acceptance | Intentionally not started | Never pre-approved in G4 |

**Go/no-go rule:** Code-complete G4 CI can be marked delivered **only after all
its workflows are green**. Do NOT close the shared #10/#11 release epics or
represent G4 as operationally signed off while the explicit external gates
above remain unverified. G5 Payment is the final functional module, and G6
will require payment-specific verification and a separate go/no-go.

## Bounded retention, trusted ingress and qualification tools

Original contract: [G4-OPS-RETENTION-AND-STAGING-SOAK](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G4-OPS-RETENTION-AND-STAGING-SOAK.md). Historical implementation/CI statements describe that increment, not live status. Where later policy above conflicts, later policy takes precedence.

**Engineering tools only.** Does not deploy, change Production, purge Order
Outbox, accept real money or enable Payment/PromptPay. Supports #10/#11/#13.

## Operator retention workflow (Batch B)

Use the existing PostgreSQL `PGHOST`, `PGPORT`, `PGDATABASE`,
`PGUSER` and `PGPASSWORD` configuration for a separately authorized DBA
or dedicated maintenance role. **Never use** application
`AUTH_DATABASE_URL` / `TENANT_DATABASE_URL` credentials.

```bash
node scripts/ops/g4-retention-maintenance.mjs report
node scripts/ops/g4-retention-maintenance.mjs prune-guest-budgets --apply
```

- `report` is a read-only transaction. It returns aggregate Guest abuse
  budget counts and the 100 stores with most Outbox Events older than 30 days.
  Recorded staff cursors are **not proof** that every offline/entitled device
  received the event; the query does not delete anything.
- `prune-guest-budgets --apply` is explicitly writable, checks an advisory
  transaction lock and strict statement/lock timeouts, then calls the
  DBA-only `rcat_private.prune_guest_request_budgets()`, which deletes
  Guest HMAC subject buckets **older than 24 hours only**. On a
  `NODE_ENV=production` operator workstation it additionally requires
  `--production-approved`; do not execute it against Production until the
  human change-control process has separately approved retention and
  scheduled backups.
- Neither the reporting nor cleanup script has an Order/Outbox DELETE path.
  The service runtime role has no direct table privilege and no execute
  permission on the prune function. SQL CI verifies both privilege denials
  and that current abuse evidence is preserved.
- The script does **not create a cron job**. The operator must review
  retention/compliance rules, grant a least-privileged DBA maintenance
  identity, install an appropriately monitored daily scheduler, and
  provide execution/backup/restore evidence on Staging before signing G4.

## Trusted proxy attribution and ingress contract (Batch B)

- Guest abuse budgets continue to use the TCP socket peer by default. A
  staging operator may **optionally** configure
  `GUEST_TRUSTED_PROXY_CIDRS` to a comma-separated list of exact trusted
  reverse-proxy subnet CIDRs, preferably `/32` single IPv4 ingress nodes
  or `/128` IPv6 peers. This is **not** an IP allowlist for customers;
  it identifies only internal ingress systems permitted to append or
  overwrite `X-Forwarded-For`.
- For a genuinely trusted socket peer the app validates a bounded XFF
  chain and walks right-to-left to choose the first untrusted hop. Forged
  prefixes are ignored. For an untrusted socket peer it ignores XFF
  altogether; malformed trust configuration fails closed.
- **Required external configuration:** the trusted ingress must replace or
  append the **actual incoming peer address** to XFF, block direct bypass
  of the ingress, and also provide client-IP network-layer throttling.
  Never trust arbitrary Cloudflare/proxy ranges or Internet-scale
  `0.0.0.0/0`, never expose the Nest listener to direct public traffic
  while claiming XFF identity assurance.
- CI tests forged XFF, multiple trusted hops, IPv4-mapped IPv6 and malformed
  policy rejection. Real reverse-proxy/NAT fairness must still be
  confirmed on the staging network by an operator before G4 signoff.

## Safe staging Guest read-load qualification (Batch C)

This script sends only read-only, Origin-validated Guest catalog page
requests and **never submits Orders, mutates stock or performs Payment**.
It hard-rejects production hostnames (must contain `staging` or `uat`
as a DNS label/component); CI may use only loopback HTTP.

For a controlled Staging environment after proper QR/grant provisioning:

```bash
RCAT_STAGING_API_URL=https://staging-pos.example.ac.th/ \
RCAT_STAGING_CUSTOMER_ORIGIN=https://staging-order.example.ac.th \
RCAT_STAGING_VISIT_TOKEN="<staging-only bearer; keep private>" \
RCAT_SOAK_REQUESTS=60 RCAT_SOAK_CONCURRENCY=4 \
node scripts/load/staging-guest-read-soak.mjs
```

- Caps: 1–60 requests per execution, 1–8 concurrent workers, eight-second
  request timeout. Default is 60 read requests / 4 workers. The cap
  intentionally stays below the 120-per-minute single-visit budget.
- Emits JSON status-code histogram, response-schema failures, p50/p95/max
  latency. Fails on incomplete 201 responses, network errors, HTTP 429 or
  5xx; these are clues for staging investigation, not proof of an outage.
  Tokens, response bodies, and request URLs with secrets are **never logged**.
- CI uses a dummy local HTTP server and probes invalid production targets,
  excessive load, and missing explicit pruning approval. This proves tool
  guardrails, **not real staging capacity**.
- Multi-replica SSE, Android/iOS deep sleep, real edge proxy/NAT fairness,
  TLS, OAuth, SMTP, offsite backup/restore, alert routing, 500+ item
  sustained-load SLO, accessibility, and live operator runbooks still
  require Staging/physical evidence. G5 PromptPay remains last.

## Restricted portal backup, watchdog, retention and notifications

Original contract: [G4-PORTAL-ONLINE-BACKUP](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G4-PORTAL-ONLINE-BACKUP.md). Historical implementation/CI statements describe that increment, not live status. Where later policy above conflicts, later policy takes precedence.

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

### Bounded daily maintenance — activation after actual preview

Owner's actual preview on 30 Nov 2026 ([#81 evidence](https://github.com/yiwssx/rcat-pos-system/issues/81#issuecomment-7260097679)): 11 snapshots (2 exact complete pairs and 7 legacy/unclassified), fresh verified pair present, zero expired pairs, zero incomplete or expired legacy snapshots, one approved store and two images (none expired). No deletion. Legacy/unclassified snapshots are **held indefinitely** until classified and separately authorized. No automatic future deletion of a partial pair, unknown snapshot or explicitly held pair.

- Install only the independent daily `rcat-pos-portal-retention.timer` at 02:00 Asia/Bangkok with catch-up. Use `sudo -H bash scripts/ops/install-portal-retention.sh --apply </dev/null` from the exact reviewed checkout. This pins the sole approved store UUID pair, current encrypted repository fingerprint, reviewed 054 migration checksums and root-owned runner/helper copies. The install does a first **no-op** (blocks if eligible expired images/pairs appeared or scope changed), then enables the timer. It does not restart, rebuild or migrate the app, change the existing backup/watchdog schedule, or initialize Drive. It refuses different installed files and unit overrides. On success `PORTAL_RETENTION_INSTALL=PASS FIRST_RUN=NOOP`; actual automatic service execution remains a separate evidence point.
- Each run validates protected approval/holds, repository identity, exact local PostgreSQL scope, unchanged ledger, receipt age, complete fresh recorded pair, and shared backup/rollout locks. Up to four complete expired pairs per day can be forgotten using *explicit full IDs only*, with both members protected if either ID is held; both latest receipt archives are read back immediately before any forget. Recheck exact inventory before and surviving IDs after the operation. Restic forget is not atomic across multiple IDs; a failed/partial forget raises a failed job and never retries other deletions blindly. Remaining incomplete runs are protected. Normal unrelated remote writers must be coordinated outside this host; the local locks alone cannot prevent another Restic client from racing.
- **Logical snapshot expiry only**, no automatic prune. The shared historical repository may have orphan data from unknown workflows. Restic forget removes snapshot references, not all unreferenced encrypted pack data. Force Drive trash (not permanent delete) for the retention subprocess; never invoke `rclone cleanup`, force unlock, repair or repository-wide purge. A separately reviewed inventory/recovery/prune decision is still necessary for true provider storage reclamation; unknown capacity and trash mean no physical-erasure guarantee. See [Restic removal semantics](https://restic.readthedocs.io/en/v0.18.0/060_forget.html) and [rclone Drive deletion behavior](https://rclone.org/drive/#deleting-files). Do not raise or bypass the established backup capacity gate.
- **Live PNG**: the existing 90-day access cutoff remains active. No dispute/hold registry currently exists. The timer reports expired PNGs requiring review rather than assuming absence of disputes; protected `slipReviewedThrough` defaults to null. A DBA may authorize a reviewed UTC submission-time cutoff (no later than now minus 90 days) ONLY after all expired images through that cutoff have been reviewed for disputes and holds. The first such review is genuinely new evidence when images become eligible, not repeat UAT. If there is any pending, out-of-scope or newer-than-reviewed eligible image, hold the whole store and pause backup expiry while that review is outstanding. On an approved run the existing DBA-only purge function processes at most 100 images, under a short bounded transaction holding receiver/slip write locks, rechecking exact DBA, ledger, one pinned store, pending and review cutoff; only PNG and expiry marker plus existing count audit event change. No order, amount, payment state, digest, replay or financial metadata change. A concurrent lock timeout fails the job, not checkout. No purge happens while review is absent.
- Hold control is private root-only `/etc/rcat-pos/portal-retention.holds.json`: exact schema `{"pauseBackupExpiry":false,"heldSnapshotIds":[],"slipReviewedThrough":null}`. To preserve any disputed evidence, leave/reset cutoff to null and set `pauseBackupExpiry` true or list both/either full IDs of the held pair; the whole pair will be held. Do not publish IDs. Changes must be serialized with the existing `/var/lib/rcat-pos-portal-backup/backup.lock` using root `flock` and atomic replacement with mode 0600; do not bypass holds, rebuild approval or alter `.env.portal`. Stop the retention timer before investigating a failed partial operation; keep backup/watchdog and the application running. For a known dispute without identified relevant copies, pause expiry entirely. Owner/DBA review is required before removing a hold. Unknown/expired ambiguous snapshots and expired unreviewed slips cause `PORTAL_RETENTION=REVIEW_REQUIRED`; clean runs emit `PORTAL_RETENTION=PASS` plus aggregate counts only. Inspect with `sudo journalctl -u rcat-pos-portal-retention.service -n 20 --no-pager`. To pause future runs: `sudo systemctl disable --now rcat-pos-portal-retention.timer` (does not interrupt a running job). Independent external notification and physical disposal remain open.

### GitHub notifications — owner-selected separate channel

Owner approved GitHub Notifications on 30 Nov 2026. Keep the accepted backup, watchdog and retention jobs unchanged. The separate local notifier checks their fixed systemd units and protected receipt every 15 minutes; it posts only an initial delivery test, changed alert sets and recovery, not successful-run chatter. The public #81 receives only fixed maintenance codes and an owner mention, never paths, raw logs, customer/payment data, secrets, private IDs or Host inventory. This visibly discloses a maintenance needs-attention status, not incident detail. GitHub's own subscription/inbox settings govern delivery; test the actual notification once. The notifier cannot detect its own stopped service, a powered-off Host, or notify while outbound GitHub access is unavailable. Failed sends remain pending for retry; there is no independent external heartbeat in this scope.

- Register a **separate private GitHub App** named exactly `RCAT POS Ops Notifier` on the owner's GitHub account, disable Webhook, subscribe to no events, Repository Permissions Issues read/write and Metadata read only, everything else no access. Install on **only** `yiwssx/rcat-pos-system` using selected repositories. Do not reuse either deployment-control App/PEM, an owner PAT, or a workflow credential. Issue #81 is the fixed destination; no issue creation, closing/editing, code writes, permission changes, deployment, Drive or DBA actions. API authenticates and verifies app/owner/installation/scope before sending; tokens are short-lived and narrowed to the exact repository. The App's permission is repository-wide Issues write (GitHub has no per-issue App permission); the installed code confines writes to one comment endpoint.
- From the exact reviewed checkout, use `sudo -H bash scripts/ops/install-portal-notifications.sh --apply APP_ID INSTALLATION_ID /absolute/private/app.pem`. The App key must be a regular mode-0600 file owned by the invoking operator. Import privately from local operator-controlled transfer, never paste in a chat, Issue or repository. The installer verifies a genuine bot-authored **TEST** comment (no incident), saves root-only credentials and state, and only then enables the independent timer. It refuses differing installed files, key/config, or unit overrides. No backup replay, application restart or other service installation.
- Expected markers: `PORTAL_GITHUB_NOTIFICATIONS=PASS DELIVERY=TEST` (an identical successful setup can return NO_NEW_EVENT), `PORTAL_NOTIFICATIONS_INSTALL=PASS`. Review the test notification in GitHub inbox under the owner account; ensure On GitHub notifications and issue subscription are enabled. Host acceptance is not proved by creating the App, code CI, or the owner merely seeing an assistant comment. Existing monitor/watchdog and jobs continue if the notification service fails. Inspect only sanitized markers via `sudo journalctl -u rcat-pos-portal-notifications.service -n 20 --no-pager`; pause only its timer using `sudo systemctl disable --now rcat-pos-portal-notifications.timer`. Revoke the dedicated App/key if compromised; do not restore/reuse deployment-control keys or reset backup credentials. No paid service, new external runner or public health endpoint is introduced.

## Original source records

- [G4-OPERATIONS-RUNBOOK](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G4-OPERATIONS-RUNBOOK.md)
- [G4-OPS-RETENTION-AND-STAGING-SOAK](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G4-OPS-RETENTION-AND-STAGING-SOAK.md)
- [G4-PORTAL-ONLINE-BACKUP](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G4-PORTAL-ONLINE-BACKUP.md)
- [G4-B1-B6-OPERATOR-RUNBOOK](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G4-B1-B6-OPERATOR-RUNBOOK.md)
- [G4-STAGING-B1-C-HANDOFF](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G4-STAGING-B1-C-HANDOFF.md)
- [ONPREM-STAGING-A1](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/ONPREM-STAGING-A1.md)
- [ONPREM-STAGING-A2-A3](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/ONPREM-STAGING-A2-A3.md)
- [ONPREM-STAGING-A4-A5](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/ONPREM-STAGING-A4-A5.md)
