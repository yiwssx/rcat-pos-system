#!/usr/bin/env python3
"""One-shot local root launcher for the fixed isolated POS nonpayment Stage.

No issue/remote request interface, no publisher credential, no update/rollback,
no cleanup/retry. All inputs must have been independently installed and admitted
by a local root operator; this launcher does not create or authorize them.
"""
from __future__ import annotations
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path("/etc/rcat-pos-nonpayment-stage")
SOURCE = Path("/opt/rcat-pos-nonpayment-stage/source")
PROJECT = "rcat-pos-nonpayment-stage"
MANIFEST = SOURCE / "infra/onprem/nonpayment/compose.json"
CHECKER = SOURCE / "scripts/ops/onprem-nonpayment-stage.py"
CACHE_HELPER = SOURCE / "scripts/ops/pos_cache_intake.py"
SOURCE_SHA = "58ae71c4df552860357cc73c170da16319ad787c"
ARTIFACT_SOURCE = "f63d83f93856bdc0b1aac156d4cc3244f4bf2dfa"
SOURCE_MANIFEST_SHA256 = "c48ae849df282974e9e309951eb902e072b2692c0dab00dd959a6c253cb0adec"
IMAGE_DIGESTS = {
    "api":"sha256:a7115a4b84a25135353d8819c5746ace1b5b6dbc79c9ac6d797bff9d3e2c4fb2",
    "customer":"sha256:90f269e0b2164ceffb78c186d9dde0c2e10ea4d2fef756b1bb53a2ac9a58513a",
    "merchant":"sha256:1f1c39dd68e32a1ce6dabf2a6d4ec281ccbcd324163cb5525098ef3d37d5aa6f",
    "admin":"sha256:a4b3cbf7425150e2cc66e330961f66fb4b284104dd63d8c3e9794712ea8cffde",
    "postgres":"sha256:aa6cb33cf4c19c765cefcf48d96176258800870a9a1e930ad126200f9d825139",
    "setup":"sha256:5264710be20f409750ac6dc4e5706dcef929c87e241605463f0f9aefa932a8d9",
}
APP_COMPONENTS = ("api","customer","merchant","admin")
RUNTIME = ("api","customer","postgres","setup")
NETWORKS = {
    "app_private": (PROJECT+"_app_private", True, {"api","customer"}),
    "database_private": (PROJECT+"_database_private", True, {"postgres","api"}),
    "customer_loopback": (PROJECT+"_customer_loopback", False, {"customer"}),
}
VOLUME = PROJECT+"_postgres_data"
HEX = re.compile(r"[0-9a-f]{64}\Z")
MIGRATION = re.compile(r"db/migrations/[0-9]{3}_[a-z0-9_]+\.sql\Z")
REQUIRED_SOURCE = {"infra/onprem/nonpayment/compose.json",
                   "infra/onprem/nonpayment/bootstrap.sh",
                   "scripts/db/migrate.sh", "scripts/ops/onprem-nonpayment-stage.py"}
