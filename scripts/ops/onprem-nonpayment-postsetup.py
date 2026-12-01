#!/usr/bin/env python3
"""One-time post-consume continuation of the exact HDA08 failed POS setup.

No migration, provisioning, image pull, compose create, existing intent/launcher
change, cleanup, retry, production/payment/other Stage work, or remote interface.
The exact pre-existing Stage resources and consumed intent remain authoritative.
"""
from __future__ import annotations
import base64
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import tempfile
import time
import types

ROOT = Path("/etc/rcat-pos-nonpayment-stage")
SOURCE = Path("/opt/rcat-pos-nonpayment-stage/source")
LAUNCHER = SOURCE/"scripts/ops/onprem-nonpayment-first-install.py"
LOCK = ROOT/"first-install.lock"
INTENT = ROOT/"first-install-intent.json"
CONSUMED = ROOT/"first-install-consumed.json"
ARCHIVE = ROOT/"first-install-recovery-v1"
MARKER = ROOT/"postsetup-continuation-v1.json"
LAUNCH_SHA = "d3d092b382921c70bc9f3fab792be4f1dbdab9a19c8e9f481712a3dd8bff98cd"
OLD_LAUNCH_SHA = "3d2178532bdc23421b95a24665266e03e85dbec20ccaffb6b5a6ef5d2d6b0dfe"
BOOTSTRAP_SHA = "60811b5c533c80d45ddbe7617a5a49fe265c39791b0d0c909f514f2bbfcacce0"
CONFIRM = "COMPLETE POS SYNTHETIC SETUP 11990"
INVENTORY = {"first-install-intent.json","first-install-consumed.json","first-install.lock",
             "first-install-recovery-v1","source-manifest.json","stage.env","db-password","oci-metadata"}
HEX = re.compile(r"[0-9a-f]{64}\Z")


class Refused(ValueError):
    pass


def need(condition, reason):
    if not condition:
        raise Refused(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def load_launcher():
    # Bootstrap trust: bounded protected no-follow file, then immutable code
    # hash. No argument, archive member, or environment selects this path.
    base=os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC
    fd=os.open("/",base|os.O_DIRECTORY)
    try:
        for part in LAUNCHER.parts[1:-1]:
            child=os.open(part,base|os.O_DIRECTORY,dir_fd=fd)
            os.close(fd);fd=child
            s=os.fstat(fd)
            need(s.st_uid==0 and not s.st_mode&0o022,"unsafe launcher ancestor")
        with os.fdopen(os.open(LAUNCHER.name,base|os.O_NONBLOCK,dir_fd=fd),"rb") as f:
            s=os.fstat(f.fileno())
            need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and
                 stat.S_IMODE(s.st_mode)==0o644 and 0<s.st_size<=131072,"unsafe launcher metadata")
            raw=f.read(131073)
            need(len(raw)==s.st_size and sha(raw)==LAUNCH_SHA,"exact existing launcher required")
    finally:
        os.close(fd)
    l=types.ModuleType("pinned_existing_pos_launcher")
    l.__file__=str(LAUNCHER)
    exec(compile(raw,l.__file__,"exec"),l.__dict__)
    need(l.ROOT==ROOT and l.SOURCE==SOURCE,"launcher paths differ")
    return l


def assert_port_free(l,local,customer_id):
    # The never-started admitted customer reserves 127.0.0.1:11990 in its
    # config only. Refuse every competing reservation and any actual listener.
    ids=local.docker("ps","-aq","--no-trunc").decode().splitlines()
    l.need(len(ids)==len(set(ids)) and all(re.fullmatch(r"[0-9a-f]{64}",v) for v in ids)
           and customer_id in ids,"Docker inventory identity mismatch")
    ids=[v for v in ids if v!=customer_id]
    for start in range(0,len(ids),50):
        batch=ids[start:start+50]
        values=local.docker("inspect","--format","{{json .HostConfig.PortBindings}}",*batch).splitlines()
        l.need(len(values)==len(batch),"ambiguous Docker port inventory")
        for raw in values:
            for entries in (json.loads(raw) or {}).values():
                l.need(not any(d.get("HostPort")=="11990" for d in entries or []),"competing stage port reservation")
    for family,addr in ((socket.AF_INET,("0.0.0.0",11990)),(socket.AF_INET6,("::",11990))):
        with socket.socket(family,socket.SOCK_STREAM) as listener:
            if family==socket.AF_INET6:
                listener.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,1)
            listener.bind(addr)


