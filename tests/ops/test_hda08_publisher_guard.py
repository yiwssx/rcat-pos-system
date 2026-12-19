from datetime import datetime, timezone
import runpy
import subprocess
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

G = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/ops/hda08-publisher-guard.py"))


class PublisherApiTests(unittest.TestCase):
    def test_authenticated_fixed_repository_read(self):
        with patch.dict("os.environ", {"GH_TOKEN": "fixture-token"}, clear=True), \
             patch("urllib.request.build_opener") as builder:
            opener = builder.return_value
            opener.open.return_value.__enter__.return_value.read.return_value = b"[]"
            self.assertEqual(G["api_get"]("/commits/" + "a"*40 + "/pulls?per_page=100"), [])
            request = opener.open.call_args.args[0]
            self.assertEqual(request.full_url,
                "https://api.github.com/repos/yiwssx/rcat-pos-system/commits/" + "a"*40 + "/pulls?per_page=100")
            self.assertEqual(request.get_header("Authorization"), "Bearer fixture-token")
            self.assertEqual(opener.open.call_args.kwargs["timeout"], 12)
            self.assertIsNone(builder.call_args.args[0].redirect_request(None, None, 302, "", {}, "https://example.invalid"))

    def test_missing_token_refuses_before_network(self):
        for token in ("", " fixture-token"):
            with self.subTest(token=token), patch.dict("os.environ", {"GH_TOKEN": token}, clear=True), \
                 patch("urllib.request.build_opener") as builder:
                with self.assertRaises(ValueError):
                    G["api_get"]("/pulls/201")
                builder.assert_not_called()

    def test_rate_limit_refuses_without_anonymous_fallback(self):
        with patch.dict("os.environ", {"GH_TOKEN": "fixture-token"}, clear=True), \
             patch("urllib.request.build_opener") as builder:
            opener = builder.return_value
            opener.open.side_effect = HTTPError("https://api.github.com", 403, "rate limit exceeded", {}, None)
            with self.assertRaises(HTTPError):
                G["api_get"]("/pulls/201")
            opener.open.assert_called_once()

    def test_recheck_receives_existing_job_token(self):
        workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/onprem-staging.yml").read_text()
        step = workflow.split("      - name: Recheck native publisher window before any registry write\n", 1)[1]
        step = step.split("      - name:", 1)[0]
        self.assertIn("GH_TOKEN: ${{ github.token }}", step)
        self.assertIn("run: python3 scripts/ops/hda08-publisher-guard.py pull-recheck", step)


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 2, tzinfo=timezone.utc)
        self.env = dict(HDA_ENABLED="true", GITHUB_REPOSITORY="yiwssx/rcat-pos-system",
            GITHUB_REPOSITORY_ID="1442358980", GITHUB_EVENT_NAME="workflow_dispatch",
            GITHUB_REF="refs/heads/main", GITHUB_RUN_ATTEMPT="1", GITHUB_ACTOR="fixture[bot]",
            GITHUB_TRIGGERING_ACTOR="fixture[bot]", GITHUB_ACTOR_ID="222", HDA_PUBLISHER_ID="222",
            GITHUB_SHA="a"*40, HDA_EXPECTED_SHA="a"*40, HDA_REQUEST_DIGEST="sha256:"+"b"*64,
            GITHUB_RUN_ID="77", GITHUB_RUN_NUMBER="9",
            HDA_TARGET="rcat-pos-nonpayment-stage", HDA_APPROVED_SHA="a"*40,
            HDA_APPROVED_REQUEST_DIGEST="sha256:"+"b"*64,
            HDA_POLICY_ISSUED_AT="2026-12-01T00:00:00Z",
            HDA_POLICY_EXPIRES_AT="2026-12-30T00:00:00Z",
            GITHUB_WORKFLOW_REF="yiwssx/rcat-pos-system/.github/workflows/onprem-staging.yml@refs/heads/main")
        self.row = dict(id=77, run_number=9, run_attempt=1, head_sha="a"*40,
                        event="workflow_dispatch", head_branch="main")
        for i, name in enumerate(G["COMPONENTS"], 1):
            self.env["HDA_DIGEST_"+name.upper()] = "sha256:"+str(i)*64

    def test_valid(self):
        G["guard"](self.env, dict(total_count=1, workflow_runs=[self.row]), now=self.now)
        self.assertEqual(G["manifest"](self.env, now=self.now)["run_id"], 77)
        result = G["manifest"](self.env, now=self.now)
        self.assertEqual(result["kind"], "rcat.pos.publication.manifest.v2")
        self.assertEqual(result["target"], "rcat-pos-nonpayment-stage")
        self.assertEqual(len(result["digests"]), 4)

    def test_disabled_wrong_actor_sha_or_attempt(self):
        for change in (dict(HDA_ENABLED="false"), dict(GITHUB_ACTOR_ID="333"),
            dict(HDA_EXPECTED_SHA="c"*40), dict(GITHUB_RUN_ATTEMPT="2"),
            dict(GITHUB_TRIGGERING_ACTOR="other"), dict(GITHUB_REF="refs/heads/dev"),
            dict(HDA_REQUEST_DIGEST="invalid"), dict(GITHUB_ACTOR_ID="354878936", HDA_PUBLISHER_ID="354878936")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                G["manifest"](dict(self.env, **change), now=self.now)

    def test_prior_or_missing_run(self):
        for rows, count in (([self.row, dict(self.row, id=76, run_number=8)], 2),
                            ([self.row], 2), ([], 0), ([self.row, self.row], 2)):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                G["guard"](self.env, dict(total_count=count, workflow_runs=rows), now=self.now)

    def test_digest_set(self):
        for value in ("latest", self.env["HDA_DIGEST_API"]):
            with self.assertRaises(ValueError):
                G["manifest"](dict(self.env, HDA_DIGEST_ADMIN=value), now=self.now)

    def test_target_scope_and_owner_pins(self):
        for change in (
            dict(HDA_TARGET="rcat-pos-portal"),
            dict(HDA_TARGET=""),
            dict(HDA_APPROVED_SHA="c"*40),
            dict(HDA_APPROVED_SHA=""),
            dict(HDA_APPROVED_REQUEST_DIGEST="sha256:"+"c"*64),
            dict(HDA_APPROVED_REQUEST_DIGEST=""),
            dict(GITHUB_WORKFLOW_REF="yiwssx/rcat-pos-system/.github/workflows/other.yml@refs/heads/main"),
            dict(GITHUB_WORKFLOW_REF=""),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                G["guard"](dict(self.env, **change), dict(total_count=1, workflow_runs=[self.row]), now=self.now)

    def test_policy_window(self):
        for change in (
            dict(HDA_POLICY_ISSUED_AT="2026-12-03T00:00:00Z"),
            dict(HDA_POLICY_EXPIRES_AT="2026-12-02T00:00:00Z"),
            dict(HDA_POLICY_EXPIRES_AT="2027-01-02T00:00:00Z"),
            dict(HDA_POLICY_EXPIRES_AT=""),
            dict(HDA_POLICY_ISSUED_AT="2026-12-01T00:00:00+00:00"),
            dict(HDA_POLICY_EXPIRES_AT="2026-02-30T00:00:00Z"),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                G["manifest"](dict(self.env, **change), now=self.now)


class PullGuardTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026,12,3,tzinfo=timezone.utc)
        self.env = dict(PULL_ENABLED="true",PULL_BASE="a"*40,GITHUB_SHA="b"*40,
           GITHUB_REPOSITORY="yiwssx/rcat-pos-system",GITHUB_REPOSITORY_ID="1442358980",
           GITHUB_EVENT_NAME="push",GITHUB_REF="refs/heads/main",GITHUB_RUN_ATTEMPT="1",
           GITHUB_WORKFLOW_REF="yiwssx/rcat-pos-system/.github/workflows/onprem-staging.yml@refs/heads/main",
           GITHUB_ACTOR="yiwssx",GITHUB_TRIGGERING_ACTOR="yiwssx",GITHUB_ACTOR_ID="48784420",
           PULL_ISSUED_AT="2026-12-01T00:00:00Z",PULL_EXPIRES_AT="2026-12-30T00:00:00Z")
        self.event=dict(before="a"*40,after="b"*40,ref="refs/heads/main",deleted=False,
           forced=False,repository=dict(id=1442358980,private=False),sender=dict(id=48784420))

    def test_only_first_exact_owner_main_push_in_window(self):
        self.assertEqual(G["pull_context"](self.env,self.event,now=self.now),("a"*40,"b"*40))
        for key,value in (("PULL_ENABLED","false"),("GITHUB_RUN_ATTEMPT","2"),
                          ("GITHUB_ACTOR_ID","2"),("GITHUB_EVENT_NAME","pull_request"),
                          ("PULL_BASE","c"*40),("PULL_EXPIRES_AT","2026-12-02T00:00:00Z")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                G["pull_context"](dict(self.env,**{key:value}),self.event,now=self.now)
        for key,value in (("forced",True),("before","c"*40),("sender",dict(id=2))):
            with self.subTest(key=key), self.assertRaises(ValueError):
                G["pull_context"](self.env,dict(self.event,**{key:value}),now=self.now)

    def test_only_bounded_token_substitutions(self):
        before=b":root {\n  --radius: 0.5rem;\n}\n"
        after=before.replace(b"0.5rem",b"0.75rem")
        self.assertEqual(G["pull_tokens"](before,after),["radius"])
        for rejected in (before,before.replace(b"0.5rem",b"0.500rem"),
                         before.replace(b"0.5rem",b"1.000000000000000001rem"),
                         before.replace(b"0.5rem",b"1.1rem"),after+b"body{}\n",
                         after.replace(b":root",b"body")):
            with self.assertRaises(ValueError):
                G["pull_tokens"](before,rejected)

    def test_canonical_theme_and_foundation_agree(self):
        root = Path(__file__).resolve().parents[2]
        path = G["PULL_PATH"]
        before = (root / path).read_bytes()
        rows = [line for line in before.splitlines(keepends=True)
                if G["PULL_TOKEN"].fullmatch(line.decode("ascii").rstrip("\n"))]
        self.assertEqual(len(rows), 1)
        replacement = b"  --radius: 0.875rem;\n" if rows[0] != b"  --radius: 0.875rem;\n" else b"  --radius: 0.75rem;\n"
        after = before.replace(rows[0], replacement)
        self.assertEqual(G["pull_tokens"](before, after), ["radius"])
        patch = f"+++ b/{path}\n@@ -1 +1 @@\n-" + rows[0].decode() + "+" + replacement.decode()
        result = subprocess.run(["node", "--input-type=module", "-e",
            "import {inspectSpartanUiPatch} from './scripts/ci/spartan-ios-policy.mjs';"
            "import {readFileSync} from 'node:fs';"
            "if (inspectSpartanUiPatch(readFileSync(0,'utf8')).length) process.exit(1);"],
            cwd=root, input=patch, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for denied in (after.replace(b"--background: #f1f5fb", b"--background: #ffffff"),
                       after.replace(b"--radius:", b"--pos-radius:"),
                       after.replace(b"--radius-lg: var(--radius)", b"--radius-lg: 1rem")):
            with self.assertRaises(ValueError):
                G["pull_tokens"](before, denied)
        def git(*args):
            if args[0] == "rev-list":
                return b"b"*40+b" "+b"a"*40
            if args[0] == "rev-parse":
                return (("a" if args[1] == "HEAD^1" else "b") * 40).encode() + b"\n"
            if args[0] == "status":
                return b""
            if args[0] == "diff-tree":
                return b":100644 100644 " + b"1"*40 + b" " + b"2"*40 + b" M\0" + path.encode() + b"\0"
            if args[0] == "cat-file":
                return before if args[-1] == "1"*40 else after
            raise AssertionError(args)
        self.assertEqual(G["pull_delta"]("a"*40, "b"*40, git), ["radius"])
        with self.assertRaises(ValueError):
            G["pull_delta"]("a"*40,"b"*40,lambda *args:git(*args)+(b" "+b"d"*40 if args[0]=="rev-list" else b""))
        path = "libs/ui/src/pos-tokens.css"
        with self.assertRaises(ValueError):
            G["pull_delta"]("a"*40, "b"*40, git)

    def test_exact_customer_mode_requires_both_pins_and_existing_owner_checks(self):
        setup = dict(self.env, PULL_EXACT_SOURCE="b"*40, PULL_EXACT_TREE="c"*40)
        self.assertEqual(G["pull_context"](setup,self.event,now=self.now),("a"*40,"b"*40))
        for change in (dict(PULL_EXACT_SOURCE=""), dict(PULL_EXACT_TREE=""),
                       dict(PULL_EXACT_SOURCE="d"*40), dict(PULL_EXACT_TREE="not a tree"),
                       dict(PULL_ENABLED="false"), dict(GITHUB_RUN_ATTEMPT="2")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                G["pull_context"](dict(setup,**change),self.event,now=self.now)

    def test_exact_customer_dual_commit_path_tree_blob_binding(self):
        bridge, final, tree, old = "a"*40, "b"*40, "c"*40, G["PULL_REVIEWED_RUNTIME_BASE"]
        setup = dict(self.env, PULL_EXACT_SOURCE=final, PULL_EXACT_TREE=tree)
        front = G["PULL_REVIEWED_CUSTOMER_PATH"]
        old_blob, new_blob = G["PULL_REVIEWED_CUSTOMER_OLD"], G["PULL_REVIEWED_CUSTOMER_NEW"]
        def row(path, pair, mode=b"100644 100644"):
            return b":" + mode + b" " + b" ".join(pair) + b" M\0" + path + b"\0"
        bridge_rows = b"".join(row(x,(b"d"*40,b"e"*40))
                               for x in sorted(G["PULL_REVIEWED_BRIDGE_PATHS"]))
        source_row = row(front,(old_blob,new_blob))
        def fixture(*args):
            if args[:1] == ("diff-tree",):
                return bridge_rows if args[-3] == old else source_row
            return {
                ("rev-parse", "HEAD"): final.encode(),
                ("status", "--porcelain"): b"",
                ("rev-list", "--parents", "-n", "1", final): (final+" "+bridge).encode(),
                ("rev-list", "--parents", "-n", "1", bridge): (bridge+" "+old).encode(),
                ("rev-parse", final+"^{tree}"): tree.encode(),
            }[args]
        f = G["verify_pull_delta"]
        self.assertEqual(f(setup,bridge,final,fixture), "pos-customer-guest-status-a11y")
        for args, replacement in (
            (("status", "--porcelain"), b"M secrets\n"),
            (("rev-list", "--parents", "-n", "1", final), (final+" "+bridge+" "+"f"*40).encode()),
            (("rev-list", "--parents", "-n", "1", bridge), (bridge+" "+"f"*40).encode()),
            (("rev-parse", final+"^{tree}"), b"f"*40),
        ):
            g = lambda *a: replacement if a == args else fixture(*a)
            with self.subTest(args=args), self.assertRaises(ValueError):
                f(setup,bridge,final,g)
        for extra in (row(b"apps/api/x",(old_blob,new_blob)),
                      row(b"apps/merchant/x",(old_blob,new_blob)),
                      row(front,(old_blob,new_blob))):
            def g(*a):
                return source_row+extra if a[:1] == ("diff-tree",) and a[-3] == bridge else fixture(*a)
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                f(setup,bridge,final,g)
        for modified in (row(front,(old_blob,b"f"*40)),row(front,(old_blob,new_blob),b"100644 100755"),
                         row(b"apps/customer/src/app/other.ts",(old_blob,new_blob))):
            def g(*a):
                return modified if a[:1] == ("diff-tree",) and a[-3] == bridge else fixture(*a)
            with self.subTest(modified=modified), self.assertRaises(ValueError):
                f(setup,bridge,final,g)

    def test_exact_required_ci_not_inferred_from_run_alone(self):
        source="b"*40
        repo={"id":1442358980,"private":False}
        runs=[dict(workflow_id=k,id=i,head_sha=source,head_branch="main",event="push",
                   repository=repo,head_repository=repo,status="completed",conclusion="success")
              for i,k in enumerate(G["PULL_CI"],1)]
        names=list(G["PULL_CI"].values())
        def api(path):
            if "/actions/runs?" in path:return dict(total_count=len(runs),workflow_runs=runs)
            run=int(path.split("/actions/runs/")[1].split("/")[0])
            jobs=[dict(name=names[run-1],run_id=run,head_sha=source,status="completed",conclusion="success")]
            return dict(total_count=1,jobs=jobs)
        self.assertTrue(G["pull_ci"](source,api))
        runs[0]["status"]="in_progress"
        self.assertFalse(G["pull_ci"](source,api))
        runs[0].update(status="completed",conclusion="failure")
        with self.assertRaises(ValueError):G["pull_ci"](source,api)



def exercise_merge(verify, *, number, repo, repo_id, source, head, tree, inputs):
    ref = {"id":repo_id, "full_name":repo, "private":False}
    row = dict(number=number, state="closed", merged=True, draft=False,
               merge_commit_sha=source, merged_by={"id":48784420}, merged_at=inputs,
               head={"sha":head,"repo":ref}, base={"ref":"main","repo":ref})
    records = {f"/pulls/{number}": row,
               "/git/commits/"+head: {"sha":head,"tree":{"sha":tree}},
               "/git/ref/heads/main": {"object":{"sha":source}}}
    verify(records.__getitem__)
    for changes in (dict(merged=False), dict(number=number+1), dict(merge_commit_sha=head),
                    dict(merged_by={"id":77}), dict(head=dict(row["head"],sha=source)),
                    dict(base=dict(row["base"],ref="staging"))):
        bad = dict(records, **{f"/pulls/{number}":dict(row, **changes)})
        try:
            verify(bad.__getitem__)
        except ValueError:
            continue
        raise AssertionError("mismatched reviewed PR was accepted")
    for path, payload in (("/git/ref/heads/main", {"object":{"sha":head}}),
                          ("/git/commits/"+head, {"sha":head,"tree":{"sha":head}})):
        try:
            verify(dict(records, **{path:payload}).__getitem__)
        except ValueError:
            continue
        raise AssertionError("mismatched reviewed source was accepted")


class SquashProofTests(unittest.TestCase):
    def test_fixed_pos_product_pr_and_actual_merge(self):
        final, head, tree = "b"*40, "c"*40, "d"*40
        utc = G["utc_timestamp"]
        now = utc("2026-12-10T04:00:00Z")
        start = utc("2026-12-10T00:00:00Z")
        env = {"PULL_PR_HEAD":head,"PULL_PR_TREE":tree}
        git = lambda *args: tree.encode()
        exercise_merge(lambda api:G["reviewed_merge"](env,final,start,now,git,api),
                       number=198, repo="yiwssx/rcat-pos-system", repo_id=1442358980,
                       source=final, head=head, tree=tree, inputs="2026-12-10T03:00:00Z")
        for change in (dict(PULL_PR_HEAD=""), dict(PULL_PR_TREE=""),
                       dict(PULL_EXACT_SOURCE=final), dict(PULL_EXACT_TREE=tree)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                G["reviewed_merge"](dict(env,**change),final,start,now,git,None)


class ReviewedMainTests(unittest.TestCase):
    def test_two_releases_bind_history_and_owner_merge(self):
        from datetime import datetime, timezone
        start = datetime(2026, 12, 1, tzinfo=timezone.utc)
        now = datetime(2026, 12, 2, tzinfo=timezone.utc)
        anchor, prior, source, head, tree = (x*40 for x in "12345")
        history = f"{prior} {anchor}\n{source} {prior}\n".encode()
        rows = b":100644 100644 "+b"6"*40+b" "+b"7"*40+b" M\0"+G["PULL_PATH"].encode()+b"\0"
        repo = dict(id=G["REPOSITORY_ID"], full_name=G["REPOSITORY"], private=False)
        pr = dict(number=71, state="closed", merged=True, draft=False,
                  merged_at="2026-12-01T03:00:00Z", merged_by={"id":48784420},
                  head=dict(sha=head,repo=repo), base=dict(ref="main",repo=repo),
                  merge_commit_sha=source)
        earlier = dict(pr,number=70,merge_commit_sha=prior,head=dict(sha="8"*40,repo=repo))
        api = {"/commits/"+prior+"/pulls?per_page=100":[earlier], "/pulls/70":earlier,
               "/git/commits/"+"8"*40:dict(sha="8"*40,tree=dict(sha=tree)),
               "/commits/"+source+"/pulls?per_page=100":[pr], "/pulls/71":pr,
               "/git/commits/"+head:dict(sha=head,tree=dict(sha=tree)),
               "/git/ref/heads/main":dict(object=dict(sha=source))}
        def check(chain=history, change=rows):
            def git(*args):
                if args[0]=="rev-list":
                    return chain
                if args[0]=="rev-parse":
                    return tree.encode()
                if args[0]=="cat-file":
                    return b"  --radius: 0.75rem;\n" if args[-1]=="6"*40 else b"  --radius: 0.8rem;\n"
                return change
            return G["reviewed_main"](anchor,prior,source,start,now,git,api.__getitem__)
        self.assertEqual(check(),2)
        for bad in (dict(chain=history.splitlines()[1]),dict(change=rows+rows),
                    dict(chain=history.replace(anchor.encode(),head.encode()))):
            with self.assertRaises(ValueError):
                check(**bad)
        earlier["merged_by"]={"id":1}
        with self.assertRaises(ValueError):
            check()
        earlier["merged_by"]=pr["merged_by"]
        pr["merged_by"]={"id":1}
        with self.assertRaises(ValueError):
            check()

class ReviewedPublicationRepairTests(unittest.TestCase):
    def test_exact_owner_reviewed_repair_or_refuse(self):
        from unittest.mock import Mock

        a, p, b = (G[k] for k in ("REPAIR_ANCHOR", "REPAIR_PRODUCT", "REPAIR_BASE"))
        src, head, tree = "a"*40, "b"*40, "c"*40
        stamp = "2026-12-19T01:00:32Z"
        now = datetime(2026, 12, 19, 9, tzinfo=timezone.utc)
        env = {"PULL_BASE": b, "PULL_ISSUED_AT": stamp, "PULL_PR_HEAD": head,
               "PULL_PR_TREE": tree, "GITHUB_SHA": src}
        ref = {"id": G["REPOSITORY_ID"], "full_name": G["REPOSITORY"], "private": False}
        pr = dict(number=999, state="closed", merged=True, draft=False, merge_commit_sha=src,
                  merged_by={"id": G["OWNER_ID"]}, merged_at=stamp,
                  head={"sha": head, "repo": ref}, base={"ref": "main", "repo": ref})
        api = Mock(side_effect={
            "/commits/" + src + "/pulls?per_page=100": [{"number": 999}],
            "/pulls/999": pr, "/git/commits/" + head: {"sha": head, "tree": {"sha": tree}},
            "/git/ref/heads/main": {"object": {"sha": src}},
        }.__getitem__)
        tooling = G["REPAIR_TOOLING"]
        actual_rows = {(a,p): {G["PULL_PATH"].encode(): (b"d"*40,b"e"*40)},
                       (p,b): dict.fromkeys(tooling | {G["WORKFLOW"].encode()}),
                       (b,src): dict.fromkeys(tooling)}
        parents = {p: a, b: p, src: b}

        def git(*args):
            if args == ("rev-parse", "HEAD"):
                return src.encode()
            if args == ("status", "--porcelain"):
                return b""
            if args == ("rev-parse", b + "^{tree}"):
                return G["REPAIR_BASE_TREE"].encode()
            if args == ("rev-parse", src + "^{tree}"):
                return tree.encode()
            if args[:2] == ("cat-file", "blob"):
                return b"fixture"
            assert args[:3] == ("rev-list", "--parents", "-n")
            return (args[-1] + " " + parents[args[-1]]).encode()

        fn = G["verify_pull_delta"]
        with patch.dict(fn.__globals__, {"pull_tokens": Mock(return_value=1),
                                         "_raw_delta": lambda l,r,_git: actual_rows[l,r]}):
            self.assertEqual(fn(env, b, src, git, now=now, api=api), 1)
            with self.assertRaises(ValueError):
                fn(dict(env, PULL_PR_TREE="f"*40), b, src, git, now=now, api=api)
            pr["merged_by"] = {"id": 1}
            with self.assertRaises(ValueError):
                fn(env, b, src, git, now=now, api=api)
            pr["merged_by"] = {"id": G["OWNER_ID"]}
            actual_rows[b,src][b"unexpected"] = None
            with self.assertRaises(ValueError):
                fn(env, b, src, git, now=now, api=api)
            del actual_rows[b,src][b"unexpected"]
            parents[src] = a
            with self.assertRaises(ValueError):
                fn(env, b, src, git, now=now, api=api)
