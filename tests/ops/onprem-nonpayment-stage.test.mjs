import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

const root = fileURLToPath(new URL("../../", import.meta.url));
const manifestPath = join(root, "infra/onprem/nonpayment/compose.json");
const bootstrap = join(dirname(manifestPath), "bootstrap.sh");
const checker = join(root, "scripts/ops/onprem-nonpayment-stage.py");
const cfg = JSON.parse(readFileSync(manifestPath, "utf8"));
const project = "rcat-pos-nonpayment-stage";
const flags = [
  "RCAT_POS_PAYMENT_QR_RELEASE_APPROVED",
  "RCAT_POS_PAYMENT_SLIP_RELEASE_APPROVED",
  "RCAT_POS_PAYMENT_FINANCE_RELEASE_APPROVED",
];
const digests = ["API", "CUSTOMER", "POSTGRES", "SETUP"].map((name) => "RCAT_NONPAYMENT_" + name + "_DIGEST");
const secrets = ["AUTH_PASSWORD", "TENANT_PASSWORD", "PEPPER"].map((name) => "RCAT_NONPAYMENT_" + name);
const values = Object.fromEntries([
  ...digests.map((key, i) => [key, "sha256:" + String(i + 1).repeat(64)]),
  ...secrets.map((key, i) => [key, String(i + 5).repeat(64)]),
]);
const good = Object.entries(values).map(([key, value]) => key + "=" + value).join("\n") + "\n";
const dbSecret = "8".repeat(64) + "\n";

test("nonpayment staging is distinct, fixed, local, and payment-disabled", () => {
  assert.equal(cfg.name, project);
  const { postgres, api, customer, setup } = cfg.services;
  assert.deepEqual(Object.keys(cfg.services).sort(), ["api", "customer", "postgres", "setup"]);
  assert.deepEqual(Object.keys(cfg.volumes), ["nonpayment_postgres_data"]);
  assert.deepEqual(cfg.volumes.nonpayment_postgres_data, { name: project + "_postgres_data" });
  assert.deepEqual(postgres.volumes, ["nonpayment_postgres_data:/var/lib/postgresql/data"]);
  assert.deepEqual(postgres.networks, ["database_private"]);
  assert.deepEqual(customer.networks, ["app_private", "customer_loopback"]);
  assert.deepEqual(api.networks, ["app_private", "database_private"]);
  assert.deepEqual(setup.networks, ["database_private"]);
  for (const name of ["app_private", "database_private"]) {
    assert.deepEqual(cfg.networks[name], { name: project + "_" + name, internal: true });
  }
  // A container solely on internal networks has no default gateway for
  // publishing. Keep the existing Customer proxy alone on a loopback-default
  // bridge; PostgreSQL, setup and API must never join that bridge.
  assert.deepEqual(Object.keys(cfg.networks).sort(), ["app_private", "customer_loopback", "database_private"]);
  assert.deepEqual(cfg.networks.customer_loopback, {
    name: project + "_customer_loopback", driver: "bridge", internal: false,
    driver_opts: { "com.docker.network.bridge.host_binding_ipv4": "127.0.0.1" },
  });
  assert.deepEqual(postgres.healthcheck.test, ["CMD", "pg_isready", "-h", "127.0.0.1", "-p", "5432", "-U", "rcat_nonpayment_dba", "-d", "rcat_pos_nonpayment"]);
  assert.deepEqual(customer.ports, ["127.0.0.1:11990:8080"]);
  for (const [name, service] of Object.entries(cfg.services)) {
    if (name !== "customer") assert.equal(service.ports, undefined);
    assert.equal(service.build, undefined);
    assert.equal(service.env_file, undefined);
    assert.equal(service.privileged, undefined);
    assert.equal(service.network_mode, undefined);
    assert.equal(service.container_name, undefined);
    assert.equal(service.pull_policy, "never");
    assert.equal(service.restart, "no");
    assert.match(service.image, /@\$\{RCAT_NONPAYMENT_[A-Z]+_DIGEST:\?[^}]+\}$/);
  }
  for (const flag of flags) assert.equal(api.environment[flag], "false");
  assert.equal(api.environment.ENABLE_DEVELOPMENT_AUTH, "false");
  assert.equal(api.environment.NODE_ENV, "production");
  for (const key of [
    "GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "GOOGLE_OAUTH_REDIRECT_URI",
    "MAIL_PROVIDER", "MAIL_FROM_EMAIL", "RESEND_API_KEY", "EMAIL_ACTION_BASE_URL",
  ]) assert.equal(api.environment[key], "");
  assert.equal(api.environment.AUTH_ALLOWED_ORIGINS, "https://pos-nonpayment.invalid");
  assert.equal(api.environment.CORS_ORIGINS, "https://pos-nonpayment.invalid");
  assert.equal(postgres.environment.POSTGRES_DB, "rcat_pos_nonpayment");
  assert.equal(postgres.environment.POSTGRES_USER, "rcat_nonpayment_dba");
  assert.match(api.environment.AUTH_DATABASE_URL, /^postgresql:\/\/rcat_nonpayment_auth:\$\{RCAT_NONPAYMENT_AUTH_PASSWORD:\?[^}]+\}@postgres:5432\/rcat_pos_nonpayment$/);
  assert.match(api.environment.TENANT_DATABASE_URL, /^postgresql:\/\/rcat_nonpayment_tenant:\$\{RCAT_NONPAYMENT_TENANT_PASSWORD:\?[^}]+\}@postgres:5432\/rcat_pos_nonpayment$/);
  assert.deepEqual(cfg.secrets, { nonpayment_dba: { file: "/etc/" + project + "/db-password" } });
  assert.deepEqual(setup.profiles, ["setup"]);
  // The pinned upstream setup image declares VOLUME at its unused local PGDATA.
  // Explicit tmpfs prevents Docker from creating an anonymous persistent volume.
  assert.deepEqual(setup.tmpfs, ["/tmp:rw,noexec,nosuid,size=16m",
    "/var/lib/postgresql/data:ro,noexec,nosuid,nodev,size=1m"]);
  assert.equal(setup.environment.PGPORT, "5432");
  assert.equal(setup.environment.PGDATABASE, "rcat_pos_nonpayment");
  assert.equal(setup.environment.PGUSER, "rcat_nonpayment_dba");
  for (const mount of setup.volumes) assert.match(mount, /^\/opt\/rcat-pos-nonpayment-stage\/source\/[^:]+:\/workspace\/[^:]+:ro$/);
  assert.equal(api.volumes, undefined);
  assert.equal(customer.volumes, undefined);
});