# Exact existing verifier's configuration/identity checks, adapted only to
# explicitly permitted intermediate states. The unmodified verifier runs at
# the final boundary too.
def verify_partial(l,self,images,effective,api_started=False):
    need=l.need
    PROJECT,NETWORKS,VOLUME,ROOT,SOURCE=l.PROJECT,l.NETWORKS,l.VOLUME,l.ROOT,l.SOURCE
    active={"postgres","api"} if api_started else {"postgres"}
    expected={"postgres","api","customer","setup"}
    ids={}
    for service in expected:
        # Only fixed Compose generated names; no caller-resolved identifiers.
        i=self.inspect("container",PROJECT+"-"+service+"-1")
        ids[service]=i["Id"]
        need(i["Name"]=="/"+PROJECT+"-"+service+"-1" and
             re.fullmatch(r"[0-9a-f]{64}", i["Id"]) is not None,
             "runtime container identity mismatch")
        labels=i["Config"]["Labels"]
        ns={n for n in i["NetworkSettings"]["Networks"]}
        allowed={entry[0] for entry in NETWORKS.values() if service in entry[2]}
        if service=="setup": allowed={NETWORKS["database_private"][0]}
        ref=images[service]["image"]
        if service=="postgres":ref="postgres:16-alpine@"+images[service]["index"]
        if service=="setup":ref="postgres:16-bookworm@"+images[service]["index"]
        host=i["HostConfig"]
        need(labels["com.docker.compose.project"]==PROJECT and labels["com.docker.compose.service"]==service and
             i["Config"]["Image"]==ref and
             i["Image"] in {images[service]["index"],images[service]["manifest"]} and
             (ns==allowed if service in active else ns<=allowed) and
             host["Privileged"] is False and host["NetworkMode"] in allowed and
             host.get("PidMode","")=="" and host.get("IpcMode","") in ("","private","shareable") and
             host.get("UsernsMode","")!="host" and not host.get("PublishAllPorts") and
             not host.get("CapAdd") and not host.get("Devices") and not host.get("DeviceRequests") and
             host["SecurityOpt"] in (["no-new-privileges"],["no-new-privileges:true"]) and
             host["RestartPolicy"]["Name"] in ("","no"),"runtime identity or isolation mismatch")
        descriptor = i["ImageManifestDescriptor"]
        platform = descriptor["platform"]
        need((descriptor["digest"],descriptor["size"],descriptor["mediaType"])==
             (images[service]["manifest"],images[service]["manifest_size"],images[service]["manifest_media_type"]) and
             platform["os"]=="linux" and platform["architecture"]=="amd64" and
             platform.get("variant","") in ("","v1"),"container platform manifest mismatch")
        actual_env = i["Config"]["Env"]
        env_map = dict(v.split("=",1) for v in actual_env)
        need(len(env_map)==len(actual_env) and env_map==effective[service]["env"] and
             i["Config"]["Entrypoint"]==effective[service]["entrypoint"] and
             (i["Config"].get("Cmd") or None)==effective[service]["cmd"] and
             (i["Config"].get("User") or "")==effective[service]["user"] and
             (i["Config"].get("WorkingDir") or "")==effective[service]["working_dir"],
             "effective runtime environment or command mismatch")
        if service in ("api","customer","setup"):
            need(host["ReadonlyRootfs"] is True,"runtime read-only rootfs mismatch")
        state=i["State"]
        need(not state["OOMKilled"] and i["RestartCount"]==0
             and not state["Paused"] and not state["Restarting"] and not state["Dead"],
             "unexpected continuation runtime state")
        if service in active:
            need(state["Status"]=="running" and state["Running"] and
                 state["Health"]["Status"]=="healthy","active service not healthy")
        elif service=="setup":
            need(state["Status"]=="exited" and not state["Running"] and state["ExitCode"]==0
                 and state["Pid"]==0,"setup did not exit once")
        else:
            need(state["Status"]=="created" and not state["Running"] and state["Pid"]==0
                 and state["StartedAt"]=="0001-01-01T00:00:00Z","target previously started")
        ports=i["HostConfig"]["PortBindings"] or {}
        if service=="customer":
            need(ports=={"8080/tcp":[{"HostIp":"127.0.0.1","HostPort":"11990"}]},"customer port mismatch")
            need(not any(i["NetworkSettings"]["Ports"].values()) if i["NetworkSettings"]["Ports"] else True,
                 "customer unexpectedly bound")
        else:
            need(not ports,"unexpected published port")
        mounts=i["Mounts"]
        actual=set()
        for m in mounts:
            if m["Type"]=="volume":
                actual.add(("volume",m["Name"],m["Destination"],m["RW"]))
            elif m["Type"]=="bind":
                actual.add(("bind",m["Source"],m["Destination"],m["RW"]))
            elif m["Type"]=="tmpfs":
                # Only the exact explicitly reviewed service tmpfs targets.
                need(m["Destination"] in ({"api":{"/tmp"},"customer":{"/var/cache/nginx","/var/run"},
                     "setup":{"/tmp","/var/lib/postgresql/data"},"postgres":set()}[service]),"unknown tmpfs destination")
            else: raise l.Refused("unexpected runtime mount type")
        secret=("bind",str(ROOT/"db-password"),"/run/secrets/nonpayment_dba",False)
        expected_mounts=({"postgres":{secret,("volume",VOLUME,"/var/lib/postgresql/data",True)},
          "api":set(),"customer":set(),"setup":{secret,
            ("bind",str(SOURCE/"db/migrations"),"/workspace/db/migrations",False),
            ("bind",str(SOURCE/"scripts/db/migrate.sh"),"/workspace/scripts/db/migrate.sh",False),
            ("bind",str(SOURCE/"infra/onprem/nonpayment/bootstrap.sh"),
             "/workspace/infra/onprem/nonpayment/bootstrap.sh",False)}})[service]
        need(actual==expected_mounts,"runtime mounts mismatch")
        expected_tmpfs={"postgres":{},"api":{"/tmp":"rw,noexec,nosuid,size=64m"},
                        "customer":{"/var/cache/nginx":"rw,nosuid,size=32m","/var/run":"rw,nosuid,size=8m"},
                        "setup":{"/tmp":"rw,noexec,nosuid,size=16m",
                                 "/var/lib/postgresql/data":"ro,noexec,nosuid,nodev,size=1m"}}[service]
        actual_tmpfs = host.get("Tmpfs") or {}
        need(set(actual_tmpfs)==set(expected_tmpfs) and
             all(sorted(actual_tmpfs[k].split(","))==sorted(v.split(","))
                 for k,v in expected_tmpfs.items()),"runtime tmpfs mismatch")
    overhead=self.docker("ps","-aq","--no-trunc","--filter","label=com.docker.compose.project="+PROJECT).decode().splitlines()
    need(set(overhead)==set(ids.values()),"unexpected dedicated project membership")
    for key,(name,internal,services) in NETWORKS.items():
        x=self.inspect("network",name)
        need(x["Name"]==name and x["Internal"] is internal and x["Driver"]=="bridge" and
             x["Labels"]["com.docker.compose.project"]==PROJECT and
             x["Labels"]["com.docker.compose.network"]==key and
             set(x["Containers"] or {})=={ids[s] for s in services&active},
             "network identity/membership mismatch")
        opts = x.get("Options") or {}
        expected_opts = ({"com.docker.network.bridge.host_binding_ipv4":"127.0.0.1"}
                         if key=="customer_loopback" else {})
        need(opts==expected_opts and not x.get("EnableIPv6") and not x.get("Ingress"),
             "unexpected bridge routing/exposure options")
    v=self.inspect("volume",VOLUME)
    need(v["Name"]==VOLUME and v["Driver"]=="local" and not v["Options"] and
         v["Labels"]["com.docker.compose.project"]==PROJECT and
         v["Labels"]["com.docker.compose.volume"]=="nonpayment_postgres_data","volume identity mismatch")
    need(len(set(ids.values()))==4,"aliased target container identity")
    need({n for n in self.names("container") if n.startswith(PROJECT+"-") or n.startswith(PROJECT+"_")}==
         {PROJECT+"-"+s+"-1" for s in expected},"dedicated container namespace collision")
    need({n for n in self.names("network") if n.startswith(PROJECT+"_")}==
         {e[0] for e in NETWORKS.values()},"dedicated network namespace collision")
    need({n for n in self.names("volume") if n.startswith(PROJECT+"_")}=={VOLUME},
         "dedicated volume namespace collision")
    for category,names in (("network",{e[0] for e in NETWORKS.values()}),("volume",{VOLUME})):
        listed=self.docker(category,"ls","--filter","label=com.docker.compose.project="+PROJECT,
                           "--format","{{.Name}}").decode().splitlines()
        need(set(listed)==names and len(listed)==len(names),"dedicated resource label collision")
    assert_port_free(l,self,ids["customer"])
    return ids


