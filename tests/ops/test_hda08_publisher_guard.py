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

class ReviewedProductTests(unittest.TestCase):
    def test_real_git_two_successive_product_merges_and_protected_mixed_delta(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            root = Path(tmp)

            def git(*args):
                return subprocess.check_output(
                    ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                     "--no-replace-objects", *args], cwd=root, stderr=subprocess.DEVNULL
                )

            def put(path, value):
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(value, encoding="utf-8")

            def commit(message):
                git("add", ".")
                git("commit", "-qm", message)
                return git("rev-parse", "HEAD").strip().decode()

            git("init", "-q")
            report = "apps/merchant/src/app/operational-reports.page.ts"
            help_view = "apps/customer/src/app/guest-help/receipt-guide.component.ts"
            theme = G["PULL_PATH"]
            put(report, "export const heading = 'รายงาน';\n")
            put(theme, ":root {\n  --radius: 0.5rem;\n}\n")
            anchor = commit("Accepted anchor")
            put(report, "export const heading = 'รายงานออเดอร์ประจำวัน';\n")
            put(help_view, "export const hint = 'รายการสั่งซื้อ';\n")
            first = commit("Nonpayment report UI")
            put(theme, ":root {\n  --radius: 0.5rem;\n  --shadow-elevation: none;\n}\n")
            second = commit("Improve shared visual layout")
            repo = dict(id=G["REPOSITORY_ID"], full_name=G["REPOSITORY"], private=False)
            now = datetime(2026, 12, 20, 3, tzinfo=timezone.utc)
            records = {"/git/ref/heads/main": {"object": {"sha": second}}}
            for n, src in ((10, first), (11, second)):
                head = str(n) * 20
                tree = git("rev-parse", src + "^{tree}").strip().decode()
                pr = dict(number=n, state="closed", merged=True, draft=False, merge_commit_sha=src,
                          merged_at="2026-12-20T02:00:00Z", merged_by={"id": G["OWNER_ID"]},
                          head={"sha": head, "repo": repo}, base={"ref": "main", "repo": repo})
                records.update({
                    "/commits/" + src + "/pulls?per_page=100": [pr],
                    f"/pulls/{n}": pr,
                    "/git/commits/" + head: {"sha": head, "tree": {"sha": tree}},
                })
            context = PullGuardTests()
            context.setUp()
            env = dict(context.env, PULL_BASE="reviewed-product:" + anchor, GITHUB_SHA=second)
            event = dict(context.event, before=first, after=second)
            self.assertEqual(G["pull_context"](env, event, now=now), (first, second))
            self.assertEqual(G["pull_product_delta"](anchor, first, git), sorted([report.encode(), help_view.encode()]))
            verify = G["verify_pull_delta"]
            self.assertEqual(verify(env, first, second, git, now=now, api=records.__getitem__), [theme.encode()])
            for bad in (dict(PULL_BASE="reviewed-main:" + anchor), dict(PULL_PR_HEAD="a"*40),
                        dict(PULL_BASE="reviewed-product:" + first, PULL_PR_TREE="a"*40)):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    verify(dict(env, **bad), first, second, git, now=now, api=records.__getitem__)
            for bad in (dict(GITHUB_RUN_ATTEMPT="2"), dict(PULL_EXPIRES_AT="2026-12-20T03:00:00Z")):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    G["pull_context"](dict(env, **bad), event, now=now)
            for path, rec in (
                ("/pulls/10", dict(records["/pulls/10"], merged_by={"id": 1})),
                ("/pulls/11", dict(records["/pulls/11"], draft=True)),
                ("/git/commits/" + "11"*20, {"sha": "11"*20, "tree": {"sha": "f"*40}}),
                ("/git/ref/heads/main", {"object": {"sha": first}}),
            ):
                with self.subTest(record=path), self.assertRaises(ValueError):
                    verify(env, first, second, git, now=now, api=dict(records, **{path: rec}).__getitem__)

            # Run the exact workflow CLI with real Git and a fixed authenticated
            # GitHub evidence fixture. Never call a registry or deployed host.
            from contextlib import redirect_stdout
            from io import StringIO
            import json
            import os
            import sys
            from tempfile import NamedTemporaryFile
            from urllib.parse import urlsplit

            api_prefix = "repos/" + G["REPOSITORY"] + "/"
            ci_url = "actions/runs?head_sha=" + second + "&branch=main&event=push&per_page=100"
            ci_runs = []
            ci_records = {api_prefix + "git/ref/heads/main": records["/git/ref/heads/main"]}
            for i, (workflow, name) in enumerate(G["PULL_CI"].items(), 1):
                ci_runs.append(dict(workflow_id=workflow, id=i, head_sha=second, head_branch="main",
                                    event="push", repository=repo, head_repository=repo,
                                    status="completed", conclusion="success"))
                ci_records[api_prefix + f"actions/runs/{i}/jobs?filter=latest&per_page=100"] = {
                    "total_count": 1, "jobs": [dict(name=name, run_id=i, head_sha=second,
                                                  status="completed", conclusion="success")],
                }
            ci_records[api_prefix + ci_url] = dict(total_count=len(ci_runs), workflow_runs=ci_runs)
            actual_run = subprocess.run

            def workflow_command(args, **kwargs):
                if args[:2] == ["gh", "api"]:
                    return subprocess.CompletedProcess(args, 0, json.dumps(ci_records[args[2]]).encode())
                return actual_run(args, cwd=root, **kwargs)

            def fetch(request, **_kwargs):
                from io import BytesIO
                url = urlsplit(request.full_url)
                self.assertEqual(url.netloc, "api.github.com")
                self.assertEqual(request.get_header("Authorization"), "Bearer fixture-token")
                prefix = "/" + api_prefix.rstrip("/")
                self.assertTrue(url.path.startswith(prefix + "/"))
                path = url.path[len(prefix):] + ("?" + url.query if url.query else "")
                return BytesIO(json.dumps(records[path]).encode())

            class FixedClock(datetime):
                @classmethod
                def now(cls, _timezone=None):
                    return now

            cli = str(Path(__file__).resolve().parents[2] / "scripts/ops/hda08-publisher-guard.py")
            with NamedTemporaryFile(mode="w", encoding="utf-8") as event_file:
                json.dump(event, event_file)
                event_file.flush()
                out = StringIO()
                cli_env = dict(env, GITHUB_EVENT_PATH=event_file.name, GH_TOKEN="fixture-token")
                for operation in ("pull-gate", "pull-recheck"):
                    with patch.dict(os.environ, cli_env, clear=True), \
                         patch.object(sys, "argv", [cli, operation]), \
                         patch("datetime.datetime", FixedClock), \
                         patch("subprocess.run", side_effect=workflow_command), \
                         patch("urllib.request.build_opener") as opener, redirect_stdout(out):
                        opener.return_value.open.side_effect = fetch
                        runpy.run_path(cli, run_name="__main__")
                self.assertEqual(out.getvalue(), "eligible=true\n")
            for denied in (
                "apps/api/src/payments/promptpay-qr.core.ts", "apps/api/src/database/db-access.ts",
                "apps/customer/src/app/guest-track.page.ts", "apps/customer/src/app/portal-access.ts",
                "apps/merchant/src/app/merchant-order.api.ts",
                "apps/merchant/src/app/merchant-finance.page.ts", "apps/admin/src/app/staff.page.ts",
                "libs/database/src/migrations/next.sql", ".github/workflows/onprem-staging.yml",
                "compose.staging.yaml", "pnpm-lock.yaml",
            ):
                git("reset", "-q", "--hard", second)
                put(report, "export const heading = 'รายงานใหม่';\n")
                put(denied, "protected delta\n")
                bad = commit("Mixed protected delta")
                with self.subTest(path=denied), self.assertRaises(ValueError):
                    G["pull_product_delta"](second, bad, git)
            git("reset", "-q", "--hard", second)
            (root / report).unlink()
            bad = commit("Remove runtime path")
            with self.assertRaises(ValueError):
                G["pull_product_delta"](second, bad, git)
            git("reset", "-q", "--hard", second)
            put("apps/merchant/src/app/operational-report.domain.spec.ts", "test only\n")
            bad = commit("Tests are not a release")
            with self.assertRaises(ValueError):
                G["pull_product_delta"](second, bad, git)