META_FILES = {f"{x}-{y}.json" for x in RUNTIME for y in ("index","manifest","config")}
BUNDLE_FILES = {f"{x}-attestation.jsonl" for x in APP_COMPONENTS}
# Exact custody from the independently verified signed-release evidence in
# Deployment Control #75 comment 7270045966, and separately verified OCI chains
# #7287406556 / actual Host admission #7295590189. Do not mint a new cryptographic
# result or re-pull these exact signed subjects at first install.
PROVENANCE_EVIDENCE = 7270045966
CACHE_HELPER_SHA256 = "757e76547b7683089d9ec09be974622a120f7ece2005b1de0aaa2a25f148662a"
EVIDENCE_PINS = {
    "admin-attestation.jsonl": "5322642ba68825d81676fcceca0092b4c79ebddac671ef53cca9edd5a670f074",
    "api-attestation.jsonl": "02bbb9e1ad2720598d1abe244244b155f9c630c53447cf74db1a13681661f372",
    "api-config.json": "bd19df1608f4b37ee749576e4fa247963f37a207676b6e2343cae9f965764fbb",
    "api-index.json": "a7115a4b84a25135353d8819c5746ace1b5b6dbc79c9ac6d797bff9d3e2c4fb2",
    "api-manifest.json": "d8e7d4da412a48f55aa776312600491743031e42f1fe1a924beda328e6958c93",
    "customer-attestation.jsonl": "774dc319ba4d05a8dbfca99dc2998ab4bf41228ff538a6ec9b0f0d214414681c",
    "customer-config.json": "2044f27fae53ba07731e78c6a1b6fa7db39dbebc8a3f5306ef90e1bfbd538494",
    "customer-index.json": "90f269e0b2164ceffb78c186d9dde0c2e10ea4d2fef756b1bb53a2ac9a58513a",
    "customer-manifest.json": "447f33d56bcf825f980688d4c6fdc6ed82557d347a9ebc78146648899bc014fa",
    "merchant-attestation.jsonl": "018ff30b222eb279ad90a0117d33339cb2c9cd36d79671965e5ef17c2429a9b6",
    "postgres-config.json": "4278d7b1e3deb3193ddc803158f6532963f059fc25a2eefaee4b5a9e71741873",
    "postgres-index.json": "aa6cb33cf4c19c765cefcf48d96176258800870a9a1e930ad126200f9d825139",
    "postgres-manifest.json": "ac838714b7d794185a866e5a6b479b954e7d8a070568aa0acac6fe07c3070bf5",
    "setup-config.json": "cadebe7c08430c896edac883fa92f8de2c36e330805e770fbee8a7eae13f144f",
    "setup-index.json": "5264710be20f409750ac6dc4e5706dcef929c87e241605463f0f9aefa932a8d9",
    "setup-manifest.json": "5983db9a9c6ad225a48a46cfe2e03e6680b1826662befd0465eb05b34cb1c64e",
}
BASE_ENV = {"PATH":"/usr/sbin:/usr/bin:/sbin:/bin","LANG":"C","LC_ALL":"C"}
# Exact values and request-specific hashes are independently authorized by the
# local root operator. There are no request-provided paths or command templates.
INTENT_FIELDS = {"schema","component","action","machine_id","request_id","not_after",
                 "source_commit","artifact_source_commit","digests","source_manifest_sha256",
                 "cache_helper_sha256","config_sha256","db_secret_sha256","evidence_sha256",
                 "provenance_evidence"}


class Refused(ValueError):
    pass