# Exact inventory of app data tables from all 54 pinned migration files;
# only the signed false payment-policy singleton is present before seeding.
TABLES = tuple("""
rcat.audit_events
rcat.bills
rcat.inventory_exception_returns
rcat.inventory_items
rcat.inventory_modifier_recipe_components
rcat.inventory_movements
rcat.inventory_order_allocations
rcat.inventory_recipe_components
rcat.inventory_stocktakes
rcat.inventory_tracked_products
rcat.manual_payment_exceptions
rcat.manual_payment_refunds
rcat.menu_categories
rcat.menu_modifier_groups
rcat.menu_modifier_options
rcat.menu_product_media
rcat.menu_products
rcat.order_items
rcat.order_notification_cursors
rcat.order_outbox_events
rcat.orders
rcat.payment_requests
rcat.payment_slip_evidence
rcat.store_order_counters
rcat.store_promptpay_receivers
rcat.store_tables
rcat.stores
rcat.table_guest_grants
rcat.table_ordering_visits
rcat.tenant_memberships
rcat.tenants
rcat.users
rcat_private.auth_sessions
rcat_private.google_identities
rcat_private.guest_request_budgets
rcat_private.merchant_invitations
rcat_private.order_payment_recovery
rcat_private.password_recovery
rcat_private.payment_platform_audit
rcat_private.payment_web_policy
rcat_private.pending_registrations
rcat_private.platform_access_audit
rcat_private.platform_accounts
rcat_private.quick_order_actions
rcat_private.store_guest_sessions
rcat_private.store_public_qrs
rcat_private.store_service_modes
rcat_private.table_order_guest_owners
""".split())
CATALOG = ("rcat.tenants","rcat.stores","rcat.menu_categories","rcat.menu_products")
POLICY = "rcat_private.payment_web_policy"
SEED_SQL = r"""SELECT format('CREATE ROLE rcat_nonpayment_auth LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L', :'auth_password')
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
 ('78000000-0000-4000-8000-000000000001','78000000-0000-4000-8000-000000000002','78000000-0000-4000-8000-000000000003','Synthetic Item',100);"""