test("bootstrap refuses a non-isolated database target before any SQL", () => {
  const syntax = spawnSync("bash", ["-n", bootstrap], { encoding: "utf8" });
  assert.equal(syntax.status, 0);
  const result = spawnSync("bash", [bootstrap], {
    env: { PATH: process.env.PATH, PGHOST: "postgres", PGPORT: "5432", PGDATABASE: "rcat_pos_staging", PGUSER: "rcat_nonpayment_dba" },
    encoding: "utf8",
  });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /NONPAYMENT_BOOTSTRAP_DENIED: unexpected database target/);
  assert.equal(result.stdout, "");
  const missing = spawnSync("bash", [bootstrap], {
    env: { PATH: process.env.PATH, PGHOST: "postgres", PGPORT: "5432", PGDATABASE: "rcat_pos_nonpayment", PGUSER: "rcat_nonpayment_dba" },
    encoding: "utf8",
  });
  assert.equal(missing.status, 1);
  assert.match(missing.stderr, /distinct generated credentials required/);
});

const pythonProbe = `
import json, runpy, sys
scope = runpy.run_path(sys.argv[1])
raw, secret = json.load(sys.stdin)
try:
    scope["parse_config"](raw.encode("utf8"), secret.encode("utf8"))
except scope["Refused"]:
    print("REFUSED")
else:
    print("ACCEPTED")
`;
function parse(raw, secret = dbSecret) {
  const result = spawnSync("python3", ["-c", pythonProbe, checker], {
    input: JSON.stringify([raw, secret]), encoding: "utf8",
  });
  assert.equal(result.status, 0, "strict parser returned unexpected result");
  assert.equal(result.stderr, "", "strict parser exposed unexpected output");
  return result.stdout.trim();
}