def need(condition, reason):
    if not condition:
        raise Refused(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def unique(pairs):
    result = {}
    for key,value in pairs:
        need(key not in result, "duplicate JSON field")
        result[key]=value
    return result


def jsonobj(raw):
    result=json.loads(raw, object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(Refused("nonfinite JSON value")))
    need(type(result) is dict,"expected JSON object")
    return result


def read_root(path: Path, maximum: int, private=False) -> bytes:
    """Bounded no-follow reads through verified root-owned ancestors."""
    need(path.is_absolute(), "nonabsolute protected path")
    base=os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC
    fd=os.open("/",base|os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            nextfd=os.open(part,base|os.O_DIRECTORY,dir_fd=fd)
            os.close(fd)
            fd=nextfd
            info=os.fstat(fd)
            need(info.st_uid==0 and not info.st_mode&0o022,"unsafe protected directory")
        if private:
            need(stat.S_IMODE(os.fstat(fd).st_mode)==0o700,"protected directory must be private")
        with os.fdopen(os.open(path.name,base|os.O_NONBLOCK,dir_fd=fd),"rb") as f:
            s=os.fstat(f.fileno())
            need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and
                 not s.st_mode&0o022 and (not private or stat.S_IMODE(s.st_mode)==0o600) and
                 0<s.st_size<=maximum,"unsafe protected file")
            raw=f.read(maximum+1)
            after=os.fstat(f.fileno())
            need(len(raw)==s.st_size and (s.st_size,s.st_ctime_ns,s.st_mtime_ns)==
                 (after.st_size,after.st_ctime_ns,after.st_mtime_ns),"protected file changed")
            return raw
    finally:
        os.close(fd)


def root_dir(path, private=False):
    for p in (path,*path.parents):
        s=p.lstat()
        need(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022,"unsafe protected directory")
    if private:
        need(stat.S_IMODE(path.lstat().st_mode)==0o700,"directory must be private")


def machine_id():
    value=read_root(Path("/etc/machine-id"),128).decode("ascii").strip()
    need(re.fullmatch(r"[0-9a-f]{32}",value) is not None,"invalid machine identity")
    return value


def validate_intent(q, actual_machine, now, check_expiry=True):
    need(set(q)==INTENT_FIELDS and type(q["schema"]) is int and q["schema"]==1 and
         q["component"]==PROJECT and q["action"]=="first-install" and q["machine_id"]==actual_machine and
         q["source_commit"]==SOURCE_SHA and q["artifact_source_commit"]==ARTIFACT_SOURCE and
         q["digests"]==IMAGE_DIGESTS and isinstance(q["request_id"],str) and
         re.fullmatch(r"[0-9a-f]{32}",q["request_id"]) is not None and
         type(q["not_after"]) is int and (not check_expiry or now<=q["not_after"]<=now+1800),"invalid/expired local first-install intent")
    need(q["source_manifest_sha256"]==SOURCE_MANIFEST_SHA256 and
         q["cache_helper_sha256"]==CACHE_HELPER_SHA256 and
         q["provenance_evidence"]==PROVENANCE_EVIDENCE,
         "source, helper or accepted provenance pin differs")
    for k in ("source_manifest_sha256","cache_helper_sha256","config_sha256","db_secret_sha256"):
        need(isinstance(q[k],str) and HEX.fullmatch(q[k]) is not None,"invalid protected input digest")
    ev=q["evidence_sha256"]
    need(ev==EVIDENCE_PINS,"protected evidence differs from exact admitted bytes")


def source_pins(raw):
    need(sha(raw)==SOURCE_MANIFEST_SHA256,"reviewed source declaration mismatch")
    obj=jsonobj(raw)
    need(obj["schema"]==1 and obj["repository"]=="yiwssx/rcat-pos-system" and
         obj["reviewed_source_sha"]==SOURCE_SHA and obj["signed_release_source_sha"]==ARTIFACT_SOURCE and
         obj["db_migrations_git_tree_sha1"]=="e696a4e58116c4e940c7037546721ff80dc5201a" and
         obj["file_count"]==58 and obj["migration_count"]==54 and
         obj["unchanged_from_signed_source_count"]==56 and len(obj["files"])==58,
         "exact reviewed source declaration required")
    pins={}
    for entry in obj["files"]:
        n=entry["path"]
        need(n not in pins and entry["mode"]=="100644" and
             entry["unchanged_from_signed_source"] is (n not in ("scripts/ops/onprem-nonpayment-stage.py","infra/onprem/nonpayment/compose.json")),
             "source entry mismatch")
        pins[n]=entry["sha256"]
    return pins


def check_source(pins):
    """Pin complete migration mount (no extra file/dir), manifest, guard, scripts."""
    need(type(pins) is dict and set(pins)-REQUIRED_SOURCE and REQUIRED_SOURCE<=set(pins),"incomplete source pins")
    names=set(pins)-REQUIRED_SOURCE
    need(len(names)==54 and all(MIGRATION.fullmatch(n) for n in names) and
         {int(n.split("/")[-1][:3]) for n in names}==set(range(1,55)),"migration set mismatch")
    root_dir(SOURCE)
    root_dir(SOURCE/"db/migrations")
    observed={"db/migrations/"+p.name for p in (SOURCE/"db/migrations").iterdir()}
    need(observed==names,"migration mount tree drift")
    out={}
    for n,digest in pins.items():
        need(isinstance(digest,str) and HEX.fullmatch(digest),"invalid source pin")
        raw=read_root(SOURCE/n,2*1024*1024)
        need(sha(raw)==digest,"reviewed source bytes changed")
        out[n]=raw
    return out


def trusted_code(raw, name):
    g={"__name__":name,"__file__":str(SOURCE/"scripts/ops"/(name+".py"))}
    exec(compile(raw,g["__file__"],"exec"),g)
    return g


def safe_system_file(path):
    root_dir(path.parent)
    s=path.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022 and s.st_mode&0o100,"unsafe system executable")


def run(argv, env, timeout=60, command_input=None):
    # stdout is used only internally; stderr, command, credentials and raw
    # Docker/DB output are never forwarded to operator logs.
    p=subprocess.run(argv,env=env,cwd="/",input=command_input,stdout=subprocess.PIPE,
                     stderr=subprocess.DEVNULL,stdin=subprocess.DEVNULL if command_input is None else None,timeout=timeout,check=False)
    need(p.returncode==0,"fixed command failed")
    need(len(p.stdout)<=8*1024*1024,"oversized command result")
    return p.stdout