def sql_array(values):
    need(all(re.fullmatch(r"[a-zA-Z0-9_.|\-]+",v) for v in values),"unsafe fixed SQL comparison")
    return "ARRAY["+ ",".join("'"+v+"'" for v in sorted(values))+"]::text[]"


def migration_ledger(l,pins):
    records=[]
    for name,h in pins.items():
        if l.MIGRATION.fullmatch(name):
            need(HEX.fullmatch(h) is not None,"invalid migration digest")
            records.append(name.split("/")[-1]+"|"+h)
    need(len(records)==54,"incomplete migration ledger")
    return "(ARRAY(SELECT version || '|' || checksum FROM rcat_migrations.applied ORDER BY version COLLATE \"C\")="+sql_array(records)+")"


def database_condition(l,pins,seeded=False):
    roles=["rcat_app","rcat_auth","rcat_nonpayment_dba"]
    if seeded:
        roles+=["rcat_nonpayment_auth","rcat_nonpayment_tenant"]
    parts=[
        "current_database()='rcat_pos_nonpayment' AND current_user='rcat_nonpayment_dba' AND session_user=current_user",
        "ARRAY(SELECT datname::text FROM pg_database ORDER BY datname::text COLLATE \"C\")="+sql_array(["postgres","template0","template1","rcat_pos_nonpayment"]),
        "ARRAY(SELECT nspname::text FROM pg_namespace WHERE nspname !~ '^pg_' ORDER BY nspname::text COLLATE \"C\")="+
            sql_array(["public","information_schema","rcat","rcat_private","rcat_migrations"]),
        "ARRAY(SELECT schemaname::text || '.' || tablename::text FROM pg_tables WHERE schemaname IN ('rcat','rcat_private','public','rcat_migrations') ORDER BY (schemaname::text || '.' || tablename::text) COLLATE \"C\")="+
            sql_array(list(TABLES)+["rcat_migrations.applied"]),
        migration_ledger(l,pins),
        "ARRAY(SELECT rolname::text FROM pg_roles WHERE rolname !~ '^pg_' ORDER BY rolname::text COLLATE \"C\")="+sql_array(roles),
        "EXISTS (SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolsuper AND rolcanlogin)",
        "(SELECT count(*) FROM pg_roles WHERE rolname IN ('rcat_app','rcat_auth') AND NOT rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls)=2",
        "(SELECT count(*) FROM "+POLICY+")=1 AND EXISTS (SELECT 1 FROM "+POLICY+" WHERE singleton AND NOT approved)",
        "current_setting('shared_preload_libraries')='' AND current_setting('session_preload_libraries')='' AND current_setting('local_preload_libraries')=''",
    ]
    for t in TABLES:
        if t==POLICY:
            continue
        parts.append("(SELECT count(*) FROM "+t+")="+("1" if seeded and t in CATALOG else "0"))
    membership=""" FROM pg_auth_members m JOIN pg_roles p ON p.oid=m.roleid JOIN pg_roles c ON c.oid=m.member
        WHERE (p.rolname !~ '^pg_' OR c.rolname !~ '^pg_')"""
    parts.append("(SELECT count(*)"+membership+")="+("2" if seeded else "0"))
    if seeded:
        parts += [
            "(SELECT count(*) FROM pg_roles WHERE rolname IN ('rcat_nonpayment_auth','rcat_nonpayment_tenant') AND rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls)=2",
            "(SELECT count(*)"+membership+" AND ((p.rolname,c.rolname) IN (('rcat_auth','rcat_nonpayment_auth'),('rcat_app','rcat_nonpayment_tenant'))) AND NOT m.admin_option AND NOT m.inherit_option AND m.set_option)=2",
            "EXISTS (SELECT 1 FROM rcat.tenants WHERE id='78000000-0000-4000-8000-000000000001' AND slug='nonpayment-synthetic' AND display_name='Nonpayment Synthetic')",
            "EXISTS (SELECT 1 FROM rcat.stores WHERE id='78000000-0000-4000-8000-000000000002' AND tenant_id='78000000-0000-4000-8000-000000000001' AND slug='synthetic-store' AND display_name='Synthetic Store')",
            "EXISTS (SELECT 1 FROM rcat.menu_categories WHERE id='78000000-0000-4000-8000-000000000003' AND tenant_id='78000000-0000-4000-8000-000000000001' AND store_id='78000000-0000-4000-8000-000000000002' AND slug='synthetic-menu' AND name='Synthetic Menu')",
            "EXISTS (SELECT 1 FROM rcat.menu_products WHERE tenant_id='78000000-0000-4000-8000-000000000001' AND store_id='78000000-0000-4000-8000-000000000002' AND category_id='78000000-0000-4000-8000-000000000003' AND name='Synthetic Item' AND price_satang=100)",
        ]
    return "\n AND ".join("("+p+")" for p in parts)


