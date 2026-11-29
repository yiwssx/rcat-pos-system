import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { readFileSync } from "node:fs";

const runner = fileURLToPath(new URL("../../scripts/ops/portal-retention.py", import.meta.url));
const preview = fileURLToPath(new URL("../../scripts/ops/portal-retention-preview.py", import.meta.url));
const fixture = (py) => {
  const r = spawnSync("python3", ["-c", py, runner, preview], { encoding: "utf8", timeout: 10000 });
  assert.equal(r.status, 0, r.stderr);
};

test("bounded snapshot expiry retains ambiguous, fresh and held pairs and checks exact survivors", () => {
  fixture(String.raw`
import datetime as dt, runpy, sys
m=runpy.run_path(sys.argv[1]); p=runpy.run_path(sys.argv[2]); B=m['Blocked']
now=dt.datetime(2026,11,30,tzinfo=dt.timezone.utc)
def pair(days,n):
    start=now-dt.timedelta(days=days)
    run=start.strftime('rcat-pos-backup-%Y%m%dT%H%M%S%fZ')
    return [dict(id=f'{n+i:064x}',time=(start+dt.timedelta(seconds=i+1)).isoformat(),paths=[path],tags=['rcat-pos-staging','rcat-pos-portal',kind,run]) for i,(kind,path) in enumerate([('postgres16','/rcat-pos-staging.dump'),('rcat-pos-portal-roles','/rcat-pos-staging-roles.sql')])]
fresh=pair(0.1,1); old=pair(31,3); held=pair(32,5); unknown=pair(33,7); unknown[0]['tags'].append('hold')
legacy=dict(id=f'{99:064x}',time=(now-dt.timedelta(days=45)).isoformat(),paths=['/old'],tags=[])
rows=fresh+old+held+unknown+[legacy]
receipt=dict(databaseSnapshot=fresh[0]['id'],rolesSnapshot=fresh[1]['id'],runTag=fresh[0]['tags'][-1])
candidates=[]; summary=p['plan_snapshots'](rows,receipt,now,candidates)
assert summary['expiredCandidatePairs']==2
assert m['choose_pairs'](candidates,{held[0]['id']},False)==[tuple(r['id'] for r in old)]
assert m['choose_pairs'](candidates,set(),True)==[]
assert len(m['choose_pairs']([tuple(r['id'] for r in old)]*6,set(),False))==4
calls=[]; live=list(rows)
def readback(env,cid,sid,name,roles): calls.append(('readback',sid))
def call(argv,env,label,timeout):
    calls.append(tuple(argv)); assert argv==['restic','forget',*tuple(r['id'] for r in old)]
    live[:]=[r for r in live if r['id'] not in argv[2:]]
backup=dict(readback=readback,call=call,ROLES_FILE='roles',DB_FILE='db')
chosen=m['choose_pairs'](candidates,{held[1]['id']},False)
assert m['expire_pairs'](rows,[],receipt,None,{},backup,lambda: live)==0 and not calls
assert m['expire_pairs'](rows,chosen,receipt,None,{},backup,lambda: list(live))==1
assert calls[:2]==[('readback',receipt['rolesSnapshot']),('readback',receipt['databaseSnapshot'])]
assert set(r['id'] for r in live)==set(r['id'] for r in fresh+held+unknown+[legacy])
def denied(fn, reason):
    try: fn()
    except B as e: assert str(e)==reason, str(e)
    else: raise AssertionError(reason)
denied(lambda:m['expire_pairs'](rows,[tuple(r['id'] for r in fresh)],receipt,None,{},backup,lambda: rows),'DELETE_SCOPE_INVALID')
denied(lambda:m['expire_pairs'](rows,chosen,receipt,None,{},backup,lambda: rows[:-1]),'REPOSITORY_CHANGED')
backup['call']=lambda *args: None
denied(lambda:m['expire_pairs'](rows,chosen,receipt,None,{},backup,lambda: rows),'FORGET_POSTCONDITION_FAILED')
`);
});

test("slip expiry requires protected reviewed cutoff, scoped DBA and transaction guards", () => {
  fixture(String.raw`
import datetime as dt, runpy, sys
m=runpy.run_path(sys.argv[1]); B=m['Blocked']; now=dt.datetime(2026,11,30,tzinfo=dt.timezone.utc)
base=dict(pauseBackupExpiry=False,heldSnapshotIds=[],slipReviewedThrough=None)
assert m['hold_controls'](base,now)==(set(),False,None)
for bad in (dict(base,heldSnapshotIds=['fake']),dict(base,slipReviewedThrough=now.isoformat()),dict(base,slipReviewedThrough='2026-01-01'),dict(base,pauseBackupExpiry=0),dict(base,extra=True)):
    try: m['hold_controls'](bad,now)
    except B: pass
    else: raise AssertionError('unsafe controls accepted')
review=now-dt.timedelta(days=91)
assert m['hold_controls'](dict(base,slipReviewedThrough=review.isoformat()),now)[2]==review
scope=['00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000002']
q=m['purge_sql'](scope,{'001_fixture.sql':'a'*64},review)
assert 'BEGIN;' in q and 'COMMIT;' in q and 'SHARE ROW EXCLUSIVE MODE' in q
assert "s.state='submitted'" in q and "s.submitted_at>'"+review.isoformat() in q
assert "current_user <> 'rcat_pos_staging_dba'" in q and "IS DISTINCT FROM" in q
assert "purge_expired_payment_slip_images('"+scope[0]+"','"+scope[1]+"',100)" in q
assert 'DELETE FROM' not in q and 'UPDATE ' not in q
`);
  const installer = readFileSync(new URL("../../scripts/ops/install-portal-retention.sh", import.meta.url), "utf8");
  assert.match(installer, /--initialize-noop/);
  assert.doesNotMatch(installer, /systemctl start|docker compose|restic forget/);
  const service = readFileSync(new URL("../../infra/onprem/systemd/rcat-pos-portal-retention.service.example", import.meta.url), "utf8");
  assert.match(service, /python3 -I \/usr\/local\/lib\/rcat-pos\/portal-retention.py --apply/);
  assert.doesNotMatch(service, /\/opt\/rcat-pos-system/);
});