class ReviewedComponentTests(unittest.TestCase):
    def test_component_scope_requires_explicit_enrollment_and_rejects_protected_paths(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            def git(*args):
                return subprocess.check_output(
                    ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                     "--no-replace-objects", *args], cwd=root, stderr=subprocess.DEVNULL)
            def put(path, text):
                file = root / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(text, encoding="utf-8")
            def commit():
                git("add", ".")
                git("commit", "-qm", "fixture")
                return git("rev-parse", "HEAD").strip().decode()
            git("init", "-q")
            runtime = "apps/merchant/src/app/inventory.page.ts"
            module = "apps/merchant/src/app/inventory-view/summary/stock-count.component.ts"
            style = "libs/ui/src/presentation/stock-summary.css"
            put(runtime, "export const title = 'stock';\n")
            base = commit()
            put(runtime, "export const title = 'inventory';\n")
            put(module, "export const count = 1;\n")
            put(style, ".stock { display: grid; }\n")
            new = commit()
            verify = G["pull_product_delta"]
            with self.assertRaises(ValueError):
                verify(base, new, git)
            self.assertEqual(verify(base, new, git, component=True),
                             sorted(p.encode() for p in (runtime, module, style)))
            for denied in ("apps/merchant/src/app/inventory-view/payment-summary.ts",
                           "apps/merchant/src/app/inventory-view/auth/item.ts",
                           "libs/ui/src/components/index.ts", "apps/api/src/inventory/inventory.service.ts",
                           "apps/merchant/public/sw.js", "package.json"):
                git("reset", "-q", "--hard", new)
                put(runtime, "export const title = 'new';\n")
                put(denied, "protected\n")
                bad = commit()
                with self.subTest(path=denied), self.assertRaises(ValueError):
                    verify(new, bad, git, component=True)



