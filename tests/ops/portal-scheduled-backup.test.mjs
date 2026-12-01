import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(fileURLToPath(new URL("../../", import.meta.url)));
const runner = root + "/scripts/ops/portal-scheduled-backup.py";
const installer = root + "/scripts/ops/install-portal-backup.sh";

const mock = String.raw`#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path
p=Path(__file__).resolve().parent
a=sys.argv[1:]; name=Path(sys.argv[0]).name
mode=(p/'mode').read_text().strip()
with (p/'trace').open('a') as f: f.write(json.dumps([name,*a])+'\n')
assert 'RESTIC_PASSWORD' not in os.environ
assert 'GOOGLE_OAUTH_CLIENT_SECRET' not in os.environ
assert 'AUTH_DATABASE_URL' not in os.environ
assert 'DOCKER_HOST' not in os.environ
if name=='rclone':
    if a[0]=='about':
        assert a==['about','rcat-pos-backup:','--json']
        if mode=='quota-api-fail': sys.exit(1)
        quota=({'free':10} if mode=='quota' else {'free':None} if mode=='quota-null'
            else {'total':2**33} if mode=='quota-incomplete' else {} if mode.startswith('unknown') else {'free':2**33})
        print(json.dumps(quota))
    elif a[0]=='size':
        assert a==['size','rcat-pos-backup:existing','--json','--fast-list']
        if mode=='unknown-size-fail': sys.exit(1)
        size=(300*1024*1024 if mode=='unknown-budget' or
            (mode=='unknown-budget-post' and (p/('c'*64)).exists()) else 2*1024*1024)
        print(json.dumps({'count':100,'bytes':size,'sizeless':1 if mode=='unknown-sizeless' else 0}))
    else: sys.exit(2)
elif name=='docker':
    assert a.pop(0)=='--host=unix:///var/run/docker.sock'
    if a[0]=='ps':
        print('a'*64)
    elif a[0]=='inspect':
        d=(p/'root').read_text()
        print(json.dumps({'com.docker.compose.project.working_dir':d,
            'com.docker.compose.project.config_files':d+('/compose.staging.yaml' if mode=='wrong-project' else '/compose.portal.yaml'),
            'com.docker.compose.project':'rcat-pos-staging','com.docker.compose.service':'postgres'}))
    elif a[0]=='exec':
        if 'pg_restore' in a:
            assert a[-1]=='--file=/dev/null' and '-d' not in a
            data=sys.stdin.buffer.read()
            sys.exit(1 if mode=='parse-fail' or not data.startswith(b'PGDMP') else 0)
        if 'postgres --version' in a[-1]: print('postgres (PostgreSQL) 16.9')
        elif 'pg_dumpall' in a[-1]:
            assert '--no-role-passwords' in a[-1]
            sys.stdout.write('CREATE ROLE fixture;\n')
        elif 'pg_dump' in a[-1]:
            sys.stdout.buffer.write(b'PGDMPsynthetic')
            if mode in ('dump-fail','unknown-upload-fail'): sys.exit(1)
        else: sys.exit(2)
    else: sys.exit(2)
elif name=='restic':
    assert os.environ['RESTIC_REPOSITORY']=='rclone:rcat-pos-backup:existing'
    if a[0]=='snapshots': print(json.dumps([{'id':'b'*64}]))
    elif a[0]=='backup':
        assert '--stdin-from-command' in a
        assert '--stdin' not in a
        filename=a[a.index('--stdin-filename')+1]
        result=subprocess.run(a[a.index('--')+1:],capture_output=True)
        if result.returncode: sys.exit(1)
        sid=('b' if filename.endswith('.sql') else 'c')*64
        (p/sid).write_bytes(result.stdout)
        print(json.dumps({'message_type':'summary','snapshot_id':sid,'total_bytes_processed':len(result.stdout)}))
    elif a[0]=='dump':
        if mode in ('readback-fail','unknown-readback-fail'): sys.exit(1)
        sys.stdout.buffer.write((p/a[1]).read_bytes())
    else: sys.exit(2)
`;