test("protected config accepts only complete disjoint digest pins and independent generated secrets", () => {
  assert.equal(parse("# synthetic test values\n" + good), "ACCEPTED");
  const cases = [
    [good + flags[0] + "=true\n"],
    [good + "COMPOSE_PROJECT_NAME=rcat-pos-staging\n"],
    [good + "RCAT_NONPAYMENT_API_DIGEST=" + values[digests[0]] + "\n"],
    [good.replace(digests[0] + "=" + values[digests[0]] + "\n", "")],
    [good.replace(values[digests[0]], "latest")],
    [good.replace(values[digests[0]], values[digests[1]])],
    [good.replace(values[secrets[0]], values[secrets[1]])],
    [good.replace(values[secrets[0]], "$(echo unsafe)")],
    [good.replace(values[secrets[0]], "user:password")],
    [good.replace("\n", "\r\n")],
    [good + "\u0000"],
    [good + "export " + secrets[0] + "=x\n"],
    [good, values[secrets[2]]],
    [good, ""],
    ["", dbSecret],
  ];
  for (const [raw, secret] of cases) assert.equal(parse(raw, secret), "REFUSED");
});

test("checker does not expose a deployment or arbitrary target action", () => {
  const result = spawnSync("python3", [checker, "deploy"], { encoding: "utf8" });
  assert.equal(result.status, 1);
  assert.equal(result.stdout, "");
  assert.match(result.stderr, /NONPAYMENT_CONFIG_BLOCKED/);
  assert.equal((result.stderr + result.stdout).includes(values[secrets[0]]), false);
});

// An inert guard consumes bytes only, never caller paths, shell commands,
// receipts, asserted trust booleans, Docker actions or authorization.
const renderProbe = `
import json, runpy, sys
scope = runpy.run_path(sys.argv[1])
manifest, raw, secret, rendered = json.load(sys.stdin)
try:
    scope["validate_rendered_config"](manifest.encode("utf8"), raw.encode("utf8"),
        secret.encode("utf8"), rendered.encode("utf8"))
except scope["Refused"]:
    print("REFUSED")
else:
    print("ACCEPTED")
`;
const manifestRaw = readFileSync(manifestPath, "utf8");
function admitRendered(rendered, manifest = manifestRaw, raw = good) {
  const result = spawnSync("python3", ["-c", renderProbe, checker], {
    input: JSON.stringify([manifest, raw, dbSecret, rendered]),
    encoding: "utf8",
  });
  assert.equal(result.status, 0, "guard returned unexpected result");
  assert.equal(result.stderr, "", "guard emitted unsafe/unexpected output");
  assert.match(result.stdout, /^(ACCEPTED|REFUSED)\n$/);
  return result.stdout.trim();
}

function syntheticComposeRendered() {
  const expected = JSON.parse(manifestRaw.replace(/\$\{([A-Z0-9_]+):\?[^}]+\}/g,
    (_, key) => values[key]));
  for (const service of Object.values(expected.services)) {
    service.networks = Object.fromEntries(service.networks.map((n) => [n, null]));
    if (service.depends_on) {
      for (const dep of Object.values(service.depends_on)) dep.required = true;
    }
    if (service.secrets) {
      service.secrets = service.secrets.map((source) => ({ source }));
    }
    if (service.volumes) service.volumes = service.volumes.map((mount) => {
      const [source, target, mode] = mount.split(":");
      return mode === "ro"
        ? { type: "bind", source, target, read_only: true, bind: { create_host_path: true } }
        : { type: "volume", source, target, volume: {} };
    });
    if (service.ports) {
      service.ports = service.ports.map((p) => {
        const [host_ip, published, target] = p.split(":");
        return { mode: "ingress", host_ip, published, target: Number(target), protocol: "tcp" };
      });
    }
  }
  return expected;
}