def psql(local,pg_id,sql):
    # No shell, psqlrc, credentials in argv/environment, raw output or stderr.
    need(re.fullmatch(r"[0-9a-f]{64}",pg_id) is not None,"invalid fixed postgres identity")
    return local.docker("exec","-i",pg_id,"psql","-X","-qAt","-v","ON_ERROR_STOP=1",
                        "-U","rcat_nonpayment_dba","-d","rcat_pos_nonpayment","-f","-",
                        timeout=90,command_input=sql.encode("ascii")).strip()


def verify_db(l,local,ids,pins,seeded=False):
    sql=("BEGIN READ ONLY;\nSET LOCAL statement_timeout='45s';\nSET LOCAL lock_timeout='3s';\n"
         "SELECT ("+database_condition(l,pins,seeded)+");\nROLLBACK;\n")
    need(psql(local,ids["postgres"],sql)==b"t","dedicated database pre/postcondition mismatch")


def scram_verifier(password, salt=None):
    # Keep the already generated password unchanged; give PostgreSQL only a
    # standard SCRAM verifier, never the clear secret in a server statement.
    # ASCII hex passwords need no SASLprep normalization.
    need(isinstance(password,str) and HEX.fullmatch(password) is not None,"invalid existing secret")
    salt=secrets.token_bytes(16) if salt is None else salt
    need(type(salt) is bytes and len(salt)==16,"invalid SCRAM salt")
    salted=hashlib.pbkdf2_hmac("sha256",password.encode("ascii"),salt,4096)
    client=hmac.digest(salted,b"Client Key","sha256")
    stored=hashlib.sha256(client).digest()
    server=hmac.digest(salted,b"Server Key","sha256")
    b64=lambda b:base64.b64encode(b).decode("ascii")
    return "SCRAM-SHA-256$4096:"+b64(salt)+"$"+b64(stored)+":"+b64(server)