function fixture() {
  const dir = mkdtempSync(resolve(tmpdir(), "rcat-scheduled-backup-"));
  const portal = resolve(dir, "portal");
  const secrets = resolve(portal, ".secrets/drive-backup");
  const state = resolve(dir, "state");
  const approval = resolve(dir, "approved");
  const bin = resolve(dir, "bin");
  mkdirSync(secrets, { recursive: true });
  mkdirSync(bin);
  for (const program of ["docker", "restic", "rclone"])
    writeFileSync(resolve(bin, program), mock, { mode: 0o700 });
  writeFileSync(resolve(bin, "root"), portal);
  writeFileSync(resolve(bin, "mode"), "ok");
  writeFileSync(resolve(bin, "trace"), "");
  for (const name of ["restic.password", "rclone.conf"])
    writeFileSync(resolve(secrets, name), "synthetic", { mode: 0o600 });
  const cfg = [
    "RCAT_POS_ENVIRONMENT=staging",
    "RCAT_POS_PAYMENT_QR_RELEASE_APPROVED=true",
    "RCAT_POS_PAYMENT_SLIP_RELEASE_APPROVED=true",
    "RESTIC_REPOSITORY=rclone:rcat-pos-backup:existing",
    "RESTIC_PASSWORD_FILE=" + resolve(secrets, "restic.password"),
    "RCLONE_CONFIG=" + resolve(secrets, "rclone.conf"),
    "GOOGLE_OAUTH_CLIENT_SECRET=synthetic",
    "AUTH_DATABASE_URL=synthetic",
  ].join("\n") + "\n";
  const envfile = resolve(portal, ".env.portal");
  writeFileSync(envfile, cfg, { mode: 0o600 });
  writeFileSync(approval, "rcat-pos-portal-online-backup-v1\n", { mode: 0o600 });
  function run(action = "backup", apply = true) {
    return spawnSync("python3", [runner, action, ...(apply ? ["--apply"] : []),
      "--portal-root", portal, "--state-dir", state, "--approval-file", approval,
      "--rollout-lock", resolve(dir, "rollout.lock")],
    { encoding: "utf8", timeout: 15000, env: { ...process.env, PATH: bin + ":" + process.env.PATH,
      RESTIC_PASSWORD: "synthetic-inherited", GOOGLE_OAUTH_CLIENT_SECRET: "synthetic-inherited",
      AUTH_DATABASE_URL: "synthetic-inherited", DOCKER_HOST: "synthetic-inherited" } });
  }
  return { dir, state, approval, envfile, cfg, run,
    mode: (value) => writeFileSync(resolve(bin, "mode"), value),
    trace: () => readFileSync(resolve(bin, "trace"), "utf8"),
    receipt: () => readFileSync(resolve(state, "last-success.json"), "utf8") };
}

test("online portal backup uses existing restricted pilot configuration, captures paired encrypted snapshots and verifies full readback", () => {
  const f = fixture();
  try {
    assert.equal(f.run("backup", false).status, 1);
    assert.equal(f.trace(), "");
    assert.equal(f.run("check", false).status, 0);
    assert.doesNotMatch(f.trace(), /"backup",|pg_dump/);
    const result = f.run();
    assert.equal(result.status, 0, result.stderr);
    assert.match(result.stdout, /RCAT_POS_PORTAL_BACKUP=PASS/);
    const receipt = JSON.parse(f.receipt());
    assert.equal(receipt.readbackVerified, true);
    assert.equal(receipt.isolatedRestoreRepeated, false);
    assert.notEqual(receipt.databaseSnapshot, receipt.rolesSnapshot);
    assert.match(f.trace(), /--stdin-from-command/);
    assert.match(f.trace(), /--no-role-passwords/);
    assert.match(f.trace(), /--file=\/dev\/null/);
    assert.doesNotMatch(f.trace(), /"(stop|start|up|run|rm|forget|prune|init|unlock|restore)"/);
    assert.equal(readFileSync(f.envfile, "utf8"), f.cfg);
  } finally { rmSync(f.dir, { recursive: true, force: true }); }
});

test("failed producer or readback never replaces last successful receipt", () => {
  const f = fixture();
  try {
    assert.equal(f.run().status, 0);
    const receipt = f.receipt();
    for (const mode of ["dump-fail", "readback-fail", "parse-fail", "quota", "wrong-project"]) {
      f.mode(mode);
      const result = f.run();
      assert.notEqual(result.status, 0, mode);
      assert.doesNotMatch(result.stdout, /RCAT_POS_PORTAL_BACKUP=PASS/);
      assert.equal(f.receipt(), receipt, mode);
    }
  } finally { rmSync(f.dir, { recursive: true, force: true }); }
});

