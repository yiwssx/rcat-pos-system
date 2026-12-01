"""Synthetic operator guard regression; no Docker daemon or real Host mutation."""
from contextlib import redirect_stdout
import copy
import hashlib
import io
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
L=runpy.run_path(ROOT/"scripts/ops/onprem-nonpayment-first-install.py")
W=runpy.run_path(ROOT/"scripts/ops/onprem-nonpayment-provision-once.py")
G=L["launch"].__globals__
P=L["PROJECT"]
REFUSAL=L["Refused"]

def intent():
    return {"schema":1,"component":P,"action":"first-install","machine_id":"a"*32,
            "request_id":"b"*32,"not_after":2000,"source_commit":L["SOURCE_SHA"],
            "artifact_source_commit":L["ARTIFACT_SOURCE"],"digests":L["IMAGE_DIGESTS"],
            "source_manifest_sha256":L["SOURCE_MANIFEST_SHA256"],"cache_helper_sha256":L["CACHE_HELPER_SHA256"],
            "config_sha256":"c"*64,"db_secret_sha256":"d"*64,"evidence_sha256":L["EVIDENCE_PINS"],
            "provenance_evidence":L["PROVENANCE_EVIDENCE"]}

class FakeLocal:
    def __init__(self,path,fail=None):
        self.path=path
        self.fail=fail
        self.events=[]
        self.ids={x:str(i)*64 for i,x in enumerate(L["RUNTIME"],1)}
        self.created=False
    def names(self,cat):
        return ([] if not self.created else [L["VOLUME"],"unrelated"] if self.fail=="volume" else [L["VOLUME"]])
    def compose(self,*args,timeout):
        assert (self.path/"first-install-consumed.json").is_file()
        self.events.append(("create",args))
        self.created=True
    def verify_resources(self,*args,created=False):
        self.events.append(("verify",created))
        if self.fail=="resources": raise REFUSAL("isolation")
        return self.ids
    def docker(self,*args,timeout):
        self.events.append(args)
    def wait_healthy(self,*args): self.events.append(("healthy",args))
    def wait_setup(self): self.events.append(("setup",))
    def verify_database(self,pins):
        self.events.append(("db",))
        if self.fail=="db": raise REFUSAL("DB")
    def health(self): self.events.append(("health",))

class GuardTests(unittest.TestCase):
    def test_exact_intent(self):
        q=intent()
        L["validate_intent"](q,"a"*32,1000)
        for k,v in [("machine_id","e"*32),("not_after",999),("not_after",2801),("source_commit","f"*40),
                    ("cache_helper_sha256","f"*64),("source_manifest_sha256","f"*64),
                    ("provenance_evidence",1),("evidence_sha256",{}),("action","deploy")]:
            bad=copy.deepcopy(q);bad[k]=v
            with self.subTest(k=k,v=v),self.assertRaises(REFUSAL):
                L["validate_intent"](bad,"a"*32,1000)
        bad=copy.deepcopy(q);bad["digests"]["api"]="sha256:"+"f"*64
        with self.assertRaises(REFUSAL): L["validate_intent"](bad,"a"*32,1000)
        L["validate_intent"](q,"a"*32,3000,check_expiry=False)
        self.assertEqual(L["expected_consumed"](b"q",q),{"intent_sha256":hashlib.sha256(b"q").hexdigest(),
                         "request_id":"b"*32,"state":"STARTED_NO_RETRY","source_commit":L["SOURCE_SHA"]})

    def test_reused_custody_exact(self):
        with self.assertRaises(REFUSAL): L["validate_evidence"]({})
        with self.assertRaises(REFUSAL):
            L["validate_evidence"]({k:b"forged" for k in L["EVIDENCE_PINS"]})
        self.assertEqual(W["LAUNCHER_SHA256"],hashlib.sha256((ROOT/"scripts/ops/onprem-nonpayment-first-install.py").read_bytes()).hexdigest())
        self.assertEqual(W["HELPER_SHA256"],L["CACHE_HELPER_SHA256"])
        self.assertEqual(W["SOURCE_MANIFEST_SHA256"],L["SOURCE_MANIFEST_SHA256"])

    def test_bridge_unsafe(self):
        L["bridge_policy"]([], {})
        L["bridge_policy"](["--config-file=/etc/docker/daemon.json","--iptables=true","--allow-direct-routing=false"],{})
        for args,cfg in [([],{"allow-direct-routing":True}),([],{"iptables":False}),([],{"ip6tables":False}),
                         (["--allow-direct-routing"],{}),(["--iptables=false"],{}),
                         (["--config-file","/tmp/elsewhere"],{}),(["--config-file=/tmp/elsewhere"],{})]:
            with self.subTest(args=args,cfg=cfg),self.assertRaises(REFUSAL): L["bridge_policy"](args,cfg)

    def test_first_install_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);local=FakeLocal(p)
            with patch.dict(G,{"ROOT":p}),redirect_stdout(io.StringIO()):
                L["launch"](local,{},{},{},b"q","b"*32)
            self.assertEqual(local.events[0],("create",("create","--no-recreate","--no-build","--pull","never",
                             "postgres","setup","api","customer")))
            self.assertEqual(local.events[1],("verify",True))
            self.assertEqual([e[1] for e in local.events if e[0]=="start"],
                             [local.ids[s] for s in ("postgres","setup","api","customer")])
            self.assertEqual(local.events[-3:],[("verify",False),("db",),("health",)])
            with patch.dict(G,{"ROOT":p}),self.assertRaises(FileExistsError),redirect_stdout(io.StringIO()):
                L["launch"](local,{},{},{},b"q","b"*32)

    def test_ambiguous_mutation_no_retry_or_cleanup(self):
        for failure in ("resources","volume","db"):
            with tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp);local=FakeLocal(p,fail=failure)
                with patch.dict(G,{"ROOT":p}),redirect_stdout(io.StringIO()),self.assertRaises(REFUSAL):
                    L["launch"](local,{},{},{},b"q","b"*32)
                self.assertTrue((p/"first-install-consumed.json").is_file())
                starts=[e[1] for e in local.events if e[0]=="start"]
                self.assertEqual(starts,[] if failure!="db" else [local.ids["postgres"],local.ids["setup"]])
                self.assertFalse(any(e[0] in ("rm","prune","down","stop") for e in local.events))

    def test_wrapper_exclusive_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"intent"
            W["write_new"](p,b"original",0o600)
            with self.assertRaises(FileExistsError): W["write_new"](p,b"overwrite",0o600)
            self.assertEqual(p.read_bytes(),b"original")
            self.assertEqual(p.stat().st_mode&0o777,0o600)

    def test_wrapper_refuses_wrong_package_checksum(self):
        import zipfile
        mem=io.BytesIO()
        with zipfile.ZipFile(mem,"w") as z: z.writestr(W["LAUNCHER_NAME"],b"unreviewed")
        with zipfile.ZipFile(mem,"r") as z,self.assertRaises(W["BatchRefused"]):
            W["package"](z)

if __name__=="__main__": unittest.main()