class ExactMaintenancePublicationTests(unittest.TestCase):
    def test_exact_owner_reviewed_security_parent_only(self):
        from unittest.mock import Mock

        chain = G["MAINTENANCE_CHAIN"]
        base = G["MAINTENANCE_BASE"]
        source, head, tree = "a"*40, "b"*40, "c"*40
        stamp = "2027-01-01T12:30:00Z"
        now = G["utc_timestamp"]("2027-01-01T13:00:00Z")
        env = dict(PULL_BASE=base, GITHUB_SHA=source, PULL_PR_HEAD=head,
                   PULL_PR_TREE=tree, PULL_ISSUED_AT=stamp,
                   PULL_EXPIRES_AT="2027-01-01T14:30:00Z")
        git_trees = dict(chain, **{source: tree})
        parents = {chain[i][0]: chain[i-1][0] for i in range(1, len(chain))}
        parents[source] = base
        paths = dict.fromkeys(G["MAINTENANCE_TOOLING"])
        ref = dict(id=G["REPOSITORY_ID"], full_name=G["REPOSITORY"], private=False)
        pr = dict(number=999, state="closed", merged=True, draft=False,
                  merged_at=stamp, merged_by={"id":G["OWNER_ID"]},
                  head=dict(sha=head, repo=ref), base=dict(ref="main", repo=ref),
                  merge_commit_sha=source)
        records = {
            "/commits/"+source+"/pulls?per_page=100": [{"number":999}],
            "/pulls/999": pr,
            "/git/commits/"+head: dict(sha=head, tree=dict(sha=tree)),
            "/git/ref/heads/main": dict(object=dict(sha=source)),
        }
        def git(*args):
            if args == ("rev-parse", "HEAD"):
                return source.encode()
            if args == ("status", "--porcelain"):
                return b""
            if args[0] == "rev-parse":
                return git_trees[args[1].removesuffix("^{tree}")].encode()
            assert args[:3] == ("rev-list", "--parents", "-n")
            return (args[-1] + " " + parents[args[-1]]).encode()
        fn = G["verify_pull_delta"]
        with patch.dict(fn.__globals__, {"_raw_delta": Mock(return_value=paths)}):
            def check(current=env, actual_base=base):
                return fn(current, actual_base, source, git, now=now, api=records.__getitem__)
            self.assertEqual(check(), sorted(paths))
            for changes in (dict(PULL_PR_HEAD=""), dict(PULL_PR_TREE=""),
                            dict(PULL_PR_TREE="f"*40), dict(PULL_EXACT_SOURCE=source),
                            dict(PULL_EXPIRES_AT="2027-01-01T14:30:01Z"),
                            dict(PULL_EXPIRES_AT="2027-01-01T13:00:00Z")):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    check(dict(env, **changes))
            for altered in (b"package.json", b"apps/api/src/auth/auth.controller.ts",
                            b".github/workflows/onprem-staging.yml"):
                paths[altered] = None
                with self.subTest(path=altered), self.assertRaises(ValueError):
                    check()
                del paths[altered]
            removed = next(iter(paths))
            del paths[removed]
            with self.assertRaises(ValueError):
                check()
            paths[removed] = None
            for key in parents:
                old = parents[key]
                parents[key] = "f"*40
                with self.subTest(edge=key), self.assertRaises(ValueError):
                    check()
                parents[key] = old
            for key in git_trees:
                old = git_trees[key]
                git_trees[key] = "f"*40
                with self.subTest(tree=key), self.assertRaises(ValueError):
                    check()
                git_trees[key] = old
            pr["merged_by"] = {"id":1}
            with self.assertRaises(ValueError):
                check()
            pr["merged_by"] = {"id":G["OWNER_ID"]}
            records["/git/ref/heads/main"]["object"]["sha"] = head
            with self.assertRaises(ValueError):
                check()

    def test_exact_maintenance_requires_database_browser_and_three_codeql_jobs(self):
        source = "a"*40
        base = G["MAINTENANCE_BASE"]
        repo = dict(id=G["REPOSITORY_ID"], full_name=G["REPOSITORY"], private=False)
        prefix = "repos/" + G["REPOSITORY"]
        query = lambda sha: prefix + "/actions/runs?head_sha=" + sha + "&branch=main&event="
        push = []
        dynamic = []
        records = {}
        for wid, names, event in (
            (404124064, ["PostgreSQL 16 migration and RLS integration"], "push"),
            (407725434, ["chromium-http-ordering"], "push"),
            (476700426, ["Analyze (javascript-typescript)", "Analyze (actions)",
                         "Analyze (python)"], "dynamic"),
        ):
            sha = base if event == "push" else source
            run = dict(workflow_id=wid, id=wid, head_sha=sha, head_branch="main",
                       event=event, repository=repo, head_repository=repo,
                       status="completed", conclusion="success")
            (push if event == "push" else dynamic).append(run)
            records[prefix + "/actions/runs/" + str(wid) + "/jobs?filter=latest&per_page=100"] = {
                "total_count": len(names), "jobs": [
                    dict(name=name, run_id=wid, head_sha=sha,
                         status="completed", conclusion="success") for name in names],
            }
        for event, rows in (("push", push), ("dynamic", dynamic)):
            records[query(base if event == "push" else source) + event + "&per_page=100"] = dict(total_count=len(rows), workflow_runs=rows)
        fn = G["maintenance_ci"]
        self.assertTrue(fn(source, records.__getitem__))
        for run in push + dynamic:
            run["conclusion"] = "failure"
            with self.subTest(workflow=run["workflow_id"]), self.assertRaises(ValueError):
                fn(source, records.__getitem__)
            run["conclusion"] = "success"
        for run in push:
            run["head_sha"] = source
            with self.subTest(wrong_runtime_source=run["workflow_id"]), self.assertRaises(ValueError):
                fn(source, records.__getitem__)
            run["head_sha"] = base
        runtime_job = records[prefix + "/actions/runs/404124064/jobs?filter=latest&per_page=100"]["jobs"][0]
        runtime_job["head_sha"] = source
        with self.assertRaises(ValueError):
            fn(source, records.__getitem__)
        runtime_job["head_sha"] = base
        runs = records[query(source) + "dynamic&per_page=100"]
        runs.update(total_count=0, workflow_runs=[])
        self.assertFalse(fn(source, records.__getitem__))
        runs.update(total_count=1, workflow_runs=dynamic)
        jobs = records[prefix + "/actions/runs/476700426/jobs?filter=latest&per_page=100"]["jobs"]
        for job in jobs:
            job["conclusion"] = "failure"
            with self.subTest(job=job["name"]), self.assertRaises(ValueError):
                fn(source, records.__getitem__)
            job["conclusion"] = "success"
        self.assertTrue(fn(source, records.__getitem__))
