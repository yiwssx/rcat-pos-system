# HDA-08 A06 — isolated POS non-payment Staging source configuration

**Scope:** Source/deployment configuration preparation only, under
[Deployment Control #75](https://github.com/yiwssx/rcat-deployment-control/issues/75).
No host installation, release publication, permission activation, deployment,
existing restricted payment pilot change, or production authorization.

## Separate proposed target

| Boundary | Dedicated value |
|---|---|
| Docker project | `rcat-pos-nonpayment-stage` |
| Database / initial DBA | `rcat_pos_nonpayment` / `rcat_nonpayment_dba` |
| Runtime logins | `rcat_nonpayment_auth`, `rcat_nonpayment_tenant` |
| Database volume | `rcat-pos-nonpayment-stage_postgres_data` |
| Networks | `rcat-pos-nonpayment-stage_app_private`, `rcat-pos-nonpayment-stage_database_private`; both internal; dedicated `rcat-pos-nonpayment-stage_customer_loopback` normal bridge only for Customer |
| Customer only | proposed loopback `127.0.0.1:11990`; PostgreSQL/API have no published ports |
| Independently reviewed checkout | `/opt/rcat-pos-nonpayment-stage/source` |
| Private future root configuration | `/etc/rcat-pos-nonpayment-stage/` (root 0700; `stage.env` and `db-password` root 0600) |

The port, paths, volume/network labels and available host resources are
**proposals**, not observations of RCAT IOT. Any collision or unknown ownership
must block; do not clean or replace existing resources. No public ingress,
DNS/Tunnel, firewall change, reverse proxy route, Google Workspace account or
SMTP credential is requested. The manifest's reserved invalid origin is not a
real deployment URL. Browser smoke and local readiness do not constitute
Google/merchant/payment acceptance.

The standalone manifest `infra/onprem/nonpayment/compose.json` is **not** an
override of `compose.portal.yaml`, `compose.staging.yaml` or Local Demo.
Payment QR/slip/finance approvals and development auth are literal false, with
no interpolation for those decisions. Google and email credentials are empty;
API, PostgreSQL and setup use internal Docker networks only. The existing
static Customer Nginx proxy alone also joins a dedicated normal bridge with
default host binding `127.0.0.1`: Docker cannot publish ports for a container
attached only to internal networks (no default gateway). The fixed published
port remains loopback only. This proxy can have outbound connectivity;
do not claim full Customer egress isolation. There are no external credentials,
and the Nginx upstream is the fixed internal API. Do not expose public ingress.
Database URLs have fixed isolated logins,
host and database. No backup/retention/prod configuration is read. API and
Customer images require exact GHCR digest subjects; PostgreSQL and setup images
also require digest pins. No build, image pull, scheduler, auto-retry, external
mount, Docker socket or shared pilot volume is part of this manifest.

## Future separate Host gate (not performed here)

1. Obtain distinct authorization for the isolated target/port, Host capacity,
   resource labels, protected path ownership, clean reviewed source and actual
   signed release identity. Refuse drift. Do not activate or install during
   source review. Do not change the existing pilot's flags or stop its services.
2. Establish independently verified exact four signed OCI subjects from the
   trusted owner-only or separately approved publisher, and verify pinned
   PostgreSQL/setup image provenance. Runtime uses only API/Customer; keep
   Merchant/Admin signed evidence for the release contract. Check signatures,
   repo/source/signer/protected policy and actual cached image IDs outside the
   config checker; the string format of a digest proves none of these.
3. Only a separately approved local-root operator may generate independent
   random 64-hex DBA, auth, tenant and pepper values, provision protected files,
   and invoke `onprem-nonpayment-stage.py config-check` from the dedicated
   checkout. The checker reads exact fixed protected paths, rejects duplicate,
   missing, unrecognized or malformed fields, distinct-secret violations and
   mutable/symlinked paths. It does **not** launch anything.
4. A future approved launcher must pin the exact reviewed standalone manifest,
   explicit project name and project directory, sole exact env file, clean
   environment/context and local daemon; verify the actual rendered config,
   root-owned inputs, volume/network/port and running container identity.
   Check actual loopback-only binding and direct/LAN exposure on the installed
   Docker engine, and any required Customer egress restrictions. The API,
   PostgreSQL and setup must not reach external networks. Port-map rendering
   alone does not verify observed host connectivity.
   It must serialize first-install setup with an exclusive dedicated target lock
   and reject inherited Compose overrides or any shared-resource collision.
   No arbitrary command/path input or general-purpose Docker capability.
   The source-only `validate_rendered_config` guard in the existing checker
   pins the exact reviewed standalone manifest by Git blob and SHA-256, parses
   the same strict private configuration format and admits only complete
   matching rendered JSON after narrow, typed normalization of known Compose
   defaults (networks, dependencies, secrets, bind/volume mounts and published
   ports). Unknown options or drift fail closed. The checked-in test uses
   synthetic hostile mutations and the existing offline Compose rendering
   test invokes this guard where Docker Compose is available. The function
   accepts bytes only from the future trusted local collector, not an issue
   or caller-supplied path; it prints no secrets, does not call Docker, and
   creates no admission receipt or authority. The only CLI action remains
   `config-check`. A launcher must still read/revalidate the actual root-
   protected immutable inputs, independently establish signed subjects/cache
   and exact source identity, serialize and consume a separately authorized
   one-use first-install intent, verify resources and actual connectivity, and
   refuse unsupported Compose output without relaxing the guard. In particular
   the reviewed short-form bind mounts have Compose's implicit host-path
   creation default, so their actual existing root-protected source bytes
   must be verified before execution. This source check is not a proof of
   Host Compose version compatibility, isolation or deployment.
5. A first-install-only opt-in `setup` container reuses the existing checksum
   migration runner. It refuses a nonfresh/unexpected database cluster and
   provisions only the two restricted logins plus a small synthetic catalog.
   The pinned `postgres:16-bookworm` setup image declares an inherited
   `VOLUME /var/lib/postgresql/data`; setup is only a remote PostgreSQL client.
   Its unused local data directory is explicitly covered by a small read-only
   tmpfs to prevent Docker from creating an anonymous persistent volume.
   Retain the one named PostgreSQL volume only; independently check actual
   setup mounts and absence of new anonymous volumes on the authorized Host.
   The database health check uses TCP loopback (the official image's temporary
   Unix-socket-only initialization server must not be treated as setup-ready).
   No real user/tenant data import, restore from the restricted pilot, receiver,
   payment, slip, Order, session, demo password login or destructive cleanup.
   Failure stops; no replay, erase, volume replacement or implicit recovery.
6. Independently verify actual DB identity and empty human/payment identity
   records, signed runtime IDs, isolation, disabled payment flags, local
   readiness and a small genuine low-risk synthetic smoke. Only then review
   a distinct root-trusted baseline acceptance for A01–A05. Do not substitute
   the previous #74 receipt, the existing restricted pilot's #81 operator
   logs or a health response for independent acceptance of this new target.

Runtime proof, protected root policy, independent Stage result, actual launcher,
publisher permission and eventual deployment remain separate gates.
