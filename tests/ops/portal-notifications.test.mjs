import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const runner = fileURLToPath(new URL("../../scripts/ops/portal-notifications.py", import.meta.url));
function fixture(py) {
  const r = spawnSync("python3", ["-c", py, runner], { encoding: "utf8", timeout: 10000 });
  assert.equal(r.status, 0, r.stderr);
}
test("GitHub notifier limits app identity and installation permissions to exactly the POS repo", () => {
  fixture(String.raw`
import runpy,sys,datetime as dt
m=runpy.run_path(sys.argv[1]); B=m['Blocked']; now=dt.datetime.now(dt.timezone.utc)
cfg=dict(appId=1,installationId=2); perms=m['PERMISSIONS']; calls=[]
app=dict(id=1,name=m['APP_NAME'],owner=dict(id=m['OWNER_ID']),permissions=perms,events=[],slug='notifier')
installation=dict(id=2,app_id=1,account=dict(id=m['OWNER_ID']),repository_selection='selected',permissions=perms,suspended_at=None)
repo=dict(id=m['REPO_ID'],full_name=m['REPO'])
repos=dict(total_count=1,repositories=[repo])
def api(method,path,token,data=None):
    calls.append((method,path,data))
    if path=='/app': return app
    if path=='/app/installations/2': return installation
    if path=='/app/installations/2/access_tokens': return dict(token='fixture',permissions=perms)
    if path=='/installation/repositories?per_page=2': return repos
    if path=='/installation/token' and method=='DELETE': return None
    raise AssertionError(path)
def auth(): return m['authenticate'](cfg,None,now,api,lambda *args:'fixture')
assert auth()==('fixture','notifier[bot]')
assert calls[-1]==('POST','/app/installations/2/access_tokens',dict(repository_ids=[m['REPO_ID']],permissions=perms))
for obj,key,bad in ((app,'name','other'),(app,'permissions',dict(perms,contents='write')),
    (installation,'repository_selection','all'),(repos,'total_count',2)):
    old=obj[key]; obj[key]=bad
    try: auth()
    except B: pass
    else: raise AssertionError('scope admitted')
    obj[key]=old
`);
});

test("GitHub notifier emits only fixed incident/recovery codes and deduplicates ambiguous delivery", () => {
  fixture(String.raw`
import runpy,sys,datetime as dt
m=runpy.run_path(sys.argv[1]); now=dt.datetime.now(dt.timezone.utc)
def show(unit, props):
    if unit.endswith('.timer'): return dict(LoadState='loaded',ActiveState='active',SubState='waiting',UnitFileState='enabled')
    return dict(LoadState='loaded',ActiveState='inactive',Result='exit-code' if 'retention' in unit else 'success')
watchdog=dict(unit_state=show,inspect=lambda *args: 90000,WARNING_SECONDS=54000,RPO_SECONDS=86400)
codes=m['collect'](watchdog,now)
assert codes==['BACKUP_RPO_BREACH','RETENTION_ATTENTION']
state=dict(last=[],testSent=False,pending=None)
test=m['next_event'](state,codes,now,True); assert test['kind']=='TEST' and not test['codes']
event=m['next_event'](state,codes,now); assert event['kind']=='ATTENTION'
state['pending']=event; assert m['next_event'](state,[],now)==event
state.update(last=codes,pending=None,testSent=True); assert m['next_event'](state,codes,now) is None
assert m['next_event'](state,[],now)['kind']=='RECOVERED'
rows=[]; calls=[]
def api(method,path,token,data=None):
    calls.append(method)
    if method=='GET': return rows
    assert path==m['ISSUE']+'/comments'
    result=dict(id=1,body=data['body'],user=dict(login='notifier[bot]',type='Bot'))
    rows.append(result)
    return result
m['deliver'](api,'fixture','notifier[bot]',event)
m['deliver'](api,'fixture','notifier[bot]',event)
assert calls==['GET','POST','GET']
assert 'BACKUP_RPO_BREACH' in rows[0]['body'] and 'RETENTION_ATTENTION' in rows[0]['body']
assert '@yiwssx' in rows[0]['body'] and '/var/' not in rows[0]['body'] and 'fixture' not in rows[0]['body']
try: m['body'](dict(event,codes=['raw log/private']))
except m['Blocked']: pass
else: raise AssertionError('raw log accepted')
`);
});