def seed_payload(l,pins,cfg):
    a=scram_verifier(cfg["RCAT_NONPAYMENT_AUTH_PASSWORD"])
    t=scram_verifier(cfg["RCAT_NONPAYMENT_TENANT_PASSWORD"])
    need(a!=t,"unexpected password verifier collision")
    # No source interpolation besides the pinned, validated migration ledger
    # and standard base64 verifiers. All DDL/DML below is the exact historical
    # seed: no role alter, migration, table reset or existing data change.
    # A transaction-scoped log policy suppresses statement/error logging for
    # sensitive verifier material. No persistent config change.
    locks=", ".join(TABLES+("rcat_migrations.applied","pg_catalog.pg_authid","pg_catalog.pg_auth_members","pg_catalog.pg_database"))
    return (
        "BEGIN ISOLATION LEVEL SERIALIZABLE;\n"
        "SET LOCAL statement_timeout='45s';\nSET LOCAL lock_timeout='3s';\n"
        "SET LOCAL log_statement='none';\nSET LOCAL log_duration='off';\n"
        "SET LOCAL log_min_duration_statement=-1;\nSET LOCAL log_min_duration_sample=-1;\n"
        "SET LOCAL log_transaction_sample_rate=0;\nSET LOCAL log_min_error_statement='panic';\n"
        "SET LOCAL log_error_verbosity='terse';\n"
        "LOCK TABLE "+locks+" IN SHARE ROW EXCLUSIVE MODE NOWAIT;\n"
        "DO $guard$ BEGIN IF ("+database_condition(l,pins)+") IS NOT TRUE THEN "
        "RAISE EXCEPTION 'dedicated precondition refused'; END IF; END $guard$;\n"
        "\\set auth_password '"+a+"'\n\\set tenant_password '"+t+"'\n"+SEED_SQL+"\n"
        "DO $guard$ BEGIN IF ("+database_condition(l,pins,True)+") IS NOT TRUE THEN "
        "RAISE EXCEPTION 'dedicated postcondition refused'; END IF; END $guard$;\n"
        # Verify PostgreSQL retained the supplied verifier for each role.
        "SELECT CASE WHEN (SELECT rolpassword FROM pg_authid WHERE rolname='rcat_nonpayment_auth')=:'auth_password' "
        "AND (SELECT rolpassword FROM pg_authid WHERE rolname='rcat_nonpayment_tenant')=:'tenant_password' "
        "THEN 'true' ELSE 'false' END AS verified \\gset\n"
        "\\if :verified\nCOMMIT;\nSELECT 'NONPAYMENT_SEED_COMMITTED';\n"
        "\\else\nROLLBACK;\n\\endif\n"
    )


def check_archive(l,qraw,q):
    l.root_dir(ARCHIVE,True)
    need({p.name for p in ARCHIVE.iterdir()}=={"old-intent.json","old-launcher.py","recovery-record.json"},"original recovery archive inventory mismatch")
    old=l.read_root(ARCHIVE/"old-intent.json",32768,True)
    old_launch=l.read_root(ARCHIVE/"old-launcher.py",131072,True)
    old_intent=l.jsonobj(old)
    l.validate_intent(old_intent,l.machine_id(),int(time.time()),check_expiry=False)
    need(sha(old_launch)==OLD_LAUNCH_SHA and
         {k:v for k,v in old_intent.items() if k not in ("request_id","not_after")}==
         {k:v for k,v in q.items() if k not in ("request_id","not_after")} and
         old_intent["request_id"]!=q["request_id"],"original recovery custody differs")
    record=l.read_root(ARCHIVE/"recovery-record.json",32768,True)
    need(l.jsonobj(record)=={"schema":1,"state":"RECOVERY_AUTHORIZED_NO_RETRY",
          "old_intent_sha256":sha(old),"new_intent_sha256":sha(qraw),
          "old_launcher_sha256":OLD_LAUNCH_SHA,"new_launcher_sha256":LAUNCH_SHA,
          "new_request_id":q["request_id"],"source_commit":l.SOURCE_SHA},"original recovery record mismatch")
    return sha(record)