test("unreported Drive quota uses measured selected repository, not invented free capacity", () => {
  const f = fixture();
  try {
    f.mode("unknown");
    const check = f.run("check", false);
    assert.equal(check.status, 0, check.stderr);
    assert.match(check.stdout, /DRIVE_CAPACITY=UNREPORTED REPOSITORY_BYTES=2097152 REPOSITORY_BUDGET_BYTES=536870912/);
    assert.doesNotMatch(check.stdout, /DRIVE_CAPACITY=PASS|FREE_BYTES=/);
    assert.doesNotMatch(f.trace(), /"backup",|pg_dump/);
    const result = f.run();
    assert.equal(result.status, 0, result.stderr);
    assert.match(result.stdout, /RCAT_POS_PORTAL_BACKUP=PASS/);
    assert.equal(JSON.parse(f.receipt()).readbackVerified, true);
    assert.equal(f.trace().trim().split("\n").map(JSON.parse)
      .filter(([tool, action, target]) => tool === "rclone" && action === "size" && target === "rcat-pos-backup:existing").length, 3);
  } finally { rmSync(f.dir, { recursive: true, force: true }); }
});

test("unknown or malformed quota fails closed when budget, write or readback checks fail", () => {
  for (const mode of ["quota", "quota-null", "quota-incomplete", "quota-api-fail", "unknown-budget", "unknown-size-fail", "unknown-sizeless", "unknown-upload-fail", "unknown-readback-fail", "unknown-budget-post"]) {
    const f = fixture();
    try {
      f.mode(mode);
      const result = f.run();
      assert.notEqual(result.status, 0, mode);
      assert.doesNotMatch(result.stdout, /RCAT_POS_PORTAL_BACKUP=PASS/);
      if (!['unknown-upload-fail','unknown-readback-fail','unknown-budget-post'].includes(mode))
        assert.doesNotMatch(f.trace(), /"backup",|pg_dump/);
      if (mode === 'unknown-budget-post')
        assert.equal(JSON.parse(f.receipt()).readbackVerified, true);
      else
        assert.throws(() => f.receipt(), /ENOENT/);
      if (mode.startsWith('quota')) assert.doesNotMatch(f.trace(), /"size",/);
      assert.doesNotMatch(f.trace(), /"(forget|prune|init|unlock|rm)"/);
    } finally { rmSync(f.dir, { recursive: true, force: true }); }
  }
});

test("backup approval is protected; remote and source identity cannot drift", () => {
  const f = fixture();
  try {
    chmodSync(f.approval, 0o644);
    assert.notEqual(f.run().status, 0);
    assert.equal(f.trace(), "");
    chmodSync(f.approval, 0o600);
    writeFileSync(f.envfile, f.cfg.replace("rclone:rcat-pos-backup:existing", "rclone:other:unexpected"));
    assert.notEqual(f.run().status, 0);
    assert.equal(f.trace(), "");
    writeFileSync(f.envfile, f.cfg.replace("RCAT_POS_ENVIRONMENT=staging", "RCAT_POS_ENVIRONMENT=production"));
    assert.notEqual(f.run().status, 0);
    assert.equal(f.trace(), "");
  } finally { rmSync(f.dir, { recursive: true, force: true }); }
});

test("operator install and timer templates are explicit, additive, Bangkok twice daily", () => {
  const syntax = spawnSync("bash", ["-n", installer], { encoding: "utf8" });
  assert.equal(syntax.status, 0, syntax.stderr);
  const denied = spawnSync("bash", [installer], { encoding: "utf8" });
  assert.notEqual(denied.status, 0);
  const script = readFileSync(installer, "utf8");
  assert.match(script, /existing POS backup timer/);
  assert.match(script, /potential existing POS cron backup/);
  assert.ok(script.indexOf('systemctl start "$NAME.service"') < script.indexOf('systemctl enable --now "$NAME.timer"'));
  const timer = readFileSync(root + "/infra/onprem/systemd/rcat-pos-portal-backup.timer.example", "utf8");
  assert.match(timer, /OnCalendar=\*-\*-\* 00:00:00 Asia\/Bangkok/);
  assert.match(timer, /OnCalendar=\*-\*-\* 12:00:00 Asia\/Bangkok/);
  const service = readFileSync(root + "/infra/onprem/systemd/rcat-pos-portal-backup.service.example", "utf8");
  assert.match(service, /backup --apply/);
  assert.match(service, /StandardInput=null/);
  assert.match(service, /StateDirectoryMode=0700/);
});
