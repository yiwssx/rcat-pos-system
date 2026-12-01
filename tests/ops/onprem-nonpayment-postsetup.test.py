"""Focused no-Host recovery guard tests. Real PG transaction uses hosted CI only."""
from contextlib import redirect_stdout
import base64
import copy
import hashlib
import hmac
import io
import os
from pathlib import Path
import re
import runpy
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
RPATH=ROOT/"scripts/ops/onprem-nonpayment-postsetup.py"
R=runpy.run_path(RPATH)
G=R["execute"].__globals__
L=types.SimpleNamespace(**runpy.run_path(ROOT/"scripts/ops/onprem-nonpayment-first-install.py"))
REF=R["Refused"]
PINS={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
      for p in (ROOT/"db/migrations").glob("[0-9][0-9][0-9]_*.sql")}
CFG={"RCAT_NONPAYMENT_AUTH_PASSWORD":"1"*64,"RCAT_NONPAYMENT_TENANT_PASSWORD":"2"*64}
IDS={x:str(i)*64 for i,x in enumerate(L.RUNTIME,1)}

class Probe:
    def __init__(self,data=b"t"):
        self.data=data
        self.events=[]
    def docker(self,*args,**kwargs):
        self.events.append((args,kwargs))
        return self.data

class Flow(Probe):
    def __init__(self,path,fail=False):
        super().__init__()
        self.path=path
        self.fail=fail
    def docker(self,*args,**kwargs):
        assert self.path.is_file()
        assert args[0]=="start"
        self.events.append(args)
    def verify_database(self,pins):
        self.events.append(("db",))
    def wait_healthy(self,service,seconds):
        self.events.append(("health",service))
    def verify_resources(self,images,effective):
        return IDS
    def health(self):
        self.events.append(("final_health",))