def validate_evidence(evidence):
    need(set(evidence)==set(EVIDENCE_PINS) and
         {name:sha(raw) for name,raw in evidence.items()}==EVIDENCE_PINS,
         "accepted provenance custody differs")


def fixed_environment(rendered, evidence):
    """Expected effective Docker env and default command from exact image config."""
    services = jsonobj(rendered)["services"]
    out = {}
    for name in RUNTIME:
        cfg = jsonobj(evidence[name+"-config.json"])["config"]
        env = dict(v.split("=",1) for v in cfg.get("Env",[]))
        env.update(services[name].get("environment",{}))
        # Compose non-null entrypoint deliberately overrides the image entrypoint
        # and ignores its default CMD.
        out[name] = {"env":env,"entrypoint":services[name].get("entrypoint") or cfg.get("Entrypoint"),
                     "cmd":None if services[name].get("entrypoint") else cfg.get("Cmd"),
                     "user":cfg.get("User") or "", "working_dir":cfg.get("WorkingDir") or ""}
    return out


def host_enrollment(cache):
    # Reuse the locally enrolled machine and actual daemon/platform guard from
    # the already accepted exact cache helper; no pull operation.
    cache["_guard_host"](0)
    available = None
    for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
        if line.startswith("MemAvailable:"):
            available = int(line.split()[1])
    need(available is not None and available>=2*1024*1024,"insufficient present memory headroom")


def bridge_policy(flags, cfg):
    """Refuse explicit unsafe direct-routing or firewall settings. Not a peer-LAN proof."""
    need(cfg.get("allow-direct-routing",False) is False and
         cfg.get("iptables",True) is True and cfg.get("ip6tables",True) is True,
         "daemon direct routing or disabled firewall policy")
    for i,flag in enumerate(flags):
        if flag == "--config-file":
            need(i+1<len(flags) and flags[i+1]=="/etc/docker/daemon.json","unknown daemon config location")
        elif flag.startswith("--config-file="):
            need(flag=="--config-file=/etc/docker/daemon.json","unknown daemon config location")
        elif flag=="--allow-direct-routing" or flag.startswith("--allow-direct-routing="):
            need(flag=="--allow-direct-routing=false","explicit daemon direct routing")
        elif flag.startswith(("--iptables=","--ip6tables=")):
            need(flag in ("--iptables=true","--ip6tables=true"),"daemon firewall disabled")


def check_bridge_policy(cache):
    # Inspect only fixed systemd rootful daemon and known config; no credentials
    # or command lines appear in output. This is not a firewall change.
    status, info=cache["_get_local"](cache["API"]+"/info")
    need(status==200 and info.get("FirewallBackend",{}).get("Driver") in ("iptables","nftables"),
         "Docker firewall backend unavailable")
    env={**BASE_ENV,"HOME":"/nonexistent"}
    pid=run(["/usr/bin/systemctl","show","docker.service","--property=MainPID","--value"],env).decode().strip()
    need(re.fullmatch(r"[1-9][0-9]{0,9}",pid) is not None,"rootful daemon PID unavailable")
    process=Path("/proc")/pid
    need(process.stat().st_uid==0 and Path(os.readlink(process/"exe")).name=="dockerd",
         "unexpected daemon process")
    with (process/"cmdline").open("rb") as f:
        data=f.read(65537)
    need(0<len(data)<=65536 and data.endswith(b"\0"),"daemon command unavailable")
    flags=data[:-1].decode("utf8").split("\0")[1:]
    location=Path("/etc/docker/daemon.json")
    cfg=jsonobj(read_root(location,256*1024)) if os.path.lexists(location) else {}
    bridge_policy(flags,cfg)