def preflight(l,local,marker=False,api_started=False,full=False):
    l.root_dir(ROOT,True)
    need({p.name for p in ROOT.iterdir()}==INVENTORY|({MARKER.name} if marker else set()),
         "protected inventory or previous continuation differs")
    need(sha(l.read_root(LAUNCHER,131072))==LAUNCH_SHA,"already admitted launcher differs")
    qraw=l.read_root(INTENT,32768,True)
    q=l.jsonobj(qraw)
    l.validate_intent(q,l.machine_id(),int(time.time()),check_expiry=False) # custody only
    consumed=l.read_root(CONSUMED,4096,True)
    need(l.jsonobj(consumed)==l.expected_consumed(qraw,q),"consumed install identity differs")
    archive_sha=check_archive(l,qraw,q)
    pins=l.source_pins(l.read_root(ROOT/"source-manifest.json",32768,True))
    source=l.check_source(pins)
    bootstrap=source["infra/onprem/nonpayment/bootstrap.sh"]
    need(sha(bootstrap)==BOOTSTRAP_SHA,"historical failed bootstrap differs")
    historical=bootstrap.decode("ascii").split("\\getenv tenant_password RCAT_NONPAYMENT_TENANT_PASSWORD\n",1)[1].split("\nSQL\n",1)[0]
    need(historical==SEED_SQL,"exact historical seed differs")
    helper=l.read_root(l.CACHE_HELPER,256*1024)
    need(sha(helper)==q["cache_helper_sha256"],"cache helper drift")
    meta=ROOT/"oci-metadata"
    l.root_dir(meta,True)
    need({p.name for p in meta.iterdir()}==l.META_FILES|l.BUNDLE_FILES,"OCI evidence set differs")
    evidence={n:l.read_root(meta/n,4*1024*1024,True) for n in l.EVIDENCE_PINS}
    l.validate_evidence(evidence)
    raw=l.read_root(ROOT/"stage.env",8192,True)
    db=l.read_root(ROOT/"db-password",65,True)
    need(sha(raw)==q["config_sha256"] and sha(db)==q["db_secret_sha256"],"protected configuration drift")
    guard=l.trusted_code(source["scripts/ops/onprem-nonpayment-stage.py"],"nonpayment_guard")
    cfg=guard["parse_config"](raw,db)
    need(all(cfg["RCAT_NONPAYMENT_"+k.upper()+"_DIGEST"]==l.IMAGE_DIGESTS[k] for k in l.RUNTIME),"configured image differs")
    cache=l.trusted_code(helper,"pos_cache_intake")
    l.host_enrollment(cache)
    l.check_bridge_policy(cache)
    images=cache["inspect_cache"](meta)
    need(set(images)==set(l.RUNTIME) and all(images[k]["index"]==l.IMAGE_DIGESTS[k] for k in l.RUNTIME),"admitted cache differs")
    rendered=local.compose("config","--format","json")
    guard["validate_rendered_config"](source["infra/onprem/nonpayment/compose.json"],raw,db,rendered)
    effective=l.fixed_environment(rendered,evidence)
    ids=local.verify_resources(images,effective) if full else verify_partial(l,local,images,effective,api_started)
    # Identity of a named volume/network is not inferred only from its name.
    resources={}
    for n in l.NETWORKS.values():
        i=local.inspect("network",n[0])
        need(re.fullmatch(r"[0-9a-f]{64}",i["Id"]) is not None,"invalid network ID")
        resources[n[0]]=i["Id"]
    v=local.inspect("volume",l.VOLUME)
    need(isinstance(v["CreatedAt"],str) and v["CreatedAt"] and
         isinstance(v["Mountpoint"],str) and v["Mountpoint"].endswith("/volumes/"+l.VOLUME+"/_data"),
         "unexpected volume identity")
    resources[l.VOLUME]=sha((v["CreatedAt"]+"|"+v["Mountpoint"]).encode())
    return {"qraw":qraw,"consumed":consumed,"archive_sha":archive_sha,"pins":pins,"source":source,
            "images":images,"effective":effective,"cfg":cfg,"ids":ids,"resources":resources}


def confirm():
    with os.fdopen(os.open("/dev/tty",os.O_WRONLY|os.O_NOCTTY|os.O_CLOEXEC),"w",buffering=1) as w, \
         os.fdopen(os.open("/dev/tty",os.O_RDONLY|os.O_NOCTTY|os.O_CLOEXEC),"r") as r:
        w.write("Exact previously consumed POS Stage verified. Existing DB has all 54 migrations, "
                "no application data except deny-payment singleton, and neither synthetic login.\n"
                "Complete only the originally reviewed four synthetic rows and two restricted logins, "
                "then start only precreated API/customer; no migration, bootstrap, pull, recreate, payment or production.\n"
                "Confirm no competing root/Docker/DB writers or concurrent Stage deployment.\n"
                "Type "+CONFIRM+": ")
        w.flush()
        need(r.readline(128)==CONFIRM+"\n","local continuation not authorized")


def marker_bytes(snapshot):
    return json.dumps({"schema":1,"state":"POSTSETUP_CONTINUATION_STARTED_NO_RETRY",
        "intent_sha256":sha(snapshot["qraw"]),"consumed_sha256":sha(snapshot["consumed"]),
        "prior_recovery_sha256":snapshot["archive_sha"],"launcher_sha256":LAUNCH_SHA,
        "bootstrap_sha256":BOOTSTRAP_SHA,"container_ids":snapshot["ids"],"resource_identities":snapshot["resources"]},
        sort_keys=True,separators=(",",":")).encode()+b"\n"