// CI-only troubleshooting of the synthetic Compose fixture. Compare schema
// shape and equality, never emit the rendered document or any scalar values.
function renderShapeDelta(expected, observed) {
  const type = (v) => v === null ? "null" : Array.isArray(v) ? "array" : typeof v;
  const changes = [];
  const knownDefaults = new Set([
    "external", "driver", "driver_opts", "internal", "restart", "required",
    "target", "source", "read_only", "volume", "bind", "create_host_path",
    "propagation", "mode", "protocol", "published", "host_ip", "name",
    "ipv4_address", "ipv6_address", "ipam", "enable_ipv4", "enable_ipv6",
    "network_mode", "attachable", "labels", "configs", "tmpfs", "size",
    "nocopy", "selinux", "condition", "disabled", "start_period",
    "start_interval", "version", "consistency", "command", "entrypoint",
  ]);
  function walk(a, b, path, depth = 0) {
    if (changes.length >= 60 || depth > 12) return;
    if (type(a) !== type(b)) {
      changes.push(path + ": expected " + type(a) + ", got " + type(b));
      return;
    }
    if (Array.isArray(a)) {
      if (a.length !== b.length) changes.push(path + ": array lengths differ");
      for (let i = 0; i < Math.min(a.length, b.length); i++) {
        walk(a[i], b[i], path + "[" + i + "]", depth + 1);
      }
    } else if (type(a) === "object") {
      for (const key of Object.keys(a)) {
        if (!Object.hasOwn(b, key)) changes.push(path + "." + key + ": missing");
        else walk(a[key], b[key], path + "." + key, depth + 1);
      }
      for (const key of Object.keys(b)) {
        if (!Object.hasOwn(a, key)) {
          changes.push(path + "." + (knownDefaults.has(key) ? key : "<unexpected-key>") +
            ": additional " + type(b[key]));
        }
      }
    } else if (!Object.is(a, b)) {
      changes.push(path + ": " + type(a) + " differs");
    }
  }
  walk(expected, observed, "$");
  return changes.slice(0, 60);
}

test("rendered admission guard accepts exact manifest + normalized Compose only", () => {
  const rendered = JSON.stringify(syntheticComposeRendered());
  assert.equal(admitRendered(rendered), "ACCEPTED");
  // Actual CI Compose 5.1.3 / compose-go v2.10.2 JSON defaults.
  // Explicit null command/entrypoint inherits the image; no overrides.
  const current = syntheticComposeRendered();
  for (const service of Object.values(current.services)) {
    if (!Object.hasOwn(service, "command")) service.command = null;
    if (!Object.hasOwn(service, "entrypoint")) service.entrypoint = null;
    for (const secret of service.secrets ?? []) secret.target = "/run/secrets/nonpayment_dba";
    for (const mount of service.volumes ?? []) {
      if (mount.type === "bind") mount.bind = {};
    }
  }
  for (const network of Object.values(current.networks)) network.ipam = {};
  delete current.networks.customer_loopback.internal;
  current.secrets.nonpayment_dba.name = "rcat-pos-nonpayment-stage_nonpayment_dba";
  assert.equal(admitRendered(JSON.stringify(current)), "ACCEPTED");
  assert.equal(admitRendered(rendered, manifestRaw + "\n"), "REFUSED");
  assert.equal(admitRendered(rendered, manifestRaw, good + "COMPOSE_FILE=/unsafe\n"), "REFUSED");
  assert.equal(admitRendered(rendered.replace('"name":', '"name":"other","name":')), "REFUSED");
  assert.equal(admitRendered(rendered.replace('"name":', '"unexpected":NaN,"name":')), "REFUSED");
});