class Local:
    def __init__(self,work):
        self.env={**BASE_ENV,"HOME":str(work),"DOCKER_CONFIG":str(work)}
        safe_system_file(Path("/usr/bin/docker"))
        s=Path("/var/run/docker.sock").stat()
        need(stat.S_ISSOCK(s.st_mode) and s.st_uid==0,"local daemon identity unavailable")
    def docker(self,*args,timeout=60,command_input=None):
        return run(["/usr/bin/docker","--host","unix:///var/run/docker.sock",*args],
                   self.env,timeout,command_input)
    def compose(self,*args,timeout=60):
        return self.docker("compose","--project-name",PROJECT,"--project-directory",str(SOURCE),
                           "--env-file",str(ROOT/"stage.env"),"-f",str(MANIFEST),
                           "--profile","setup",*args,timeout=timeout)
    def names(self,category):
        if category=="container":
            return self.docker("ps","-a","--format","{{.Names}}").decode().splitlines()
        return self.docker(category,"ls","--format","{{.Name}}").decode().splitlines()
    def inspect(self,kind,ident):
        value=json.loads(self.docker(kind,"inspect",ident),object_pairs_hook=unique)
        need(type(value) is list and len(value)==1 and type(value[0]) is dict,"unexpected inspect result")
        return value[0]
    def clear(self):
        need(not any(x.startswith(PROJECT+"-") or x.startswith(PROJECT+"_") for x in self.names("container")) and
             not any(x.startswith(PROJECT+"_") for x in self.names("network")) and
             not any(x.startswith(PROJECT+"_") for x in self.names("volume")),"existing dedicated Docker resource")
        for args in (("ps","-a"),("network","ls"),("volume","ls")):
            need(not self.docker(*args,"--filter","label=com.docker.compose.project="+PROJECT,"-q").strip(),
                 "dedicated project label collision")
        # Existing containers (including stopped) can reserve a port without a socket listener.
        ids=self.docker("ps","-aq").decode().splitlines()
        for n in ids:
            need(re.fullmatch(r"[0-9a-f]{12,64}",n) is not None,"invalid Docker identity")
        for start in range(0,len(ids),50):
            values=self.docker("inspect","--format","{{json .HostConfig.PortBindings}}",*ids[start:start+50]).splitlines()
            need(len(values)==len(ids[start:start+50]),"ambiguous Docker inventory")
            for value in values:
                for entries in (json.loads(value) or {}).values():
                    need(not any(d.get("HostPort")=="11990" for d in entries or []),"Docker reserved port")
        for family,addr in ((socket.AF_INET,("0.0.0.0",11990)),(socket.AF_INET6,("::",11990))):
            with socket.socket(family,socket.SOCK_STREAM) as listener:
                if family==socket.AF_INET6:
                    listener.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,1)
                listener.bind(addr)

    def wait_healthy(self,service,seconds):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            c=self.inspect("container",PROJECT+"-"+service+"-1")
            need(c["State"]["Running"],"target service not running")
            h=c["State"]["Health"]["Status"]
            if h=="healthy": return
            need(h=="starting","target service health unavailable")
            time.sleep(2)
        raise Refused("target service readiness deadline")

    def wait_setup(self):
        deadline=time.monotonic()+300
        while time.monotonic()<deadline:
            c=self.inspect("container",PROJECT+"-setup-1")
            state=c["State"]
            if state["Status"]=="exited":
                need(state["ExitCode"]==0 and not state["OOMKilled"],"one-shot setup failed")
                return
            need(state["Status"]=="running" and state["Running"],"setup state mismatch")
            time.sleep(2)
        raise Refused("one-shot setup deadline")

    def verify_resources(self,images,effective,created=False):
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
                 (ns<=allowed if created else (ns==allowed or (service=="setup" and not ns))) and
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
            if created:
                need(i["State"]["Status"]=="created" and not i["State"]["Running"],"target auto-started or state changed")
            elif service=="setup":
                need(not i["State"]["Running"] and i["State"]["ExitCode"]==0,"setup did not succeed once")
            else:
                need(i["State"]["Running"] and i["State"]["Health"]["Status"]=="healthy","runtime health unavailable")
            ports=i["HostConfig"]["PortBindings"] or {}
            if service=="customer":
                need(ports=={"8080/tcp":[{"HostIp":"127.0.0.1","HostPort":"11990"}]},"customer port mismatch")
                if not created:
                    need(i["NetworkSettings"]["Ports"].get("8080/tcp")==ports["8080/tcp"],"customer live binding mismatch")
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
                else: raise Refused("unexpected runtime mount type")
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
                 (set(x["Containers"] or {}) <= {ids[s] for s in services|({"setup"} if key=="database_private" else set())}
                  if created else set(x["Containers"] or {})=={ids[s] for s in services}),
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
        return ids

    def verify_database(self,pins):
        # A real DB-side check, using only a fixed local SQL read. No new user,
        # Order, receiver or Payment creation; check exact migration checksums.
        sql="SELECT current_database(), current_user;"
        db=self.docker("exec","-i",PROJECT+"-postgres-1","psql","-X","-At","-v","ON_ERROR_STOP=1",
                       "-U","rcat_nonpayment_dba","-d","rcat_pos_nonpayment",command_input=sql.encode()).decode().strip()
        need(db=="rcat_pos_nonpayment|rcat_nonpayment_dba","DB identity mismatch")
        sql="SELECT version || '|' || checksum FROM rcat_migrations.applied ORDER BY version;"
        db=self.docker("exec","-i",PROJECT+"-postgres-1","psql","-X","-At","-v","ON_ERROR_STOP=1",
                       "-U","rcat_nonpayment_dba","-d","rcat_pos_nonpayment",command_input=sql.encode()).decode().splitlines()
        need(db==sorted(n.split("/")[-1]+"|"+p for n,p in pins.items() if MIGRATION.fullmatch(n)),
             "DB migration ledger mismatch")
        sql="""SELECT (
          (SELECT count(*) FROM rcat.users)+(SELECT count(*) FROM rcat_private.auth_sessions)+
          (SELECT count(*) FROM rcat_private.google_identities)+(SELECT count(*) FROM rcat_private.platform_accounts)+
          (SELECT count(*) FROM rcat.orders)+(SELECT count(*) FROM rcat.payment_requests)+
          (SELECT count(*) FROM rcat.payment_slip_evidence)+(SELECT count(*) FROM rcat.store_promptpay_receivers)+
          (SELECT count(*) FROM rcat_private.payment_web_policy WHERE approved));"""
        db=self.docker("exec","-i",PROJECT+"-postgres-1","psql","-X","-At","-v","ON_ERROR_STOP=1",
                       "-U","rcat_nonpayment_dba","-d","rcat_pos_nonpayment",command_input=sql.encode()).decode().strip()
        need(db=="0","nonpayment DB safety mismatch")
        sql="""SELECT ((SELECT count(*) FROM rcat.tenants)=1 AND
          (SELECT count(*) FROM rcat.stores)=1 AND
          (SELECT count(*) FROM rcat.menu_categories)=1 AND
          (SELECT count(*) FROM rcat.menu_products)=1 AND
          EXISTS (SELECT 1 FROM rcat.tenants WHERE id='78000000-0000-4000-8000-000000000001') AND
          EXISTS (SELECT 1 FROM rcat.stores WHERE id='78000000-0000-4000-8000-000000000002'
            AND tenant_id='78000000-0000-4000-8000-000000000001') AND
          EXISTS (SELECT 1 FROM rcat.menu_products WHERE tenant_id='78000000-0000-4000-8000-000000000001'
            AND store_id='78000000-0000-4000-8000-000000000002' AND name='Synthetic Item' AND price_satang=100) AND
          (SELECT count(*) FROM pg_roles WHERE rolname IN ('rcat_nonpayment_auth','rcat_nonpayment_tenant')
           AND rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole
           AND NOT rolreplication AND NOT rolbypassrls)=2 AND
          pg_has_role('rcat_nonpayment_auth','rcat_auth','MEMBER') AND
          pg_has_role('rcat_nonpayment_tenant','rcat_app','MEMBER'));"""
        db=self.docker("exec","-i",PROJECT+"-postgres-1","psql","-X","-At","-v","ON_ERROR_STOP=1",
                       "-U","rcat_nonpayment_dba","-d","rcat_pos_nonpayment",command_input=sql.encode()).decode().strip()
        need(db=="t","synthetic catalog or restricted-role proof mismatch")

    def health(self):
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs):
                return None
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
        with opener.open("http://127.0.0.1:11990/api/ready",timeout=3) as response:
            need(response.status==200 and response.geturl()=="http://127.0.0.1:11990/api/ready","ready endpoint mismatch")
            value=jsonobj(response.read(65537))
            need(value=={"status":"ready","service":"rcat-pos-api","paymentEnabled":False,"productionReady":False},"payment-disabled readiness not proven")
        with opener.open("http://127.0.0.1:11990/api/health",timeout=3) as response:
            need(response.status==200 and response.geturl()=="http://127.0.0.1:11990/api/health","liveness endpoint mismatch")
            value=jsonobj(response.read(65537))
            need(value.get("service")=="rcat-pos-api" and value.get("healthy") is True and
                 value.get("paymentEnabled") is False and value.get("productionReady") is False,
                 "payment-disabled liveness not proven")
        with opener.open("http://127.0.0.1:11990/",timeout=3) as response:
            page=response.read(1024)
            need(response.status==200 and response.geturl()=="http://127.0.0.1:11990/" and
                 "text/html" in response.headers.get("Content-Type","") and b"<!doctype html" in page.lower(),
                 "Customer local frontend response mismatch")
        # Check non-loopback host addresses separately from Compose's binding.
        raw=run(["/usr/sbin/ip","-j","addr","show"],self.env)
        for interface in json.loads(raw):
            for addr in interface.get("addr_info",[]):
                if addr.get("family") not in ("inet","inet6") or addr.get("scope")!="global":continue
                try:
                    with socket.create_connection((addr["local"],11990),timeout=1):
                        raise Refused("non-loopback port reachable")
                except (ConnectionRefusedError,TimeoutError):
                    pass


