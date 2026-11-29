import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const runner = fileURLToPath(new URL("../../scripts/ops/portal-retention-preview.py", import.meta.url));

test("30-day retention preview preserves the verified pair and holds ambiguous or incomplete snapshots", () => {
  const py = String.raw`
import datetime as dt, runpy, sys
m=runpy.run_path(sys.argv[1]); plan=m['plan_snapshots']; Blocked=m['Blocked']
now=dt.datetime(2026,11,30,0,0,tzinfo=dt.timezone.utc)
def pair(age, n, delta=10):
    start=now-dt.timedelta(days=age)
    run=start.strftime('rcat-pos-backup-%Y%m%dT%H%M%S%fZ')
    return [
      dict(id=f'{n:064x}',time=(start+dt.timedelta(seconds=1)).isoformat(),paths=['/rcat-pos-staging-roles.sql'],
           tags=['rcat-pos-staging','rcat-pos-portal','rcat-pos-portal-roles',run]),
      dict(id=f'{n+1:064x}',time=(start+dt.timedelta(seconds=delta)).isoformat(),paths=['/rcat-pos-staging.dump'],
           tags=['rcat-pos-staging','rcat-pos-portal','postgres16',run])]
fresh=pair(0.1,1)
old=pair(31,3)
within=pair(29,5)
boundary=pair(30,7)
split=pair(35,9)[0]
held=pair(40,11)
held[0]['tags'].append('keep')
unknown={'id':f'{13:064x}','time':(now-dt.timedelta(days=42)).isoformat(),
         'paths':['/legacy.sql'],'tags':['rcat-pos-staging']}
receipt=dict(runTag=fresh[0]['tags'][-1],rolesSnapshot=fresh[0]['id'],databaseSnapshot=fresh[1]['id'])
rows=fresh+old+within+boundary+[split]+held+[unknown]
result=plan(rows,receipt,now)
assert result==dict(snapshots=12,completePairs=4,expiredCandidatePairs=1,expiredCandidateSnapshots=2,
                    retainedRecognizedPairs=3,unclassifiedSnapshots=2,incompleteSnapshots=2,
                    expiredUnclassifiedOrIncomplete=4,verifiedReceiptPairPresent=True,remoteReadbackRepeated=False),result
def blocked(rows,reason):
    try: plan(rows,receipt,now)
    except Blocked as e: assert str(e)==reason, str(e)
    else: raise AssertionError(reason)
blocked(rows[1:],'VERIFIED_PAIR_MISSING')
blocked(rows+[fresh[0]],'SNAPSHOT_ID_INVALID')
wrong=[dict(r) for r in rows]; wrong[0]['paths']=['/wrong']
blocked(wrong,'VERIFIED_PAIR_MISSING')
wrong=[dict(r) for r in rows]; wrong[0]['time']=(now+dt.timedelta(hours=1)).isoformat()
blocked(wrong,'SNAPSHOT_TIME_INVALID')
wrong=[dict(r) for r in rows]; wrong[0]['tags']='bad'
blocked(wrong,'SNAPSHOT_TAGS_INVALID')
assert fresh[0]['id'] not in str(result)
assert old[0]['id'] not in str(result)
# A third unclassified object with the same run tag protects the entire pair.
extra=dict(old[0],id=f'{14:064x}',tags=[*old[0]['tags'],'hold'])
assert plan(rows+[extra],receipt,now)['expiredCandidatePairs']==0
`;
  const r = spawnSync("python3", ["-c", py, runner], { encoding: "utf8", timeout: 10000 });
  assert.equal(r.status, 0, r.stderr);
});

test("90-day slip inventory is count-only, checks exact ledger and separates pending review", () => {
  const py = String.raw`
import runpy,sys
m=runpy.run_path(sys.argv[1]); summary=m['slip_summary']; Blocked=m['Blocked']
assert 'BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY' in m['SQL']
assert 'ROLLBACK;' in m['SQL'] and '2160 hours' in m['SQL']
assert 'purge_expired_payment_slip_images' not in m['SQL']
assert 's.state=\'submitted\'' in m['SQL']
data=dict(expectedDba=True,ledger=[['private','checksum']],approvedStores=1,imagesPresent=20,
          expiredApproved=8,expiredAwaitingReview=2,expiredOutsideApproved=1)
out=summary(data,lambda rows: rows==data['ledger'])
assert 'ledger' not in out and out['expiredAwaitingReview']==2
def blocked(data,check,reason):
    try: summary(data,check)
    except Blocked as e: assert str(e)==reason
    else: raise AssertionError(reason)
blocked(dict(data,expectedDba=False),lambda _:True,'WRONG_DATABASE_ROLE')
blocked(data,lambda _:False,'SCHEMA_DRIFT')
blocked(dict(data,expiredAwaitingReview=9),lambda _:True,'SLIP_COUNT_INVALID')
blocked(dict(data,expiredOutsideApproved=True),lambda _:True,'SLIP_COUNT_INVALID')
`;
  const r = spawnSync("python3", ["-c", py, runner], { encoding: "utf8", timeout: 10000 });
  assert.equal(r.status, 0, r.stderr);
  for (const args of [[], ["--apply"], ["--preview", "--apply"]]) {
    const denied = spawnSync("python3", [runner, ...args], { encoding: "utf8", timeout: 10000 });
    assert.equal(denied.status, 1);
    assert.match(denied.stderr, /PREVIEW_ONLY/);
  }
});