function assertFixedEnvironment(rendered) {
  assert.equal(Object.hasOwn(rendered.services.customer, "environment"), false);
  const evidence = Object.fromEntries(
    Object.keys(rendered.services).map((name) => [name + "-config.json",
      JSON.stringify({ config: {
        Env: ["IMAGE_DEFAULT=keep", "NODE_ENV=image-default"],
        Entrypoint: ["/image-entrypoint"], Cmd: ["serve"],
        User: "1001", WorkingDir: "/app",
      } })]),
  );
  const probe = `
import json, runpy, sys
scope = runpy.run_path(sys.argv[1])
rendered, evidence = json.load(sys.stdin)
print(json.dumps(scope["fixed_environment"](json.dumps(rendered).encode(),
    {name: value.encode() for name, value in evidence.items()})))
`;
  const result = spawnSync("python3", ["-c", probe,
    join(root, "scripts/ops/onprem-nonpayment-first-install.py")], {
    input: JSON.stringify([rendered, evidence]), encoding: "utf8",
  });
  assert.equal(result.status, 0);
  assert.equal(result.stderr, "");
  const effective = JSON.parse(result.stdout);
  assert.deepEqual(effective.customer, {
    env: { IMAGE_DEFAULT: "keep", NODE_ENV: "image-default" },
    entrypoint: ["/image-entrypoint"], cmd: ["serve"], user: "1001", working_dir: "/app",
  });
  assert.deepEqual(effective.api.env, {
    IMAGE_DEFAULT: "keep", ...rendered.services.api.environment,
  });
  assert.deepEqual(effective.setup.entrypoint, rendered.services.setup.entrypoint);
  assert.equal(effective.setup.cmd, null);
}

test("first-install effective environment inherits image defaults without admitting extra Customer overrides", () => {
  const rendered = syntheticComposeRendered();
  assert.equal(admitRendered(JSON.stringify(rendered)), "ACCEPTED");
  assertFixedEnvironment(rendered);

  rendered.services.customer.environment = { NODE_ENV: "unreviewed" };
  assert.equal(admitRendered(JSON.stringify(rendered)), "REFUSED");
});

test("rendered admission rejects all changed target/runtime/privilege and secret paths", () => {
  const cases = [
    (r) => { r.name = "rcat-pos-staging"; },
    (r) => { r.services.api.image = "rcat-pos-api:latest"; },
    (r) => { r.services.api.environment[flags[0]] = "true"; },
    (r) => { r.services.api.environment.GOOGLE_OAUTH_CLIENT_SECRET = "unexpected"; },
    (r) => { r.services.api.environment.AUTH_DATABASE_URL = "postgresql://other"; },
    (r) => { r.services.api.privileged = true; },
    (r) => { r.services.api.read_only = false; },
    (r) => { r.services.api.networks.customer_loopback = null; },
    (r) => { r.services.api.networks.app_private = { aliases: ["other"] }; },
    (r) => { r.services.api.command = ["sh"]; },
    (r) => { r.services.api.command = []; },
    (r) => { r.services.api.entrypoint = ""; },
    (r) => { r.services.setup.entrypoint = ["other"]; },
    (r) => { r.services.setup.entrypoint = null; },
    (r) => { delete r.services.setup.entrypoint; },
    (r) => { r.services.setup.tmpfs.pop(); },
    (r) => { r.services.setup.tmpfs[1] = "/var/lib/postgresql/data:rw,size=1m"; },
    (r) => { r.services.setup.tmpfs[1] = "/var/lib/postgresql/other:ro,noexec,nosuid,nodev,size=1m"; },
    (r) => { r.services.setup.volumes[0].source = "/"; },
    (r) => { r.services.setup.volumes[0].read_only = false; },
    (r) => { r.services.setup.volumes[0].bind = { create_host_path: 1 }; },
    (r) => { r.services.setup.volumes[0].bind = { create_host_path: false }; },
    (r) => { r.services.setup.volumes[0].bind = { propagation: "rshared" }; },
    (r) => { r.services.setup.secrets[0].source = "other"; },
    (r) => { r.services.setup.secrets[0].target = "/run/secrets/other"; },
    (r) => { r.services.customer.ports[0].host_ip = "0.0.0.0"; },
    (r) => { r.services.customer.ports[0].published = "11991"; },
    (r) => { r.services.customer.ports[0].protocol = "udp"; },
    (r) => { r.services.customer.depends_on.api.required = false; },
    (r) => { r.services.postgres.volumes[0].source = "other"; },
    (r) => { r.services.postgres.volumes[0].read_only = true; },
    (r) => { r.networks.database_private.internal = false; },
    (r) => { delete r.networks.database_private.internal; },
    (r) => { r.networks.customer_loopback.internal = true; },
    (r) => { r.networks.database_private.ipam = { config: [{ subnet: "192.0.2.0/24" }] }; },
    (r) => { r.networks.customer_loopback.driver_opts["com.docker.network.bridge.host_binding_ipv4"] = "0.0.0.0"; },
    (r) => { r.networks.app_private.external = true; },
    (r) => { r.volumes.nonpayment_postgres_data.name = "rcat-pos-staging_postgres_data"; },
    (r) => { r.secrets.nonpayment_dba.file = "/etc/rcat-staging/secret"; },
    (r) => { r.secrets.nonpayment_dba.name = "rcat-pos-staging_nonpayment_dba"; },
    (r) => { r.services.extra = { image: "unexpected" }; },
    (r) => { delete r.services.setup; },
    (r) => { r.services = []; },
  ];
  for (const mutate of cases) {
    const rendered = syntheticComposeRendered();
    mutate(rendered);
    assert.equal(admitRendered(JSON.stringify(rendered)), "REFUSED");
  }
});

