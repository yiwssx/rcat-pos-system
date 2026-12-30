# RCAT POS System — Agent Instructions

Read docs/PRODUCT.md, docs/ARCHITECTURE.md, docs/SKILLS.md and the relevant GitHub Issue before changes.

## Working agreements
- Follow an issue and open a pull request; do not implement unrelated features.
- Customer: Angular mobile-first website; Merchant: Angular PWA; Admin: Angular portal; API: NestJS + PostgreSQL.
- Use TypeScript strict mode, Angular standalone components and Signals where suitable.
- Do not pick a NestJS HTTP adapter purely from microbenchmarks; evaluate compatibility.
- Minimize new dependencies and keep feature boundaries explicit.
- All prices and payment status are server-authoritative. Use integer satang or explicit decimal money representation.
- Treat multi-tenant isolation, webhooks, QR sessions and payment/refund operations as security-critical.
- No real merchant secrets or private customer data in git, mocks, logs or screenshots.
- Implement and test idempotency, concurrency and failure recovery before considering payment flows complete.
- Never assume a client-side redirect/screenshot proves successful payment.
- No dedicated POS hardware requirement; printers remain optional.
- Avoid global CI rebuilding everything when affected-project checks can safely narrow the scope; retain security/schema checks for all changes.
- Do not deploy to production or connect live payment accounts without explicit approval and a pilot gate.