def execute(l,local,lk_stat):
    def check_lock():
        need(os.path.samestat(lk_stat,LOCK.lstat()),"existing lock identity differs")
    check_lock()
    before=preflight(l,local)
    verify_db(l,local,before["ids"],before["pins"])
    print("POS_POSTSETUP_PRECONDITION=PASS; MIGRATIONS_AND_EMPTY_SYNTHETIC_DB=VERIFIED; CONSUMED=UNCHANGED",flush=True)
    confirm()
    after=preflight(l,local)
    verify_db(l,local,after["ids"],after["pins"])
    need(before==after,"protected continuation inputs changed")
    check_lock()
    mark=marker_bytes(after)
    # Consume the separate continuation before any DB or Docker mutation.
    # If any subsequent step fails, never remove/retry this marker.
    l.write_exclusive(MARKER,mark)
    need(l.read_root(MARKER,4096,True)==mark,"continuation marker readback differs")
    need(preflight(l,local,marker=True)==after,"protected continuation inputs changed after marker")
    check_lock()
    need(l.read_root(MARKER,4096,True)==mark,"continuation marker changed")
    ids,pins=after["ids"],after["pins"]
    print("POS_POSTSETUP_CONTINUATION=CONSUMED",flush=True)
    need(psql(local,ids["postgres"],seed_payload(l,pins,after["cfg"]))==b"NONPAYMENT_SEED_COMMITTED",
         "synthetic seed failed or commit not proven")
    # No previously started app service is allowed before the exact seed and
    # old full database proof both pass.
    verify_db(l,local,ids,pins,True)
    local.verify_database(pins)
    need(preflight(l,local,marker=True)==after,"protected continuation inputs changed after seed")
    check_lock()
    need(l.read_root(MARKER,4096,True)==mark,"continuation marker changed")
    print("POS_POSTSETUP_SYNTHETIC_SEED=PASS; NO_MIGRATION_OR_BOOTSTRAP_RERUN",flush=True)
    local.docker("start",ids["api"],timeout=60)
    local.wait_healthy("api",180)
    need(preflight(l,local,marker=True,api_started=True)==after,"protected continuation inputs changed after API start")
    check_lock()
    need(l.read_root(MARKER,4096,True)==mark,"continuation marker changed")
    local.verify_database(pins)
    local.docker("start",ids["customer"],timeout=60)
    local.wait_healthy("customer",180)
    need(preflight(l,local,marker=True,full=True)==after,"protected continuation inputs changed after customer start")
    check_lock()
    local.verify_database(pins)
    verify_db(l,local,ids,pins,True)
    local.health()
    need(l.read_root(CONSUMED,4096,True)==after["consumed"] and
         l.read_root(INTENT,32768,True)==after["qraw"] and l.read_root(MARKER,4096,True)==mark,
         "historical custody changed")
    print("POS_POSTSETUP_CONTINUATION=LOCAL_PASS; ORIGINAL_CONSUMED_AND_RUNTIME_IDS=UNCHANGED; PAYMENT_DISABLED; PEER_LAN_PROBE=NOT_EXECUTED; INDEPENDENT_STAGE_RESULT=PENDING; PRODUCTION_MUTATION=NONE",flush=True)


def main():
    need(os.geteuid()==0,"local root operator only")
    os.umask(0o077)
    l=load_launcher()
    l.root_dir(ROOT,True)
    need(not os.path.lexists(MARKER),"continuation previously started; no retry or cleanup")
    fd=os.open(LOCK,os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    with os.fdopen(fd,"rb+") as lk:
        s=os.fstat(lk.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and
             stat.S_IMODE(s.st_mode)==0o600,"unsafe existing lock")
        fcntl.flock(lk,fcntl.LOCK_EX|fcntl.LOCK_NB)
        need(not os.path.lexists(MARKER),"continuation previously started; no retry or cleanup")
        l.root_dir(Path("/run"))
        with tempfile.TemporaryDirectory(prefix="rcat-pos-postsetup-",dir="/run") as tmp:
            execute(l,l.Local(Path(tmp)),s)
    return 0


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        # A caller executing this via pinned package must use equivalent
        # sanitization; never emit raw SQL, stderr, credentials or tracebacks.
        reason=str(error) if type(error) is Refused else type(error).__name__
        print("POS_POSTSETUP_CONTINUATION=STOP; DO_NOT_RETRY_OR_CLEAN_UP; "+reason,flush=True)
        raise SystemExit(1) from None
