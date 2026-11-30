#!/usr/bin/env bash
# Future separately approved, first-install-only synthetic DB setup.
# No restore, deletion, live migration, payment or user provisioning.
set -euo pipefail
set +x
fail() { printf 'NONPAYMENT_BOOTSTRAP_DENIED: %s\n' "$1" >&2; exit 1; }

[[ "${PGHOST:-}" == postgres && "${PGPORT:-}" == 5432 && "${PGDATABASE:-}" == rcat_pos_nonpayment &&
   "${PGUSER:-}" == rcat_nonpayment_dba ]] ||
  fail 'unexpected database target'
[[ "${RCAT_NONPAYMENT_AUTH_PASSWORD:-}" =~ ^[0-9a-f]{64}$ &&
   "${RCAT_NONPAYMENT_TENANT_PASSWORD:-}" =~ ^[0-9a-f]{64}$ &&
   "$RCAT_NONPAYMENT_AUTH_PASSWORD" != "$RCAT_NONPAYMENT_TENANT_PASSWORD" ]] ||
  fail 'distinct generated credentials required'
PGPASSWORD="$(cat /run/secrets/nonpayment_dba)" || fail 'DB secret unavailable'
[[ "$PGPASSWORD" =~ ^[0-9a-f]{64}$ &&
   "$PGPASSWORD" != "$RCAT_NONPAYMENT_AUTH_PASSWORD" &&
   "$PGPASSWORD" != "$RCAT_NONPAYMENT_TENANT_PASSWORD" ]] ||
  fail 'independent DB secret required'
export PGPASSWORD

# Refuse anything other than the fresh dedicated cluster. An interrupted
# bootstrap remains blocked for operator inspection instead of auto-retrying.
probe="$(psql -X -At -v ON_ERROR_STOP=1 -c "
  SELECT current_database() || '|' || current_user || '|' ||
   ((SELECT count(*) FROM pg_database
     WHERE datname NOT IN ('template0','template1','postgres','rcat_pos_nonpayment')) +
    (SELECT count(*) FROM pg_namespace
     WHERE nspname NOT IN ('public','pg_catalog','information_schema')
       AND nspname !~ '^pg_') +
    (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public') +
    (SELECT count(*) FROM pg_roles
     WHERE rolname !~ '^pg_' AND rolname <> 'rcat_nonpayment_dba'))::text
" 2>/dev/null)" || fail 'cannot verify fresh synthetic cluster'
[[ "$probe" == 'rcat_pos_nonpayment|rcat_nonpayment_dba|0' ]] ||
  fail 'database is not the fresh dedicated cluster'

# Reuse the exact checksum-protected runner; do not hide or bypass drift.
bash /workspace/scripts/db/migrate.sh >/dev/null 2>&1 ||
  fail 'migration failed; stop for operator review'

# PostgreSQL formats credentials as literals; never interpolate SQL from a
# caller path or issue. Do not print SQL/driver output that might contain them.
psql -X -v ON_ERROR_STOP=1 --single-transaction -f - >/dev/null 2>&1 <<'SQL' ||
  fail 'synthetic initialization failed; stop for operator review'
\getenv auth_password RCAT_NONPAYMENT_AUTH_PASSWORD
\getenv tenant_password RCAT_NONPAYMENT_TENANT_PASSWORD
SELECT format('CREATE ROLE rcat_nonpayment_auth LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L', :'auth_password')
\gexec
GRANT rcat_auth TO rcat_nonpayment_auth;
SELECT format('CREATE ROLE rcat_nonpayment_tenant LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L', :'tenant_password')
\gexec
GRANT rcat_app TO rcat_nonpayment_tenant;

-- Identifiers are synthetic and deliberately different from Local Demo.
-- No users, credentials for human login, receiver, Orders, slips or media.
INSERT INTO rcat.tenants(id,slug,display_name) VALUES
 ('78000000-0000-4000-8000-000000000001','nonpayment-synthetic','Nonpayment Synthetic');
INSERT INTO rcat.stores(id,tenant_id,slug,display_name) VALUES
 ('78000000-0000-4000-8000-000000000002','78000000-0000-4000-8000-000000000001','synthetic-store','Synthetic Store');
INSERT INTO rcat.menu_categories(id,tenant_id,store_id,slug,name) VALUES
 ('78000000-0000-4000-8000-000000000003','78000000-0000-4000-8000-000000000001','78000000-0000-4000-8000-000000000002','synthetic-menu','Synthetic Menu');
INSERT INTO rcat.menu_products(tenant_id,store_id,category_id,name,price_satang) VALUES
 ('78000000-0000-4000-8000-000000000001','78000000-0000-4000-8000-000000000002','78000000-0000-4000-8000-000000000003','Synthetic Item',100);
SQL

printf 'NONPAYMENT_BOOTSTRAP=PASS (synthetic schema and restricted logins only)\n'