def write_exclusive(path,raw):
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600),"wb") as f:
        f.write(raw);f.flush();os.fsync(f.fileno())
    dfd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(dfd)
    finally:os.close(dfd)


def launch(local, images, pins, effective, qraw, request_id):
    volumes_before=set(local.names("volume"))
    # Consume once before any Docker command that can create a target resource.
    write_exclusive(ROOT/"first-install-consumed.json",json.dumps({"intent_sha256":sha(qraw),
        "request_id":request_id,"state":"STARTED_NO_RETRY","source_commit":SOURCE_SHA},
        sort_keys=True).encode()+b"\n")
    print("NONPAYMENT_FIRST_INSTALL_INTENT=CONSUMED",flush=True)
    # Create but do not start. Verify mounts, flags, names, identities,
    # configured network and volume isolation before any target code executes.
    local.compose("create","--no-recreate","--no-build","--pull","never",
                  "postgres","setup","api","customer",timeout=150)
    ids=local.verify_resources(images,effective,created=True)
    need(set(local.names("volume"))-volumes_before=={VOLUME},
         "unexpected new volume; no target start")
    print("NONPAYMENT_CREATED_RESOURCES=PASS; TARGET_CODE_NOT_STARTED",flush=True)
    local.docker("start",ids["postgres"],timeout=60)
    local.wait_healthy("postgres",180)
    local.docker("start",ids["setup"],timeout=60)
    local.wait_setup()
    local.verify_database(pins)
    local.docker("start",ids["api"],timeout=60)
    local.wait_healthy("api",180)
    local.docker("start",ids["customer"],timeout=60)
    local.wait_healthy("customer",180)
    need(local.verify_resources(images,effective)==ids,"runtime container identity changed")
    local.verify_database(pins)
    local.health()


