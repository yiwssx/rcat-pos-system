# Order delivery, browser qualification and durable replay
Reference for existing CI and integrity contracts, not current test results or a task queue. See [#13](https://github.com/yiwssx/rcat-pos-system/issues/13) and [#81](https://github.com/yiwssx/rcat-pos-system/issues/81) for accepted scoped pilot; [Lean delivery](LEAN-EVIDENCE-DELIVERY.md) for evidence reuse. CI tests cannot certify wider runtime scope. Replay is controlled by the durable acknowledgement cursor, not Last-Event-ID; never delete unacknowledged data or conflate notifications with financial state.

## Guest and Merchant browser + HTTP

Original contract: [G4-BROWSER-HTTP-QUALIFICATION](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G4-BROWSER-HTTP-QUALIFICATION.md). Historical implementation/CI statements describe that increment, not live status. Where later policy above conflicts, later policy takes precedence.

**Scope:** non-payment end-to-end reliability tests on **disposable CI PostgreSQL**, not a staging capacity certificate or live customer acceptance test. The user-facing Customer and Merchant UIs are Angular; the API is NestJS. G5 PromptPay is deliberately not exercised.

## Environment

`.github/workflows/g4-browser-http.yml` runs on GitHub Actions with:

- PostgreSQL 16 in a local disposable service, migrations applied and known
  development-only HTTP login fixtures created with no real credentials.
- Node 24 / pnpm 10 with the repository's **unchanged frozen pnpm lockfile**.
- NestJS API at `127.0.0.1:3000`, the exact existing Angular development
  proxy target. Customer and Merchant Angular apps are served on separate
  loopback origins.
- A version-pinned `playwright@1.56.1` installed **only in /tmp**, with
  Chromium, so shipping app dependencies and the production bundle do not
  acquire a browser automation framework.
- Session-cookie/CSRF checks, Origin allowlist, and real database-backed Orders.
  Dev password login is enabled **only** in this isolated test environment.

The entry point is `tests/e2e/g4-browser-http.cjs`. No payment provider, bank
account, external production domain, public staging URL, or real customer data
is used. Screenshot artifacts, when a test fails, use synthetic Order/menu
data and expire after five days.

## Browser journey

1. On a mobile-sized Chromium context open an authentic table **ordering**
   QR visit URL fragment, resolve the menu through the API and verify the
   bearer secret is removed from the browser's address bar.
2. Add a product to a real Angular cart. Disable the customer browser's
   network to verify checkout is disabled; restore connectivity and submit.
3. Wait for the Order Tracking route and server-backed `not_requested`
   Payment state without claiming money was received.
4. Sign into two independent Merchant browser contexts through test-only
   authentication, load the same store board, and confirm the newly submitted
   Order exists on both devices.
5. Accept it on one device and verify status reconciliation on the other and
   after the Customer manually refreshes its status.
6. End one Merchant session with the real CSRF-protected logout endpoint;
   refreshing that browser must not continue to reveal the Order board.

## HTTP burst and correctness assertions

The same fixture is reused for true HTTP requests through the Angular
proxy and NestJS API, not direct stored-procedure calls:

- 24 concurrent requests with identical `Idempotency-Key` and cart must
  produce one Order; exactly one response is `replayed=false`.
- 24 independent Order requests commit once each. PostgreSQL queries confirm
  immutable amounts, Order count and exactly one `order.submitted` Outbox
  event per Order (no phantom customer Orders).
- After the staff rotates the table's visit token, eight requests using the
  obsolete QR token must all return 404 and create zero additional Orders.

Durations are printed in milliseconds (p50/p95) for CI diagnostics.
These numbers include Node, proxy, application connection queues and
PostgreSQL overhead. They are **not** a declared production SLO, load-test
throughput capacity, or a substitute for a sustained soak test.

## Remaining release gates

- Multiple worker nodes and sustained peak-hour HTTP capacity with error-rate
  thresholds, server telemetry and bounded SSE/backpressure.
- Browser version/device matrix, accessibility, reconnect after mobile sleep,
  session expiration across Google OAuth flow, and screen reader support.
- Actual staging and backup/restore disaster-recovery drills before any
  Production decision.
- G5 PromptPay per Order, provider verification, refunds and reconciliation
  remain LAST, followed by G6 release qualifications with real money controls.

## SSE limits, security and replay

Original contract: [G4-SSE-CAPACITY-REPLAY](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G4-SSE-CAPACITY-REPLAY.md). Historical implementation/CI statements describe that increment, not live status. Where later policy above conflicts, later policy takes precedence.

**Status:** CI-only qualification. This does NOT establish multi-instance
capacity, infrastructure/proxy SSE support, or a Production SLO. Related:
#8 (Merchant Operations), #10 (Security/Recovery), #13 (master tracker).

## Architecture under test

The existing NestJS Merchant SSE stream has a per-instance cap of **32
long-lived connections**. Each stream polls the tenant/store-scoped
PostgreSQL Outbox every three seconds, pages at most 50 events, and releases
its database connection after each query. A client-side `Last-Event-ID`
is advisory and MUST NOT override the durable staff acknowledgement cursor.
Clients perform authoritative Order reconciliation before acknowledging
committed Outbox events. The stream is an advisory wake signal and never a
Payment or bank-verified event.

## Automated qualification

`tests/e2e/g4-sse-qualification.cjs` runs as part of the existing
`tests/e2e/g4-browser-http.cjs` scenario inside
`.github/workflows/g4-browser-http.yml`. Guest checkout and staff login use the real NestJS API behind the Angular
test-only HTTPS proxy. **The SSE capacity probe starts a fresh, second
NestJS instance on loopback port 31949**, sharing the same ephemeral
PostgreSQL 16 database. This eliminates legitimate streams remaining from
prior Merchant browser tabs when measuring the exact per-instance cap.
A staff logout through the first instance must revoke an SSE feed on the
second instance. The second instance is reached directly from a trusted CI
Node test client; it is not a public or browser HTTP endpoint.

| Invariant | Test |
| --- | --- |
| Anonymous / foreign tenant | Stream requests return 401 / 404, before any SSE response body is sent |
| Outbox backlog >50 | 35 extra independent real HTTP Orders after the prior E2E/HTTP run force two Outbox pages |
| Replay completeness | Parse at least 55 real SSE event frames, validate server IDs, Order references, increasing 64-bit cursors, and no tracking token or payment data |
| Durable acknowledgement | Acknowledge the 50th Outbox ID using real CSRF-protected HTTP endpoint |
| Forged Last-Event-ID | Reopen with header `9223372036854775807` and prove the first SSE event starts immediately after the persisted acknowledged cursor, **not** the forged value |
| Maximum connections | 32 simultaneously open SSE responses must succeed; the 33rd must receive HTTP 503 |
| Socket cleanup | Abort one stream and verify a replacement opens successfully, without restarting the API |
| Committed Order wake | Submit a new real HTTP Order and verify the remaining live SSE stream delivers its exact persisted event ID |
| Session revocation | Revoke the authenticated staff Session while SSE is connected; next poll emits `access-revoked`, and new stream authorization fails |

Each test has bounded HTTP deadlines, checks the exact response status and
persists no live credentials. Open streams are aborted in a `finally` block.
CI uses only existing test identities and the ephemeral HTTPS certificate;
it does **not** relax Secure/HttpOnly/CSRF requirements or persist bearer
tokens into URLs.

## Non-Payment release gaps

- Repeat against multiple NestJS workers / replicas with a reverse proxy,
  idle timeouts, L7 buffering configuration and full connection-limit metrics.
- Sustained multi-hour soak at measured peak concurrency, reconnection
  thundering-herd protection, backpressure/slow-reader and resource telemetry.
- Mobile physical screen-sleep/reconnect and actual device-browser matrix.
- Backup/restore, incident alerting, disaster recovery and security review.

G5 per-Order PromptPay is still LAST. No Production deployment, live Payment
QR, bank account, or public Merchant session is exercised here.

## Update: cross-process SSE consistency (8 Nov 2026)

The CI probe now also opens **both** an authenticated primary HTTPS
Merchant-proxied stream and an isolated second NestJS API stream at the
same time. A single newly committed Order must appear in both with the
same durable event ID. After an authoritative scoped Merchant Order
lookup, the primary HTTP endpoint acknowledges the event; the second
API's feed immediately observes the shared PostgreSQL acknowledgement.
This establishes **two-process event/cursor correctness in CI**, not a
sustained multi-replica capacity or physical Staging SLO.

A separate operator-only PostgreSQL retention preview is described in
[the G3 Outbox retention document](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G3-OUTBOX-RETENTION-PREVIEW.md). It
reports old events and recorded ack watermarks without deleting
unacknowledged data or granting runtime SQL access. Production retention
policy and maintenance scheduling remain open.

## Read-only Outbox retention preview

Original contract: [G3-OUTBOX-RETENTION-PREVIEW](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G3-OUTBOX-RETENTION-PREVIEW.md). Historical implementation/CI statements describe that increment, not live status. Where later policy above conflicts, later policy takes precedence.

G3 does **not** delete Order events yet. A database administrator can review
Outbox accumulation with a PostgreSQL 16 `security_invoker` view:

```sql
SELECT tenant_id, store_id, event_count, older_than_30_days,
       oldest_event_at, oldest_event_id, newest_event_id,
       cursor_accounts, lowest_recorded_ack,
       events_after_slowest_recorded_ack
FROM rcat_private.order_outbox_retention_preview
ORDER BY older_than_30_days DESC, event_count DESC;
```

Use a **privileged, audited maintenance connection**; `rcat_auth`, `rcat_app`
and public users have no SELECT privilege on the view, underlying Order
Outbox or staff cursor table. The view is informational and performs no
DELETE/UPDATE, no mutation, and no per-request scan. The database integration
suite checks that it cannot change committed event data and runtime roles
are denied.

## Retention interpretation and limits

- `event_count` and `older_than_30_days` quantify retained events by
  tenant/store. The **30-day interval is an observation threshold only**,
  not an approved deletion SLA or automatic expiry.
- `cursor_accounts` counts staff accounts that have *recorded an ack
  cursor*, not every staff member currently entitled to the store.
  `lowest_recorded_ack` / `events_after_slowest_recorded_ack` therefore
  are **not proof that every active/offline device received an event**.
- The canonical Order records, durable status history and item snapshots
  remain distinct from advisory Outbox events. Never purge the only evidence
  of an unacknowledged Order, and do not equate a browser SSE receipt with a
  persisted acknowledgment or a verified payment.
- A proposed retention/purge routine must await operator approval of
  account offboarding, max offline window, backup/replay proof, recovery
  watermark, legal retention and staging failure injection. No destructive
  pruning trigger or API endpoint has been added.

## G3 dual-instance SSE regression

`tests/e2e/g4-sse-qualification.cjs` now opens two authenticated SSE feeds
on **independent Node/NestJS API processes**, with separate PostgreSQL
connection pools. One is behind the real CI Merchant HTTPS proxy and the
other uses a direct loopback test listener. A newly committed HTTP Guest
Order must produce the **same Event ID and Order** in both streams; the
test then looks up the authoritative Order via tenant-scoped Merchant API,
acknowledges the event through the primary API and verifies the
second API immediately sees the same PostgreSQL cursor. Existing tests also
verify 32 SSE sockets / instance, the 33rd HTTP 503, forged Last-Event-ID
rejection, nginx restart replay and cross-process staff session revocation.

These tests demonstrate cross-process cursor/event consistency on one
ephemeral Postgres instance; they do **not** demonstrate multi-host
production resilience, multi-hour soak, genuine Android/iOS process
suspension, load-balancer idle timeouts or alert delivery. Physical Staging
and operator signoff remain open. No Payment/PromptPay and no Production.

## Original source records

- [G4-BROWSER-HTTP-QUALIFICATION](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G4-BROWSER-HTTP-QUALIFICATION.md)
- [G4-SSE-CAPACITY-REPLAY](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G4-SSE-CAPACITY-REPLAY.md)
- [G3-OUTBOX-RETENTION-PREVIEW](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G3-OUTBOX-RETENTION-PREVIEW.md)

## Parallel Order and inventory contention qualification

Original: [CONCURRENT-ORDERS-QUALIFICATION](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/CONCURRENT-ORDERS-QUALIFICATION.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

> Scope: **real parallel PostgreSQL transactions in an isolated CI database**, not a production-traffic benchmark. No live customers, no physical payment QR, no bank integration, and no Production deployment. Related: #10, #6, #9, #13.

## Why this exists

Sequential PostgreSQL assertions cannot establish that separate database sessions
remain safe when multiple guests submit at once and multiple devices accept,
cancel or review stock returns. The test harness opens a **separate transaction
for each operation** over a bounded connection pool. It runs after the
existing one-request SQL and HTTP security regressions.

**Source of truth:** `scripts/load/concurrent-orders.mjs`.

### CI assertions

| Scenario | Concurrent calls | Exact invariant |
| --- | ---: | --- |
| Guest double-click / retry, same visit+key+cart | 24 | One Order and one outbox `submitted` event, 1 initial result, 23 replays; changed-cart reuse fails |
| Unique guest checkout before stock reservation | 24 | 24 distinct submitted Orders; no Payment or stock consumed during checkout |
| Two shared ingredients, only 7 units of limiting ingredient | 24 | Exactly 7 accepted, 17 insufficient-stock conflicts; other ingredient partial debit must roll back |
| Cancel 3 accepted Orders from two devices each | 6 | Exactly 3 cancellations and 3 state conflicts; 6 return movements, 6 marked allocations |
| Re-accept single submitted Order from two devices | 2 | One winner, one CAS conflict; stock consumed once |
| Approve same unused ingredient return from two reviewer devices | 2 | One new movement, second idempotent replay |
| Expired/rotated QR (revoked visit) from old clients | 24 | No new Orders; all requests rejected |
| Forged cross-tenant Order status transition | 1 | No access, no mutation |
| Order/outbox/movement/payment integrity | final check | Atomic state/movements, no extra outbox event, all `payment_state=not_requested` |

All retries use the same explicit idempotency key; invalid changes are not
silently overwritten. Failures are classified by PostgreSQL SQLSTATE:
`P0004` (insufficient stock), `P0001` (stale Order state), `42501`
(invalid tenancy/QR access) and `23505` (changed idempotency payload).
An unexpected `40P01` deadlock, `55P03` lock timeout, connection error,
integrity violation or unintended permission is a **test failure**, not
a successful checkout.

## CI execution and diagnostic measurements

The PostgreSQL CI job runs **both 24-request and 64-request burst profiles**, each with a fresh random test tenant and at most 16 actively connected PostgreSQL sessions. They exercise real transactions but do not simulate hundreds of production nodes.

The PostgreSQL CI job provisions its own disposable PostgreSQL 16
`rcat_ci_test` database. The script guards against use outside
`CI=true`, the exact test database name and a loopback database address.
It seeds uniquely named test tenants and a dummy local session, never real
merchant credentials. All business mutations use `SET LOCAL ROLE rcat_auth`
and the repository's authenticated SECURITY DEFINER functions. Only the
fixture setup and final invariant verification use the ephemeral CI
database's privileged role.

Run locally **only in a disposable CI-equivalent database**, with migrations
and fixture roles present, for example:

```bash
CI=true PGDATABASE=rcat_ci_test PGHOST=127.0.0.1 \
  RCAT_LOAD_CLIENTS=24 node scripts/load/concurrent-orders.mjs
```

The harness supports 8–64 parallel tasks but caps actual PostgreSQL
connections at 16 to avoid destabilizing CI. It prints JSON summaries of
successes, failure SQLSTATE counts, and end-to-end p50/p95/max latency in
milliseconds. These times include pool wait and test-runner overhead.
**No artificial SLO or throughput target is claimed.** Measure real
p95/p99, CPU, Postgres waits, gateway limits, SSE connection counts, client
retries and dropped connections in separately isolated Staging before
considering capacity fit.

## Non-payment release gates not satisfied by this CI check

- Multi-user HTTP checkout and Merchant Browser E2E on actual mobile/desktop,
  with browser sleep/reconnect, SSE retry/backpressure and expired sessions.
- Sustained concurrent arrival rate and long-running soak; DB and app server
  metrics, resource exhaustion, network faults and failover behavior.
- Order and inventory database backup/restore with migration replay; RPO/RTO
  and recovery verification, retention and alerting.
- Staging threat-model signoff, operational incident response and deliberate
  operator/manual stock return abuse cases.

Do not interpret this regression as production readiness. **G5 PromptPay
per Order remains the final business feature**, followed by G6 integrated
security and real-money go/no-go.
