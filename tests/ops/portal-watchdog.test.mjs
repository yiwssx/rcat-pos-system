import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(fileURLToPath(new URL("../../", import.meta.url)));
const runner = root + "/scripts/ops/portal-watchdog.py";
const installer = root + "/scripts/ops/install-portal-watchdog.sh";

test("portal watchdog validates the actual backup receipt, timer and service without writes or secrets", () => {
  const code = String.raw`
import contextlib, datetime as dt, io, json, os, runpy, sys, tempfile
from pathlib import Path
m = runpy.run_path(sys.argv[1])
inspect = m['inspect']
Alert = m['Alert']
now = dt.datetime(2026, 11, 30, 12, tzinfo=dt.timezone.utc)
timer = dict(LoadState='loaded', ActiveState='active', SubState='waiting', UnitFileState='enabled')
service = dict(LoadState='loaded', ActiveState='inactive', Result='success')
def show(unit, keys):
    assert unit in ('rcat-pos-portal-backup.timer','rcat-pos-portal-backup.service')
    data = timer if unit.endswith('.timer') else service
    assert set(keys) == set(data)
    return data.copy()
def receipt(age=100, verify_offset=80):
    started=now-dt.timedelta(seconds=age)
    return dict(backupStartedAt=started.isoformat(),
        verifiedAt=(started+dt.timedelta(seconds=verify_offset)).isoformat(),
        databaseSnapshot='b'*64, rolesSnapshot='c'*64, databaseBytes=1148598,
        roleBytes=1524, runTag=started.strftime('rcat-pos-backup-%Y%m%dT%H%M%S%fZ'),
        readbackVerified=True, isolatedRestoreRepeated=False)
with tempfile.TemporaryDirectory() as d:
    state=Path(d)
    p=state/'last-success.json'
    def save(data):
        p.write_text(json.dumps(data))
        p.chmod(0o600)
    def blocked(reason):
        try: inspect(state, now, show)
        except Alert as e: assert str(e)==reason, str(e)
        else: raise AssertionError(reason)
    blocked('RECEIPT_MISSING')
    save(receipt())
    before=p.read_bytes()
    assert inspect(state, now, show)==100
    assert p.read_bytes()==before
    service['ActiveState']='activating'
    assert inspect(state, now, show)==100
    service['ActiveState']='failed'
    blocked('BACKUP_SERVICE_FAILED')
    service['ActiveState']='inactive'
    service['Result']='exit-code'
    blocked('BACKUP_SERVICE_FAILED')
    service['Result']='success'
    for key, value in [('UnitFileState','disabled'),('ActiveState','inactive'),('SubState','elapsed'),('LoadState','not-found')]:
        old=timer[key]; timer[key]=value
        blocked('BACKUP_TIMER_INACTIVE'); timer[key]=old
    for key,value,reason in [
        ('readbackVerified',1,'RECEIPT_UNVERIFIED'),
        ('databaseSnapshot','private-secret','RECEIPT_INVALID'),
        ('rolesSnapshot','b'*64,'RECEIPT_INVALID'),
        ('databaseBytes',True,'RECEIPT_INVALID'),
        ('roleBytes',0,'RECEIPT_INVALID'),
        ('runTag','private-secret','RECEIPT_INVALID'),
        ('verifiedAt','2026-12-01T00:00:00+00:00','RECEIPT_TIME_INVALID'),
        ('verifiedAt','2026-11-30T12:00:00','RECEIPT_TIME_INVALID'),
        ('verifiedAt','2020-01-01T00:00:00+00:00','RECEIPT_TIME_INVALID'),
    ]:
        data=receipt(); data[key]=value; save(data); blocked(reason)
    save(receipt(-600)); blocked('RECEIPT_TIME_INVALID')
    save(receipt()); p.chmod(0o644); blocked('RECEIPT_UNSAFE')
    p.unlink()
    target=state/'elsewhere'; target.write_text(json.dumps(receipt())); target.chmod(0o600)
    p.symlink_to(target); blocked('RECEIPT_INVALID')
    p.unlink(); os.mkfifo(p, 0o600); blocked('RECEIPT_UNSAFE'); p.unlink()
    save(receipt()); state.chmod(0o755); blocked('RECEIPT_UNSAFE'); state.chmod(0o700)
    p.write_text('x'*16385); blocked('RECEIPT_UNSAFE')
    save(receipt(24*3600)); assert inspect(state,now,show)==24*3600
    # CLI severity boundaries and redaction use only fixed reason codes.
    main=m['main']; g=main.__globals__
    for age, reason in [(15*3600-1,'PASS'),(15*3600,'BACKUP_OVERDUE'),(24*3600-1,'BACKUP_OVERDUE'),(24*3600,'RPO_BREACH')]:
        g['inspect']=lambda *_: age
        out=io.StringIO(); err=io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err): rc=main()
        assert rc==(0 if reason=='PASS' else 1)
        assert reason in out.getvalue()+err.getvalue()
        assert ('b'*64) not in out.getvalue()+err.getvalue()
print('PASS: watchdog receipt and unit-state fixtures')
`;
  const result = spawnSync("python3", ["-c", code, runner], { encoding: "utf8", timeout: 10000 });
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /PASS: watchdog/);
});

test("watchdog installer is separate and read-only with an explicit operator gate", () => {
  const syntax = spawnSync("bash", ["-n", installer], { encoding: "utf8" });
  assert.equal(syntax.status, 0, syntax.stderr);
  assert.notEqual(spawnSync("bash", [installer], { encoding: "utf8" }).status, 0);
  const script = readFileSync(installer, "utf8");
  assert.match(script, /existing backup not healthy; do not change backup service/);
  assert.ok(script.indexOf('systemctl start "$NAME.service"') < script.indexOf('systemctl enable --now "$NAME.timer"'));
  assert.doesNotMatch(script, /docker|rclone|restic|pg_dump|systemctl (?:stop|restart|disable)/);
  const service = readFileSync(root + "/infra/onprem/systemd/rcat-pos-portal-watchdog.service.example", "utf8");
  assert.match(service, /ProtectSystem=strict/);
  assert.match(service, /ProtectHome=true/);
  assert.match(service, /ExecStart=\/usr\/bin\/python3 \/usr\/local\/lib\/rcat-pos\/portal-watchdog.py/);
  const timer = readFileSync(root + "/infra/onprem/systemd/rcat-pos-portal-watchdog.timer.example", "utf8");
  assert.match(timer, /OnCalendar=\*-\*-\* \*:00\/15:00/);
  assert.match(timer, /Persistent=true/);
});
