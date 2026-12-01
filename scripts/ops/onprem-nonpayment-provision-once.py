"""Owner-operated one-time POS Nonpayment provision, no generic root actions.

Entry receives only the already SHA256-verified release ZIP in memory. Authorize
exact fixed source/runtime on the independently enrolled local Host at its tty.
No arbitrary destination, commands, upgrades, retry, cleanup, Payment or Production.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import tempfile
import time

LAUNCHER_NAME = "onprem-nonpayment-first-install.py"
LAUNCHER_SHA256 = "3d2178532bdc23421b95a24665266e03e85dbec20ccaffb6b5a6ef5d2d6b0dfe"
HELPER_SHA256 = "757e76547b7683089d9ec09be974622a120f7ece2005b1de0aaa2a25f148662a"
SOURCE_MANIFEST_SHA256 = "c48ae849df282974e9e309951eb902e072b2692c0dab00dd959a6c253cb0adec"
ENV = {"PATH":"/usr/sbin:/usr/bin:/sbin:/bin","LANG":"C","LC_ALL":"C","HOME":"/nonexistent"}
CONFIRMATION = "INSTALL POS NONPAYMENT 11990"

class BatchRefused(ValueError):
    pass

def need(ok, reason):
    if not ok:
        raise BatchRefused(reason)

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def checked(z, name, digest, maximum):
    item = z.getinfo(name)
    need(0 < item.file_size <= maximum and not item.is_dir(), "package entry size/type")
    raw=z.read(item)
    need(len(raw)==item.file_size and sha(raw)==digest,"package entry checksum mismatch")
    return raw

def module(name, raw):
    scope={"__name__":name,"__file__":name+".py"}
    exec(compile(raw,scope["__file__"],"exec"),scope)
    return scope

def package(z):
    need(len(z.infolist())==len(set(z.namelist())),"duplicate package entry")
    launcher=checked(z,LAUNCHER_NAME,LAUNCHER_SHA256,128*1024)
    launch=module("checked_pos_first_install",launcher)
    helper=checked(z,"pos_cache_intake.py",HELPER_SHA256,32768)
    manifest=checked(z,"source-manifest.json",SOURCE_MANIFEST_SHA256,32768)
    pins=launch["source_pins"](manifest)
    paths={f"source/{p}" for p in pins}
    evidence_names={f"metadata/{n}" for n in launch["META_FILES"]}|{f"attestations/{n}" for n in launch["BUNDLE_FILES"]}
    need(set(z.namelist())==paths|evidence_names|{"operator_batch.py",LAUNCHER_NAME,"pos_cache_intake.py",
         "source-manifest.json"},"package entries differ")
    source={n:checked(z,"source/"+n,h,2*1024*1024) for n,h in pins.items()}
    evidence={n:checked(z,("metadata/" if n in launch["META_FILES"] else "attestations/")+n,h,4*1024*1024)
              for n,h in launch["EVIDENCE_PINS"].items()}
    launch["validate_evidence"](evidence)
    return launch,launcher,helper,manifest,pins,source,evidence

def write_new(path, raw, mode):
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,mode),"wb") as f:
        os.fchmod(f.fileno(),mode)
        f.write(raw);f.flush();os.fsync(f.fileno())
    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)

def make_dir(path, mode):
    path.mkdir(mode=mode)
    os.chmod(path,mode)
    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)

def tree_parents(root, dest, mode=0o755):
    need(root in dest.parents,"invalid source destination")
    for part in reversed(dest.relative_to(root).parents):
        if part==Path("."):
            continue
        p=root/part
        if not p.exists():
            make_dir(p,mode)
        s=p.lstat()
        need(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and s.st_mode&0o022==0,"unsafe source directory")

def local_authorization(launch):
    # sudo heredoc runs as root; the actual administrator must separately
    # confirm at the controlling terminal, not via Issue content or stdin.
    with os.fdopen(os.open("/dev/tty",os.O_WRONLY|os.O_NOCTTY|os.O_CLOEXEC),"w",buffering=1) as writer, \
         os.fdopen(os.open("/dev/tty",os.O_RDONLY|os.O_NOCTTY|os.O_CLOEXEC),"r") as reader:
        writer.write("Confirmed enrolled local RCAT target.\n"
                  "Fixed signed release source: "+launch["ARTIFACT_SOURCE"]+"\n"
                  "Reviewed source: "+launch["SOURCE_SHA"]+"\n"
                  "Existing independent provenance evidence #"+str(launch["PROVENANCE_EVIDENCE"])+"\n"
                  "Isolated synthetic DB and loopback :11990 only; no payment/Production.\n"
                  "Type "+CONFIRMATION+": ")
        writer.flush()
        need(reader.readline(128)==CONFIRMATION+"\n","local first-install approval not granted")

def provision(launch,launcher,helper,manifest,pins,source,evidence):
    root, src = launch["ROOT"], launch["SOURCE"]
    for parent in (root.parent,src.parent.parent,Path("/run")):
        launch["root_dir"](parent)
    need(not os.path.lexists(root) and not os.path.lexists(src.parent),
         "dedicated POS target already exists; no retry or cleanup")
    cache=module("checked_cache",helper)
    launch["host_enrollment"](cache)
    launch["check_bridge_policy"](cache)
    # Checked exact bytes, local daemon and no resource collision before
    # authorization and creation; revalidate immediately before mutation.
    # This call reads cache metadata from known bytes only and never pulls.
    with tempfile.TemporaryDirectory(prefix="rcat-pos-first-gate-",dir="/run") as temp:
        work=Path(temp)
        local=launch["Local"](work)
        local.clear()
        images=cache["validate_metadata"]({k:evidence[k] for k in launch["META_FILES"]})
        need(all(cache["_inspect"](k,v) for k,v in images.items()),"exact POS cache unavailable")
        machine=launch["machine_id"]()
        local_authorization(launch)
        need(launch["machine_id"]()==machine,"target identity changed")
        need(not os.path.lexists(root) and not os.path.lexists(src.parent),
             "dedicated POS target collision")
        launch["host_enrollment"](cache)
        launch["check_bridge_policy"](cache)
        local.clear()
        need(all(cache["_inspect"](k,v) for k,v in images.items()),"exact POS cache changed")
    # O_EXCL-equivalent mkdir and no overwrite. A partial setup is explicitly
    # preserved; no automatic retry if anything fails after this boundary.
    make_dir(root,0o700)
    make_dir(src.parent,0o755)
    make_dir(src,0o755)
    for name,raw in sorted(source.items()):
        dest=src/name
        tree_parents(src,dest)
        write_new(dest,raw,0o644)
    write_new(src/"scripts/ops"/LAUNCHER_NAME,launcher,0o644)
    write_new(src/"scripts/ops/pos_cache_intake.py",helper,0o644)
    write_new(root/"source-manifest.json",manifest,0o600)
    make_dir(root/"oci-metadata",0o700)
    for name,raw in sorted(evidence.items()):
        write_new(root/"oci-metadata"/name,raw,0o600)
    # Four distinct new credentials; never print or accept externally supplied values.
    passwords={n:secrets.token_hex(32) for n in ("AUTH_PASSWORD","TENANT_PASSWORD","PEPPER")}
    db=(secrets.token_hex(32)+"\n").encode("ascii")
    need(len(set(passwords.values())|{db.decode().strip()})==4,"independent generated secrets required")
    config={f"RCAT_NONPAYMENT_{k.upper()}_DIGEST":launch["IMAGE_DIGESTS"][k] for k in launch["RUNTIME"]}
    config.update({f"RCAT_NONPAYMENT_{k}":v for k,v in passwords.items()})
    raw=("".join(k+"="+v+"\n" for k,v in config.items())).encode("ascii")
    guard=module("checked_config",source["scripts/ops/onprem-nonpayment-stage.py"])
    guard["parse_config"](raw,db)
    write_new(root/"stage.env",raw,0o600)
    write_new(root/"db-password",db,0o600)
    need(launch["check_source"](pins)==source,"provisioned source differs")
    need(sha(launch["read_root"](src/"scripts/ops"/LAUNCHER_NAME,128*1024))==LAUNCHER_SHA256,
         "provisioned launcher bytes differ")
    intent={"schema":1,"component":launch["PROJECT"],"action":"first-install","machine_id":machine,
            "request_id":secrets.token_hex(16),"not_after":int(time.time())+1800,
            "source_commit":launch["SOURCE_SHA"],"artifact_source_commit":launch["ARTIFACT_SOURCE"],
            "digests":launch["IMAGE_DIGESTS"],"source_manifest_sha256":SOURCE_MANIFEST_SHA256,
            "cache_helper_sha256":HELPER_SHA256,"config_sha256":sha(raw),"db_secret_sha256":sha(db),
            "evidence_sha256":launch["EVIDENCE_PINS"],"provenance_evidence":launch["PROVENANCE_EVIDENCE"]}
    launch["validate_intent"](intent,machine,int(time.time()))
    write_new(root/"first-install-intent.json",
              json.dumps(intent,sort_keys=True,separators=(",",":")).encode()+b"\n",0o600)
    print("NONPAYMENT_PROVISION=PASS; EXACT_SOURCE_AND_CUSTODY=PASS; LOCAL_INTENT=ENROLLED",flush=True)
    # The fixed protected entrypoint revalidates all local inputs itself.
    # Output is authored/sanitized by pinned launcher; no raw child logs.
    p=subprocess.run(["/usr/bin/python3","-I","-B",str(src/"scripts/ops"/LAUNCHER_NAME),"first-install"],
                     env=ENV,cwd="/",stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                     timeout=1500,check=False,text=True)
    permitted={
        "NONPAYMENT_FIRST_INSTALL_INTENT=CONSUMED",
        "NONPAYMENT_CREATED_RESOURCES=PASS; TARGET_CODE_NOT_STARTED",
        "NONPAYMENT_FIRST_INSTALL=LOCAL_PASS; SIGNED_CUSTODY_REUSED; CACHE_REVALIDATED; PAYMENT_DISABLED; PEER_LAN_PROBE=NOT_EXECUTED; INDEPENDENT_STAGE_RESULT=PENDING; PRODUCTION_MUTATION=NONE",
    }
    lines=p.stdout.splitlines()
    need(all(x in permitted for x in lines),"unexpected first-install local output")
    for line in lines: print(line,flush=True)
    if p.returncode:
        # Only the pinned script's fixed class/reasons, not raw stderr.
        msg=p.stderr.strip()
        if re.fullmatch(r"NONPAYMENT_FIRST_INSTALL=STOP; DO_NOT_RETRY_OR_CLEAN_UP; [A-Za-z0-9 _;/.-]{1,160}",msg):
            print(msg,flush=True)
        raise BatchRefused("first-install refused; inspect dedicated consumed record")
    need(p.stderr=="" and len(lines)==3 and set(lines)==permitted,"incomplete first-install evidence")

def main(z):
    try:
        need(os.geteuid()==0,"local root operator only")
        os.umask(0o077)
        provision(*package(z))
    except Exception as error:
        reason=str(error) if type(error) is BatchRefused else type(error).__name__
        print("NONPAYMENT_BATCH=STOP; DO_NOT_RETRY_OR_CLEAN_UP; "+reason,flush=True)
        raise SystemExit(1)