def expected_consumed(qraw, q):
    return {"intent_sha256":sha(qraw),"request_id":q["request_id"],
            "state":"STARTED_NO_RETRY","source_commit":SOURCE_SHA}


def main():
    need(os.geteuid()==0 and sys.argv[1:] in (["first-install"],["verify-current"]) and
         Path(__file__).resolve()==SOURCE/"scripts/ops/onprem-nonpayment-first-install.py",
         "local root fixed entrypoint only")
    os.umask(0o077)
    root_dir(ROOT,True)
    verify_only=sys.argv[1]=="verify-current"
    if not verify_only:
        need(not os.path.lexists(ROOT/"first-install-consumed.json"),"previous intent consumed; stop")
    lock=os.open(ROOT/"first-install.lock",os.O_RDWR|(0 if verify_only else os.O_CREAT)|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    with os.fdopen(lock,"rb+") as lk:
        s=os.fstat(lk.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and
             stat.S_IMODE(s.st_mode)==0o600,"unsafe first-install lock")
        fcntl.flock(lk,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not verify_only:
            need(not os.path.lexists(ROOT/"first-install-consumed.json"),"previous intent consumed; stop")
        qraw=read_root(ROOT/"first-install-intent.json",32768,True)
        q=jsonobj(qraw)
        validate_intent(q,machine_id(),int(time.time()),check_expiry=not verify_only)
        if verify_only:
            need(jsonobj(read_root(ROOT/"first-install-consumed.json",4096,True)) == expected_consumed(qraw,q),
                 "consumed install identity mismatch")
        pinsraw=read_root(ROOT/"source-manifest.json",32768,True)
        need(sha(pinsraw)==q["source_manifest_sha256"],"source pin declaration mismatch")
        pins=source_pins(pinsraw)
        source=check_source(pins)
        helper=read_root(CACHE_HELPER,256*1024)
        need(sha(helper)==q["cache_helper_sha256"],"cache helper mismatch")
        root_dir(ROOT/"oci-metadata",True)
        evidence={}
        need({p.name for p in (ROOT/"oci-metadata").iterdir()}==META_FILES|BUNDLE_FILES,
             "exact OCI evidence set required")
        for name,h in q["evidence_sha256"].items():
            raw=read_root(ROOT/"oci-metadata"/name,4*1024*1024,True)
            need(sha(raw)==h,"OCI evidence bytes mismatch")
            evidence[name]=raw
        config=read_root(ROOT/"stage.env",8192,True)
        db=read_root(ROOT/"db-password",65,True)
        need(sha(config)==q["config_sha256"] and sha(db)==q["db_secret_sha256"],"protected config drift")
        guard=trusted_code(source["scripts/ops/onprem-nonpayment-stage.py"],"nonpayment_guard")
        cfg=guard["parse_config"](config,db)
        for k in RUNTIME:
            need(cfg["RCAT_NONPAYMENT_"+k.upper()+"_DIGEST"]==IMAGE_DIGESTS[k],"config digest differs from admitted release")
        cache=trusted_code(helper,"pos_cache_intake")
        with tempfile.TemporaryDirectory(prefix="local-first-install-",dir=ROOT) as temp:
            work=Path(temp)
            local=Local(work)
            if not verify_only:
                local.clear()
                host_enrollment(cache)
            else:
                cache["_guard_host"](0)
            check_bridge_policy(cache)
            validate_evidence(evidence)
            metadata=ROOT/"oci-metadata"
            images=cache["inspect_cache"](metadata)
            need(set(images)==set(RUNTIME) and all(images[k]["index"]==IMAGE_DIGESTS[k] for k in RUNTIME),"cache identity mismatch")
            rendered=local.compose("config","--format","json")
            guard["validate_rendered_config"](source["infra/onprem/nonpayment/compose.json"],config,db,rendered)
            effective=fixed_environment(rendered,evidence)
            # Recheck protected live paths before the first mutation.
            validate_intent(q,machine_id(),int(time.time()),check_expiry=not verify_only)
            need(read_root(ROOT/"first-install-intent.json",32768,True)==qraw and
                 read_root(ROOT/"stage.env",8192,True)==config and read_root(ROOT/"db-password",65,True)==db and
                 check_source(pins)==source,"first-install inputs drifted")
            need(cache["inspect_cache"](metadata)==images,"cache drift at verification boundary")
            if verify_only:
                local.verify_resources(images,effective)
                local.verify_database(pins)
                local.health()
                need(jsonobj(read_root(ROOT/"first-install-consumed.json",4096,True)) == expected_consumed(qraw,q),
                     "consumed install identity changed")
                print(json.dumps({"component":PROJECT,"status":"passed","source_commit":SOURCE_SHA,
                    "artifact_source_commit":ARTIFACT_SOURCE,"api_index":IMAGE_DIGESTS["api"],
                    "customer_index":IMAGE_DIGESTS["customer"],"postgres_index":IMAGE_DIGESTS["postgres"],
                    "setup_index":IMAGE_DIGESTS["setup"],"runtime_identity_verified":True,
                    "health_verified":True,"database_identity_verified":True,"payment_enabled":False,
                    "deployment_executed":False,"peer_lan_probe_executed":False,
                    "production_execution_enabled":False},sort_keys=True,separators=(",",":")))
            else:
                check_bridge_policy(cache)
                local.clear()
                launch(local,images,pins,effective,qraw,q["request_id"])
                print("NONPAYMENT_FIRST_INSTALL=LOCAL_PASS; SIGNED_CUSTODY_REUSED; CACHE_REVALIDATED; PAYMENT_DISABLED; PEER_LAN_PROBE=NOT_EXECUTED; INDEPENDENT_STAGE_RESULT=PENDING; PRODUCTION_MUTATION=NONE")
    return 0


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        # Only locally authored reasons, never raw process output, protected
        # inputs, paths, traceback or SQL errors.
        reason = str(error) if type(error) is Refused else type(error).__name__
        print("NONPAYMENT_FIRST_INSTALL=STOP; DO_NOT_RETRY_OR_CLEAN_UP; "+reason,file=sys.stderr)
        raise SystemExit(1)