const docker = spawnSync("docker", ["compose", "version"], { encoding: "utf8" });
test("Docker Compose resolves the pinned isolated configuration without payment overrides", {
  skip: docker.status !== 0 && !process.env.CI ? "Docker Compose CLI unavailable; no runtime claimed" : false,
}, () => {
  assert.equal(docker.status, 0, "Docker Compose CLI required for CI rendered-admission check");
  const temp = mkdtempSync(join(tmpdir(), "pos-nonpayment-config-"));
  try {
    const envFile = join(temp, "stage.env");
    writeFileSync(envFile, good, { mode: 0o600 });
    const result = spawnSync("docker", ["compose", "--profile", "setup", "--env-file", envFile, "-p", project, "-f", manifestPath, "config", "--format", "json"], {
      env: {
        PATH: process.env.PATH, HOME: temp,
        ...Object.fromEntries(flags.map((flag) => [flag, "true"])),
      },
      encoding: "utf8",
    });
    assert.equal(result.status, 0, "offline Compose config did not resolve");
    const admitted = admitRendered(result.stdout);
    if (admitted !== "ACCEPTED") {
      // The test uses fake data; still log only known schema paths and types.
      // No stdout/stderr from the Compose subprocess is ever shown.
      const delta = renderShapeDelta(syntheticComposeRendered(), JSON.parse(result.stdout));
      console.error("Synthetic Compose shape delta (no scalar values): " + JSON.stringify(delta));
    }
    assert.equal(admitted, "ACCEPTED", "rendered configuration violated the exact source guard");
    const rendered = JSON.parse(result.stdout);
    assertFixedEnvironment(rendered);
    assert.equal(rendered.name, project);
    for (const flag of flags) assert.equal(rendered.services.api.environment[flag], "false");
    assert.equal(rendered.services.api.image, "ghcr.io/yiwssx/rcat-pos-system-api@" + values[digests[0]]);
    assert.equal(rendered.services.customer.ports.length, 1);
    assert.equal(rendered.services.customer.ports[0].host_ip, "127.0.0.1");
    assert.equal(String(rendered.services.customer.ports[0].published), "11990");
    assert.deepEqual(rendered.services.setup.tmpfs, cfg.services.setup.tmpfs);
    assert.equal(rendered.services.api.ports, undefined);
    assert.equal(rendered.services.postgres.ports, undefined);
    for (const name of ["database_private", "app_private"]) assert.equal(rendered.networks[name].internal, true);
    assert.equal(Boolean(rendered.networks.customer_loopback.internal), false);
    assert.equal(rendered.networks.customer_loopback.driver_opts["com.docker.network.bridge.host_binding_ipv4"], "127.0.0.1");
    for (const [name, service] of Object.entries(rendered.services)) {
      assert.equal(Object.hasOwn(service.networks, "customer_loopback"), name === "customer");
    }
  } finally {
    rmSync(temp, { recursive: true, force: true });
  }
});

test("one-time nonpayment provisioning and launch fail closed (synthetic, no Host action)", () => {
  const result = spawnSync("python3", [join(root, "tests/ops/onprem-nonpayment-first-install.test.py")], {
    encoding: "utf8",
  });
  assert.equal(result.status, 0, result.stderr);
});
