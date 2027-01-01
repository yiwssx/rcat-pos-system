# RCAT POS System

Hardware-free, mobile-first, multi-merchant QR ordering SaaS.

> **Delivery status:** [GitHub Issues](https://github.com/yiwssx/rcat-pos-system/issues/13) are the sole task tracker. Read #13 for the owner-accepted Restricted Pilot closeout, #81 for operational acceptance and deferred wider release gates, and #7 for payment engineering. This README describes the product and operation boundaries, not current rollout status or a blanket live-payment/Production approval.

## Architecture

- `apps/customer` — Angular mobile-first guest frontend
- `apps/merchant` — Angular merchant frontend with bounded static-only PWA offline shell
- `apps/admin` — Angular platform administration frontend
- `apps/api` — NestJS HTTP API (authenticated tenant, Guest Order and inventory services; non-payment)
- `libs/contracts` — shared Order/Payment type declarations and safe satang parser
- `pnpm + Nx` — workspace tasks and affected-project CI

Technology: Angular 22, NestJS 11, Nx 24, TypeScript 6, Node.js 24, pnpm 10. Order-level manual PromptPay, slip confirmation and reconciliation have an independently gated payment boundary; see [G5-M1](https://github.com/yiwssx/rcat-pos-system/issues/7).

## Single website and role-aware workspace

The canonical portal serves QR guests and signed-in store staff/owners from one
origin. See [single-entry operation and configuration](docs/SINGLE-ENTRY-PORTAL.md).
Local uses https://localhost:11880/; Staging configuration is owned by the operator.

## Local development

For a one-command Docker demonstration with seeded menu/table data and a local
login (no Domain or Google OAuth setup), see [Local Demo](docs/LOCAL-DEMO.md).

Requires Node.js 24.24.0, pnpm 10.34.10:

```bash
corepack enable
corepack prepare pnpm@10.34.10 --activate
pnpm install --frozen-lockfile

pnpm exec nx show projects
pnpm build
pnpm test
pnpm typecheck
pnpm lint

pnpm dev:customer
pnpm dev:merchant
pnpm dev:admin
pnpm dev:api
```

See [bootstrap and limitations](docs/BOOTSTRAP.md), [delivery requirements and gates](docs/ROADMAP.md), and [Master Issue #13](https://github.com/yiwssx/rcat-pos-system/issues/13).

## Product goals

- Merchants open/manage stores using a browser, tablet or phone; no mandatory POS hardware.
- Guests scan a store/table **ordering QR** to place an Order.
- Each Order has its own payment obligation and gated PromptPay request; showing a QR or receiving a slip is not bank verification.
- Strict multi-tenant authorization, idempotency, accurate money and resilient order delivery before public release.

## Security

Do **not** deploy to Production, admit stores or enable real customer payments outside the applicable explicit owner approval and verified release policy. `/api/health` indicates process availability only; `/api/ready` rejects readiness until core dependencies and isolation tests are complete. See [SECURITY.md](SECURITY.md).


## On-prem staging and lean CI

- **Selected staging architecture:** RCAT IOT On-prem with isolated Docker Compose and operator-approved RMS HTTPS ingress. Use [A1 staging package](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/ONPREM-STAGING-A1.md) as the legacy packaging reference and [single-origin portal](docs/SINGLE-ENTRY-PORTAL.md) for the canonical portal topology. Actual deployment/acceptance is not inferred from this documentation.
- **Do not run full local CI on IOT.** `scripts/ci/impact-policy.mjs` routes change-scoped GitHub Actions; [Lean Evidence-Based Delivery](docs/LEAN-EVIDENCE-DELIVERY.md) and [historical CI evidence register](docs/evidence-register.json) explicitly distinguish code checks from real host/provider approval.
- [#80](https://github.com/yiwssx/rcat-pos-system/issues/80) records historical coding evidence; [#81](https://github.com/yiwssx/rcat-pos-system/issues/81) governs operational acceptance and deferred requirements; [#82](https://github.com/yiwssx/rcat-pos-system/issues/82) preserves historical decisions. Autonomous nonpayment staging is separately governed by [deployment-control #75](https://github.com/yiwssx/rcat-deployment-control/issues/75).

## Technical documentation by domain

- [Staff identity and access](docs/IDENTITY-ACCESS.md), [Merchant administration](docs/MERCHANT-ADMINISTRATION.md) and [Database tenancy](docs/DATABASE.md)
- [Catalog lifecycle and modifiers](docs/CATALOG-PRODUCT-LIFECYCLE.md), [Inventory operations and dual control](docs/INVENTORY-LEDGER.md)

- [Guest ordering, catalog and QR security](docs/GUEST-ORDERING-CONTRACTS.md) and [store service modes](docs/STORE-SERVICE-MODES.md)
- [Order delivery and replay qualification](docs/ORDER-DELIVERY-QUALIFICATION.md)
- [Manual payments and independent receiver approval](docs/MANUAL-PAYMENTS.md)
- [Operations and recovery](docs/OPERATIONS-RECOVERY.md)
- [Interaction design and visual history](docs/INTERACTION-DESIGN.md); [current theme](docs/UI-MODERN-PASTEL-SAAS.md)

Each canonical guide links the exact pre-normalization commit for original details. Mutable status remains in GitHub Issues. No historical rollout sequence grants current authorization.
