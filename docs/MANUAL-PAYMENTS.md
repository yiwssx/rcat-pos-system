# Manual PromptPay, receiver approval and evidence handling
Payment remains separately gated, per Order, not per operational Bill. [#7](https://github.com/yiwssx/rcat-pos-system/issues/7) records closed payment engineering; [#81](https://github.com/yiwssx/rcat-pos-system/issues/81) records the accepted Restricted Pilot, not blanket authorization for live funds or wider Production. Nothing here approves a current operator action.

**Precedence:** the 28 Nov migration 053 platform review supersedes routine per-store CLI review; independent bank-verified recipient, revision, restricted delegated reviewer, approved retention policy, global flags and Merchant explicit enable remain necessary. G5 CLI emergency disable and G6 legacy approval/revoke are preserved as fallback, not a customer or Merchant self-approval route. The 90-day slip policy is scoped, not a global-erasure guarantee; approved 30 Nov maintenance and holds are described in [Operations and recovery](OPERATIONS-RECOVERY.md). Manual confirmation is not bank-verified settlement.

## Receiver setup, platform approval and emergency revocation

Original contract: [G6-RECEIVER-WEB-ACTIVATION](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G6-RECEIVER-WEB-ACTIVATION.md). Historical implementation/CI statements describe that increment, not live status. Where later policy above conflicts, later policy takes precedence.

Refs #81 (G4/G6 owner release), #7 (manual PromptPay M1).

## Staff journey
1. The authorized Owner/Manager opens **ตั้งค่าบัญชีรับเงิน**. A configured PromptPay ID remains masked and does not need to be retyped.
2. **เปิดรับชำระเงิน** becomes available only when the currently saved receiver revision was independently approved for this store **and** the API's QR+slip release controls are enabled under production Google-only auth.
3. Owner/Manager may pause and resume the *same approved recipient* in the web UI. No CLI is needed for routine toggles; status reload prevents stale changes.
4. Changing the receiver, a DBA emergency stop, or an operator revoke invalidates web reactivation and requires new independent approval. Payments and historical financial evidence are not deleted.

## Legacy operator fallback (migration 051–052; not a self-certification)
Saving an ID, checking a browser box, clicking Enable, or green CI is **not** bank ownership verification or G6 go/no-go. For the legacy CLI path, the on-prem authorized operator must independently verify actual recipient ownership, approved receipt/slip retention/backup and actual G4/G6 #81 gates, set the API QR and slip flags through a separately authorized release, and then approve the **exact disabled store receiver revision** using protected G6 access:

```bash
sudo env RCAT_POS_PAYMENT_G6_GO_NOGO=approved \
  RCAT_POS_PAYMENT_APPROVAL_REF=SIGNED_PRIVATE_REFERENCE \
  bash scripts/ops/g6-receiver-approval.sh approve TENANT_UUID STORE_UUID REVISION --apply
```

On payment/security incident the authorized operator must revoke the exact receiver revision, including when it is paused:

```bash
sudo env RCAT_POS_PAYMENT_APPROVAL_REF=PRIVATE_INCIDENT_REFERENCE \
  bash scripts/ops/g6-receiver-approval.sh revoke TENANT_UUID STORE_UUID REVISION --apply
```

The new script only marks approval or revokes it. It does not enable Payment, verify banks, change flags, install services, deploy, or grant production authorization. Keep the original operator G5 emergency disable available; its revision increment also invalidates the web approval. No public merchant self-approval path, and no receiver identifier or protected approval reference enters the browser or normal runtime logs.

## Security and regression expectations
- SQL enforces authenticated scoped owner/manager, exact tenant/store, expected revision CAS, independent DBA approval tied to receiver revision, release-ready flag for enabling, mask-only response, audit and no runtime table grants.
- API enforces Google session, allowed Origin, CSRF, strict request keys/types and runtime QR/slip flags. No finance-write flag is required for basic manual QR+slip.
- Disabling remains possible even after global flags are turned off. A stale client cannot override an operator emergency stop.
- No client-side paid inference. Manual receipt confirmation still requires checking external bank transactions.
- CI: existing PostgreSQL integration runner adds `tests/db/g6-receiver-activation.sql`; frontend/API checks via existing affected CI. Real RCAT IOT host, actual PromptPay account ownership, pilot, restore/retention and Production remain **BLOCKED pending explicit #81 approval**.

## Rollout/compatibility
- Migration `051_g6_approved_receiver_activation.sql` is additive and preserves old disabled state. `approved_revision` is NULL by default. An already operator-enabled legacy receiver remains enabled, but will not gain browser reactivation privilege by migration.
- Existing operator G5 scripts retain their privileges. A G5 operator disable increments the revision and invalidates any prior G6 approval.
- If code deploys with flags off, the web button remains unavailable; no funds are exposed.

## 2026-11-28 — Admin web approval (migration 053, supersedes per-store CLI review)

The canonical single-entry portal adds **อนุมัติบัญชีรับเงิน** at
`/platform/payments`. The Super Admin can delegate this specific permission
to active platform Admin accounts, and revoke it; regrant/suspension resets
the delegation. A Merchant cannot review its own request. Merchant setup and
routine pause/resume stay unchanged.

- After independently approved G4/G6 operational, recipient, privacy, backup
  and retention prerequisites, the operator authorizes the existing QR/slip
  release switches **once**, not per store. They stay off for non-money Staging
  and emergency global stop. Finance approval remains separate.
- Super Admin confirms the approved 90-day slip policy and restricted
  real-money pilot with a non-sensitive decision reference in the web portal.
  The policy starts off. Pausing it stops new web approvals, not existing
  obligations or all active receivers.
- The permitted Admin views a masked, paginated list; independently verifies
  bank recipient ownership, then supplies the **exact verified PromptPay ID**
  and non-sensitive review reference. The API compares it with the locked
  receiver revision; it never returns the complete stored ID to the browser.
  The actor who configured the receiver cannot also approve it.
- Approval sets the exact approved revision and per-store 90-day policy but
  leaves receiving disabled. Merchant explicitly enables the approved account.
  Rejection/revocation uses a revision compare-and-set, disables receiving,
  and invalidates the approval; recipient replacement invalidates it as before.
- Grant/policy and receiver decisions have actor and timestamp audit records.
  Raw IDs, bank evidence, secrets and customer data do not enter those records.
  A reference is not a bank verification result. Do not enter private data
  into references.
- The existing DBA emergency stop/revoke remains available. Do not relax
  deployment flags or mount DBA credentials in the API. No timer, image purge,
  backup pruning, actual receiving or payment confirmation is triggered by
  this migration or by the code release. 90-day access/retention policy still
  needs independent owner approval before any real payment pilot.

The existing database workflow runs `tests/db/g6-platform-payment-approval.sql`
with synthetic identities and IDs; real-money approval remains a separate
operator/owner decision under #81. Do not redo the unchanged ordering UAT.

### Simplified approval interface

The web screen generates opaque, unique audit references automatically (no
manual reference field). Open/pause policy uses an explicit confirmation;
delegation is accessible below the primary receiver queue. For a receiver
approval the reviewer enters only the independently bank-verified complete
PromptPay identifier once. The runtime API and migration 053 retain their
existing exact identifier, independent reviewer, grant, policy and revision
checks. Reject/revoke needs only confirmation. Failure is shown beside the
affected store/form, without storing or redisplaying full receiver identifiers.
Success is displayed only after refreshing the server-authoritative review
state. No schema, release flag, bank verification or payment logic changes.

## Manual financial operation, privacy and legacy CLI

Original contract: [G5-M1-MANUAL-PAYMENT-OPERATIONS](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G5-M1-MANUAL-PAYMENT-OPERATIONS.md). Historical implementation/CI statements describe that increment, not live status. Where later policy above conflicts, later policy takes precedence.

**Scope:** [Issue #7](https://github.com/yiwssx/rcat-pos-system/issues/7), [Draft PR #109](https://github.com/yiwssx/rcat-pos-system/pull/109). Release/physical Staging remains [Issue #81](https://github.com/yiwssx/rcat-pos-system/issues/81).

**Do not merge, deploy, enable a receiver, or accept real money merely because code or CI passes.** The existing order/stock/kitchen pipeline remains independent.

## What M1 does (and does not)

- A customer submits an **Order first**. The store sees it and may prepare/serve without Payment.
- When separately activated, an Order-specific tracking capability requests a PromptPay QR using the immutable server-sourced THB amount and the store's approved receiver.
- Customers may send a bounded image. A slip is **not proof of settlement**.
- An authenticated Owner/Manager opens a **private** image, checks the external **bank account's actual inbound transaction**, records the bank reference and exact amount, and explicitly confirms or rejects. `manual_confirmed` is **not** `bank_verified`.
- The independent Manual Finance view reports outstanding Orders, manual inbound confirmations, and outbound refunds recorded by staff. It also records under/overpayment, unmatched/late transfers, duplicated transfers and cancelled-after-transfer exceptions. **Nothing in these screens moves money**, verifies a bank through an API, produces an official receipt, or changes kitchen status.
- Refund request: `pending → manually_recorded | voided`. An Owner/Manager may request a refund only for an Order with a manually confirmed receipt; the sum of outstanding requests and recorded refunds cannot exceed that receipt. `manually_recorded` means staff checked an **external bank outgoing transfer** (amount and bank reference). A refund is **never automatic**.
- Exceptions are an auditable manual queue: `open → resolved`. Resolving an exception **does not** pay an Order or issue a refund.

## Fail-closed activation (operator-owned, not public API)

The code defaults to inactive. The operator must explicitly approve **all** relevant controls after Gate #81 is satisfied:

| Control | Required for | Default |
| --- | --- | --- |
| `RCAT_POS_PAYMENT_QR_RELEASE_APPROVED=true` | Order-specific QR | OFF |
| `store_promptpay_receivers.enabled=true` (DBA-only) | QR and slip intake; receiver ownership must be independently checked | FALSE |
| `RCAT_POS_PAYMENT_SLIP_RELEASE_APPROVED=true` | Guest PNG evidence intake (also requires QR flag) | OFF |
| `RCAT_POS_PAYMENT_FINANCE_RELEASE_APPROVED=true` | Manual refund / exception **writes** | OFF |

**There is no Merchant toggle to enable the receiver.** Changing the receiver disables it. Earlier unpaid QR snapshots must not re-expose an outdated receiver. Cashier/kitchen have no right to payment evidence, review, or finance ledger. Merchant writes require session, Origin and CSRF; guest evidence requires Order-specific Bearer and shared abuse budget. Invalid and cross-store actions are rejected by both API and SQL.

## Privileged per-store activation after G4/G6 acceptance

After independently verified HTTPS, real Google login, DB/backup restore, approved
private slip/backup retention and the store's **actual** receiving-account ownership,
the authorized operator may open exactly one store. This is not a Public UI toggle.

1. Owner/Manager enters the receiving PromptPay ID in **ตั้งค่าบัญชีรับเงิน**.
2. Operator checks the masked store receiver and its current revision:

```bash
cd /opt/rcat-pos-system
sudo bash scripts/ops/g5-receiver-gate.sh status TENANT_UUID STORE_UUID
```

3. Only after signed G6 approval and active API QR+slip release flags:

```bash
sudo env RCAT_POS_PAYMENT_G6_GO_NOGO=approved \
  RCAT_POS_PAYMENT_APPROVAL_REF=PRIVATE_APPROVAL_REFERENCE \
  bash scripts/ops/g5-receiver-gate.sh enable TENANT_UUID STORE_UUID REVISION --apply
```

4. For emergency suspension (no deletion of old transfer evidence):

```bash
sudo env RCAT_POS_PAYMENT_APPROVAL_REF=PRIVATE_INCIDENT_REFERENCE \
  bash scripts/ops/g5-receiver-gate.sh disable TENANT_UUID STORE_UUID REVISION --apply
```

Exact tenant/store UUIDs, revision locking, an explicit apply switch, a private
approval reference and redacted SQL audit prevent accidental cross-store switches.
The script neither verifies a bank account nor independently verifies owner signoff.
**Do not run it in Local Demo or use the staging stack as an unapproved Production release.**
One bounded actual bank-in/manual-confirmation reconciliation is still mandatory
before opening customer-facing payments for a newly approved scope. Use [#81](https://github.com/yiwssx/rcat-pos-system/issues/81) for the accepted scope and any future release evidence; do not reopen the accepted Restricted Pilot.

## Manual reconciliation procedure

1. In Merchant, select **กระทบยอดและคืนเงิน** for an authorized store. Use 7/30/90 days.
2. Compare the manual confirmed receipt **events** in that period to the store's bank inbound statement. Compare manual recorded refund **events** to bank outbound transfers separately.
3. For discrepancies: open an exception with the appropriate category, Order reference if known, amount, and a redacted explanation. Do **not** include card, account, national ID or raw bank reference in free text. Never silently reassign a transfer between Orders.
4. For a refund, confirm a valid Order/amount, create the pending request, make the **actual refund outside RCAT POS** using the Merchant bank, independently inspect the bank outflow, and enter its transaction reference and exact amount to record it. If no transfer occurred, void the pending request instead of marking paid.
5. For a cancelled Order with an already manually confirmed receipt, do not erase the receipt or mutate the Order price; follow the separate refund/exception process. Late/duplicate/partial transfers must be investigated manually.
6. Resolve exceptions with the actual investigation outcome and audit trail. Do not infer automatic settlement from closure.

**Metric meaning:** `orderTotalSatang` and `outstandingSatang` are **Order-creation cohorts**; `manualReceiptSatang` and `manualRefundRecordedSatang` are **bank-check record timestamps**. They can cover different Orders and must **not** be directly subtracted as the same cohort. `manualReceipt - manualRefundRecorded` is only a staff register of events, **not** bank balance or verified revenue. Summary sums are transmitted as decimal **strings** to preserve exact bigint satang. Item lists are bounded to 50 per section; summary aggregates use the full selected period. Pending refunds and open exceptions remain visible even outside that period.

## Evidence privacy and operator obligations

- Slips are private `bytea` inside PostgreSQL and therefore **also enter every relevant database backup**. Bounded PNG only, max 512 KiB (one Order has at most three attempts); no public file bucket or URL. The customer-side canvas attempts to strip source metadata; server validates CRC, structure, dimensions and inflated raster size.
- Bank transaction references are persisted only as **store-scoped digests**, not cleartext. Do not expose them or the actual slip in logs, Issues, screenshots or test fixtures.
- **No automatic retention purge or destructive restoration/purge script is authorized.** Before any real customer evidence: the owner must choose retention period and deletion trigger, backups/offsite retention/erasure scope, access-review and incident procedure under #81. A technically successful database backup may still be unacceptable if sensitive evidence is retained longer than approved.
- Freeze a non-money QA environment for CI and controlled browser checks. Test data must remain synthetic; no real bank receipts or live transfers in GitHub Actions or public artifacts.

## Controlled Pilot: 90-day slip image lifecycle

The owner-selected pilot policy is fixed at 90 elapsed days (2,160 hours)
from server submission, scoped to an explicitly admitted store. Migration
050 adds a nullable operator-owned receiver policy; no receiver, policy or
payment flag is enabled by the migration. Once the policy is set, authenticated
image access expires at the deadline even before maintenance runs. A bounded
DBA-only operation removes PNG bytes only; it preserves slip IDs, hashes,
review/bank evidence, audit, attempt counts and payment/order states, including
pending reviews. Expired pending reviews remain visible with a clear notice;
staff must still check the actual bank transaction.

Both the operator and Merchant web activation gates require an approved
90-day store retention policy before enabling payments. The browser sees only
readiness status and cannot set retention or self-approve a receiver. Do not configure it or run a purge solely on the basis
of the migration/CI. The authorized operator must agree an exact store,
deletion/access/incident/backup disposal policy and G6 approval. The DBA
operation is `rcat_private.purge_expired_payment_slip_images(tenant_uuid,store_uuid,limit)`
with a fixed server cutoff and 1–100 rows per transaction. No general-purpose
delete, runtime execute grant or automatic scheduler is installed. Schedule
and monitor a bounded approved maintenance operation before real intake.
Logical removal is not physical erasure of historical PostgreSQL pages, WAL,
snapshots or backups; define and prove those separate disposal and isolated
restore boundaries, including reapplying expired-image controls before restored
data becomes accessible. No automated bank verification, Finance Write,
Production or offsite configuration follows from this change.

## G4/G6 release acceptance requirements for new or wider scopes

Record actual acceptance only in [#81](https://github.com/yiwssx/rcat-pos-system/issues/81). The following requirements are not a live progress checklist and do not reopen the accepted Restricted Pilot.

- Owner-approved retention/erasure and private backup/offsite policy, with demonstrated safe restore and disposal boundaries.
- Real RCAT IOT staging domain/TLS, Google Workspace access, allowed Origins, private databases/roles and backup checked by an authorized operator.
- Physical Android/iOS one-phone QR and slip flow, Desktop/Tablet Owner and Manager reviews, cancelled Order edge cases, concurrency/replay tests, responsive V6 Visual UAT.
- Verified receiver ownership and controlled real banking compatibility; explicitly approved limited live-funds pilot and reconciliation against the external bank.
- Exception/refund response, audit review and separation of manual confirmation from bank/provider verification understood and accepted.
- Independent explicit human G6 **go/no-go**, then signed release/controlled rollout and rollback plan. **Never infer this from a green PR/CI.**

## Implementation paths

`db/migrations/036–040`; `tests/db/g5-*.sql`; `apps/api/src/payments/`; `apps/customer/src/app/guest-track.page.ts`; `apps/merchant/src/app/payment-review.page.ts` and `merchant-finance.page.ts`. Review is part of **existing** #7; operator release remains in existing #81. No additional Issue, tracker or CI matrix is required.

## Original source records

- [G6-RECEIVER-WEB-ACTIVATION](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G6-RECEIVER-WEB-ACTIVATION.md)
- [G5-M1-MANUAL-PAYMENT-OPERATIONS](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G5-M1-MANUAL-PAYMENT-OPERATIONS.md)