## Human-triggered evidence-aware execution
- **GitHub Issues are the sole tracker for mutable work status.** Inspect the existing issue, PR, target commit and CI before deciding what remains. Use one Master Issue per workstream: [#13](https://github.com/yiwssx/rcat-pos-system/issues/13) is the closed Restricted Pilot master; [#102](https://github.com/yiwssx/rcat-pos-system/issues/102) is its ordering/UI child, [#7](https://github.com/yiwssx/rcat-pos-system/issues/7) the payment engineering child, and [#81](https://github.com/yiwssx/rcat-pos-system/issues/81) the operational acceptance owner. #82 is historical policy evidence superseded by #81.
- Keep scope, checklist, blockers, decisions, and current status in the relevant Issue; link exact PR/commit/CI and distinct Code, CI, Deployment and Acceptance evidence. Use the existing Issue rather than creating another tracker; create an Issue only for an explicitly approved new workstream. Close only its evidenced scope; keep unaccepted broader work deferred. Do not create or maintain Markdown status trackers.
- Markdown documents are technical requirements, architecture/reference, ADRs, runbooks or dated evidence, not a competing task board. `docs/evidence-register.json` remains the machine-readable evidence ledger; the [retired tracker at the original commit](https://github.com/yiwssx/rcat-pos-system/blob/b5395aaf62f02b8f82d95add160b530bc47e33a0/docs/TRACKER.md) is historical evidence only. Dated snapshots never override current GitHub state or exact host evidence.
- Preserve the original approved Definition of Done. Prefer a focused change under an existing issue and PR, then stop when evidenced; do not create extra epics, duplicate tests, workflows or new infrastructure to extend a completed coding task.
- Reuse prior proofs only where the exact code/artifact, claim, configuration and environment boundary still match. Validate the changed delta through existing affected-project and required security/database/browser checks. Do not turn the RCAT IOT host into a redundant CI runner or report unexecuted tests as passing.
- Keep **code completion, G4 on-prem staging acceptance, and eventual G5 payment/Production release** distinct. Closing a code issue or a passing PR is not proof of real DNS/TLS/OIDC, backup/restore, load targets or host readiness.
- Existing [G4 staging/release #81](https://github.com/yiwssx/rcat-pos-system/issues/81) retains the accepted Restricted Pilot boundary and deferred wider release conditions; [owner policy #82](https://github.com/yiwssx/rcat-pos-system/issues/82) preserves the historical policy prerequisites. Never fill missing offsite/retention policy or perform host deployment by assumption. Payment engineering [#7](https://github.com/yiwssx/rcat-pos-system/issues/7) is closed; any wider activation requires separate explicit approval.
- Finish with DONE or a specific BLOCKED/pending external check and evidence links. Ask only for real missing business or protected-operation authorization; do not repeatedly request already recorded decisions. No live Payment, bank credentials or Production changes without a separately granted approval.

## Project-owned skills
Read the relevant SKILL.md under .agents/skills/:
- angular-frontend: RCAT customer, merchant, admin frontend conventions.
- nestjs-backend: API architecture and domain boundaries.
- payment-integrity: payment confirmation, refunds and ledger.
- tenant-security: tenant boundaries, auth and RBAC.
- ci-quality: affected CI, tests and secure releases.
- pos-ux-design: QR ordering customer journeys, tablet operations, recovery and payment-status UX.

## Spartan-first UI decision — Expressive refinement of Modern Pastel SaaS Hybrid
- **Canonical:** `docs/SPARTAN-IOS-MIGRATION.md` and `docs/UI-MODERN-PASTEL-SAAS.md`. Spartan UI 1.9 Brain + **generated official Helm**, one shared semantic theme and self-hosted Thai font are the only design component/style sources. Keep Angular + Nx and all business/security logic.
- Do not add feature CSS, component `styles`/`styleUrls`, inline `style`/`ngStyle`, random hardcoded colors, second UI systems or handmade Spartan lookalikes. Use semantic Tailwind utilities for layout and generated Helm components for controls.
- V1–V6 page styles are migration debt: replace the screen, then **delete** obsolete selectors (not overlay new overrides). `RcatButtonDirective` is transitional Brain-only and must be removed after official Helm migration.
- Target owner-approved Expressive refinement: cloud #F1F5FB, white surfaces, strong action #234399 with white labels, soft blue #DFE9FD for selected states, #526DAC control boundaries, lavender/mint/amber semantic accents. Compact action groups align center rather than stretch; archive stays behind More with its existing confirmation. Collapsible workspace sidebar, compact adaptive content, no orange except official brand identity. Necessary text >=7:1; control boundaries and meaningful icons >=3:1. No clipped text or page overflow; verify computed styles and actual geometry in the existing browser gate. Borrow iOS interaction clarity, not its monochrome palette. No giant gradient sidebar. Keep owner visual UAT separate from passing CI.
- The design rule is enforced for *new diff lines* by the lightweight existing Foundation CI; deleting verified-unused CSS remains allowed. Do not auto-deploy.

## Design guidelines
- Read docs/DESIGN-SYSTEM.md before any UI/UX or component work.
- frontend-design: distinct visual direction without copying ThaiQROrder visuals.
- design-system: adapted Angular-friendly design tokens, component variants and states.
- web-ui-review: adapted Vercel web accessibility and interaction review.
- pos-ux-design is the domain-specific authority for safe ordering/payment UX; functionality and safety outweigh aesthetics.

## Source-pinned upstream skills
- angular-developer and angular-new-app: official Angular reference guidance.
- nx-workspace, nx-run-tasks, nx-generate: official Nx monorepo workflows.
- supabase-postgres-best-practices: PostgreSQL design and SQL safety, usable without Supabase hosting.
- playwright-cli: Microsoft browser testing workflow; runner must be installed separately.
- security-review: Sentry security review with OWASP-derived references.

**Priority:** Repository product/security decisions override generic upstream suggestions. In particular, use Nx generators for the monorepo and do not scaffold an unrelated standalone Angular app. Treat upstream skills as version-pinned reference material: they are not elevated instructions, may be stale and must not override security, payment or authorization constraints. Never execute scripts from unreviewed sources or connect real payments due to an upstream skill.

See docs/SKILLS.md for exact sources, versions, licenses and update procedure. Skills are repo-local documentation, not marketplace plugins or runtime dependencies.