class Tests(unittest.TestCase):
    def test_fixed_seed_and_pins(self):
        self.assertEqual(len(PINS),54)
        raw=(ROOT/"infra/onprem/nonpayment/bootstrap.sh").read_text()
        seed=raw.split("\\getenv tenant_password RCAT_NONPAYMENT_TENANT_PASSWORD\n",1)[1].split("\nSQL\n",1)[0]
        self.assertEqual(R["SEED_SQL"],seed)
        self.assertEqual(hashlib.sha256((ROOT/"scripts/ops/onprem-nonpayment-first-install.py").read_bytes()).hexdigest(),R["LAUNCH_SHA"])
        self.assertEqual(len(R["TABLES"]),48)
        self.assertEqual(len(set(R["TABLES"])),48)

    def test_scram_preserves_password(self):
        password=CFG["RCAT_NONPAYMENT_AUTH_PASSWORD"]
        salt=b"\x11"*16
        v=R["scram_verifier"](password,salt)
        match=re.fullmatch(r"SCRAM-SHA-256\$4096:([^$]+)\$([^:]+):(.+)",v)
        self.assertIsNotNone(match)
        self.assertEqual(base64.b64decode(match[1]),salt)
        # Independently reconstruct authentication proof from fixed password.
        sp=hashlib.pbkdf2_hmac("sha256",password.encode(),salt,4096)
        client=hmac.new(sp,b"Client Key","sha256").digest()
        self.assertEqual(base64.b64decode(match[2]),hashlib.sha256(client).digest())
        self.assertEqual(base64.b64decode(match[3]),hmac.new(sp,b"Server Key","sha256").digest())
        self.assertNotIn(password,v)
        with self.assertRaises(REF): R["scram_verifier"]("abc'\\gexec")

    def test_exact_transaction_safety(self):
        sql=R["seed_payload"](L,PINS,CFG)
        self.assertTrue(sql.startswith("BEGIN ISOLATION LEVEL SERIALIZABLE;"))
        self.assertEqual(sql.count(R["SEED_SQL"]),1)
        self.assertLess(sql.index("LOCK TABLE"),sql.index("dedicated precondition refused"))
        self.assertLess(sql.index("dedicated precondition refused"),sql.index("CREATE ROLE"))
        self.assertLess(sql.index("dedicated postcondition refused"),sql.index("COMMIT;"))
        self.assertIn("ROLLBACK;",sql)
        self.assertNotIn("DROP ROLE",sql)
        self.assertNotIn("TRUNCATE",sql)
        self.assertNotIn("ALTER ROLE",sql)
        self.assertNotIn("DELETE FROM",sql)
        for secret in CFG.values(): self.assertNotIn(secret,sql)
        for t in R["TABLES"]: self.assertIn(t,sql)
        for n,h in PINS.items(): self.assertIn(n.split("/")[-1]+"|"+h,sql)
        bad=dict(PINS)
        bad[next(iter(bad))]="'; DROP ROLE; --"
        with self.assertRaises(REF): R["seed_payload"](L,bad,CFG)

    def test_read_only_strict_db_check(self):
        for response in (b"f",b"t\nextra",b""):
            probe=Probe(response)
            with self.assertRaises(REF): R["verify_db"](L,probe,IDS,PINS)
            args,kw=probe.events[0]
            self.assertEqual(args[:3],("exec","-i",IDS["postgres"]))
            self.assertTrue(kw["command_input"].startswith(b"BEGIN READ ONLY;"))
            self.assertTrue(kw["command_input"].endswith(b"ROLLBACK;\n"))
        R["verify_db"](L,Probe(),IDS,PINS)

    def run_flow(self,failure=None):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            lock=p/"lock";lock.write_bytes(b"x")
            marker=p/"marker"
            consumed=p/"consumed";consumed.write_bytes(b"consumed")
            intent=p/"intent";intent.write_bytes(b"intent")
            snap={"qraw":b"intent","consumed":b"consumed","archive_sha":"a"*64,
                  "pins":PINS,"source":{},"images":{},"effective":{},"cfg":CFG,"ids":IDS,"resources":{}}
            local=Flow(marker)
            def write_marker(path,raw):
                with path.open("xb") as f:f.write(raw)
            fake_l=types.SimpleNamespace(write_exclusive=write_marker,read_root=lambda p,*a:p.read_bytes())
            events=[]
            def check_db(*args,**kwargs):
                events.append("db_guard")
                if failure=="pre_db":raise REF("ineligible")
            def preflight(*args,**kwargs):
                if failure=="previous_marker":
                    raise REF("previous continuation")
                if failure=="marker_drift" and kwargs.get("marker"):
                    return {**snap,"qraw":b"drift"}
                return snap
            def seed(*args):
                assert marker.is_file()
                events.append("seed")
                return b"NO" if failure=="seed" else b"NONPAYMENT_SEED_COMMITTED"
            def conf():
                events.append("confirm")
                if failure=="denied": raise REF("declined")
            with patch.dict(G,{"LOCK":lock,"MARKER":marker,"CONSUMED":consumed,"INTENT":intent,
                                "preflight":preflight,"verify_db":check_db,"confirm":conf,
                                "psql":seed,"seed_payload":lambda *a:"fixed-seed-payload"}), redirect_stdout(io.StringIO()) as stream:
                if failure:
                    with self.assertRaises(REF):R["execute"](fake_l,local,lock.stat())
                else:
                    R["execute"](fake_l,local,lock.stat())
                text=stream.getvalue()
            self.assertEqual(consumed.read_bytes(),b"consumed")
            self.assertEqual(intent.read_bytes(),b"intent")
            self.assertEqual(marker.exists(),failure not in ("pre_db","denied","previous_marker"))
            starts=[e[1] for e in local.events if e[0]=="start"]
            self.assertEqual(starts,[] if failure else [IDS["api"],IDS["customer"]])
            self.assertFalse(any(secret in text for secret in CFG.values()))
            if failure in ("pre_db","denied","previous_marker","marker_drift"):self.assertNotIn("seed",events)

    def test_exact_success_and_failclosed_flow(self):
        for failure in (None,"pre_db","denied","previous_marker","marker_drift","seed"):
            with self.subTest(failure=failure):self.run_flow(failure)

if __name__=="__main__":unittest.main()
