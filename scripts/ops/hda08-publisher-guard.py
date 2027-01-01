"""Pure guard and manifest producer for the proposed POS publisher bootstrap."""
from datetime import datetime, timedelta, timezone
import json
import os
import re
from decimal import Decimal
import sys

COMPONENTS = ("api", "customer", "merchant", "admin")
TARGET = "rcat-pos-nonpayment-stage"
WORKFLOW = ".github/workflows/onprem-staging.yml"


def require(ok):
    if not ok:
        raise ValueError("POS autonomous publisher refused")


def utc_timestamp(value):
    require(type(value) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value))
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def context(env, *, now=None):
    # Repository variables are owner-controlled. Inputs alone cannot select a
    # target, source, request or extend the one-pilot authorization window.
    now = datetime.now(timezone.utc) if now is None else now
    start = utc_timestamp(env.get("HDA_POLICY_ISSUED_AT", ""))
    end = utc_timestamp(env.get("HDA_POLICY_EXPIRES_AT", ""))
    require(isinstance(now, datetime) and now.utcoffset() == timedelta(0)
            and start <= now < end <= start + timedelta(days=30))
    def positive(key):
        value = env.get(key, "")
        require(re.fullmatch(r"[1-9][0-9]{0,17}", value))
        return int(value)
    require(env.get("HDA_ENABLED") == "true"
            and env.get("GITHUB_REPOSITORY") == "yiwssx/rcat-pos-system"
            and env.get("GITHUB_REPOSITORY_ID") == "1442358980"
            and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("GITHUB_WORKFLOW_REF") == "yiwssx/rcat-pos-system/" + WORKFLOW + "@refs/heads/main"
            and env.get("HDA_TARGET") == TARGET
            and env.get("GITHUB_RUN_ATTEMPT") == "1"
            and env.get("GITHUB_ACTOR") == env.get("GITHUB_TRIGGERING_ACTOR")
            and env.get("GITHUB_ACTOR", "").endswith("[bot]")
            and positive("GITHUB_ACTOR_ID") == positive("HDA_PUBLISHER_ID")
            and positive("GITHUB_ACTOR_ID") not in (48784420, 354878936, 354372345)
            and re.fullmatch(r"[0-9a-f]{40}", env.get("GITHUB_SHA", ""))
            and env["GITHUB_SHA"] == env.get("HDA_EXPECTED_SHA") == env.get("HDA_APPROVED_SHA")
            and re.fullmatch(r"sha256:[0-9a-f]{64}", env.get("HDA_REQUEST_DIGEST", ""))
            and env["HDA_REQUEST_DIGEST"] == env.get("HDA_APPROVED_REQUEST_DIGEST"))
    return dict(kind="rcat.pos.publication.manifest.v2", repository_id=1442358980, target=TARGET,
                source=env["GITHUB_SHA"], workflow=WORKFLOW,
                publisher=positive("GITHUB_ACTOR_ID"), request_digest=env["HDA_REQUEST_DIGEST"],
                run_id=positive("GITHUB_RUN_ID"), run_attempt=1)


def guard(env, runs, *, now=None):
    bound = context(env, now=now)
    rows = runs.get("workflow_runs")
    require(type(rows) is list and 0 < len(rows) <= 100
            and type(runs.get("total_count")) is int and runs["total_count"] == len(rows))
    require(re.fullmatch(r"[1-9][0-9]{0,17}", env.get("GITHUB_RUN_NUMBER", "")))
    current = int(env["GITHUB_RUN_NUMBER"])
    found = 0
    for row in rows:
        require(row.get("head_sha") == bound["source"] and row.get("event") == "workflow_dispatch"
                and row.get("head_branch") == "main" and type(row.get("run_number")) is int
                and type(row.get("id")) is int)
        if row["id"] == bound["run_id"]:
            require(row["run_number"] == current and row.get("run_attempt") == 1)
            found += 1
        else:
            require(row["run_number"] > current)
    require(found == 1)


def manifest(env, *, now=None):
    result = context(env, now=now)
    digests = {name: env.get("HDA_DIGEST_" + name.upper(), "") for name in COMPONENTS}
    require(all(re.fullmatch(r"sha256:[0-9a-f]{64}", d) for d in digests.values())
            and len(set(digests.values())) == 4)
    return dict(result, digests=digests)


# Native main-push signing. No App key, dispatch or per-release input.
PULL_CI = {404076304: "Validate planning docs and repository skills",
           404103923: "Nx build, tests, types, formatting and smoke"}
PULL_PATH = "libs/ui/src/spartan-theme.css"
PULL_TOKEN = re.compile(r"  --(radius): ([0-9]+(?:\.[0-9]+)?)rem;")
PULL_BOUNDS = {"radius": (0.5, 1.0)}

# This reviewed app change is separate from the new post-bridge commit identity.
# Both IDs must be enrolled after reviewing the actual staged successor.
PULL_REVIEWED_RUNTIME_BASE = "d3335ee63b9c64f21eed9d0fb8efa1ed10c6508f"
PULL_REVIEWED_CUSTOMER_PATH = b"apps/customer/src/app/guest-track.page.ts"
PULL_REVIEWED_CUSTOMER_OLD = b"5d5019c8696a5312b63c1be5ebc213dabb33c432"
PULL_REVIEWED_CUSTOMER_NEW = b"8dae9c55161050180a1103917498ef4205bf2412"
PULL_REVIEWED_BRIDGE_PATHS = {
    b".github/workflows/onprem-staging.yml",
    b"scripts/ops/hda08-publisher-guard.py",
    b"tests/ops/test_hda08_publisher_guard.py",
}
PULL_RAW_DELTA = re.compile(rb":100644 100644 ([0-9a-f]{40}) ([0-9a-f]{40}) M")


def _exact_pins(env):
    commit, tree = env.get("PULL_EXACT_SOURCE", ""), env.get("PULL_EXACT_TREE", "")
    if not commit and not tree:
        return None
    require(re.fullmatch(r"[0-9a-f]{40}", commit) and re.fullmatch(r"[0-9a-f]{40}", tree)
            and commit == env["GITHUB_SHA"])
    return commit.encode("ascii"), tree.encode("ascii")


def _raw_delta(parent, commit, git):
    parts = git("diff-tree", "--no-commit-id", "--raw", "-r", "-z",
                "--no-renames", "--no-abbrev", parent, commit, "--").split(b"\0")
    require(parts[-1] == b"" and len(parts) % 2 == 1)
    result = {}
    for metadata, path in zip(parts[:-1:2], parts[1:-1:2]):
        pair = PULL_RAW_DELTA.fullmatch(metadata)
        require(pair is not None and pair[1] != pair[2] and path not in result)
        result[path] = pair.groups()
    return result


def pull_exact_customer_delta(base, source, pins, git):
    commit, tree = pins
    require(git("rev-parse", "HEAD").strip() == commit
            and git("status", "--porcelain") == b""
            and git("rev-list", "--parents", "-n", "1", source).split()
            == [commit, base.encode("ascii")]
            and git("rev-list", "--parents", "-n", "1", base).split()
            == [base.encode("ascii"), PULL_REVIEWED_RUNTIME_BASE.encode("ascii")]
            and git("rev-parse", source + "^{tree}").strip() == tree)
    require(set(_raw_delta(PULL_REVIEWED_RUNTIME_BASE, base, git)) == PULL_REVIEWED_BRIDGE_PATHS)
    require(_raw_delta(base, source, git) == {
        PULL_REVIEWED_CUSTOMER_PATH: (PULL_REVIEWED_CUSTOMER_OLD, PULL_REVIEWED_CUSTOMER_NEW),
    })
    return "pos-customer-guest-status-a11y"


REPOSITORY = "yiwssx/rcat-pos-system"
REPOSITORY_ID = 1442358980
OWNER_ID = 48784420
REVIEWED_PR = 198
OID = re.compile(r"[0-9a-f]{40}")


def api_get(path):
    # Authenticate fixed public repository reads with the existing job token.
    # Never fall back to anonymous reads or follow redirects.
    token = os.environ.get("GH_TOKEN", "")
    require(bool(token) and token.strip() == token)
    from urllib.request import HTTPRedirectHandler, Request, build_opener

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = build_opener(NoRedirect())
    with opener.open(Request("https://api.github.com/repos/" + REPOSITORY + path,
                             headers={"Accept": "application/vnd.github+json",
                                       "Authorization": "Bearer " + token,
                                      "X-GitHub-Api-Version": "2022-11-28",
                                      "User-Agent": "rcat-hda08-exact-publication"}),
                     timeout=12) as reply:
        data = reply.read(2097153)
    require(0 < len(data) <= 2097152)
    return json.loads(data)


REVIEWED_PRODUCT_PREFIX = "reviewed-product:"
PULL_PRODUCT_RUNTIME = frozenset({
    b"apps/customer/src/app/home.page.ts",
    b"apps/customer/src/app/guest-modifier-choices.component.ts",
    b"apps/merchant/src/app/catalog-list.ts",
    b"apps/merchant/src/app/merchant-tables.css",
    b"apps/merchant/src/app/operational-reports.page.ts",
    b"apps/merchant/src/app/operational-report.domain.ts",
    b"libs/ui/src/pos-thai-type.css",
    b"libs/ui/src/pos-tokens.css",
    b"libs/ui/src/spartan-theme.css",
})
PULL_PRODUCT_TESTS = frozenset({
    b"apps/merchant/src/app/catalog-list.spec.ts",
    b"apps/merchant/src/app/operational-report.domain.spec.ts",
})
PULL_PRODUCT_MODULE = re.compile(
    rb"(?:apps/customer/src/app/(?:guest-menu-view|guest-help)|"
    rb"apps/merchant/src/app/(?:catalog-view|operational-report-view))/"
    rb"[a-z0-9]+(?:-[a-z0-9]+)*(?:\.(?:component|format|view))?(?:\.spec)?\.ts"
)
PULL_PRODUCT_RAW = re.compile(rb":(100644|000000) 100644 ([0-9a-f]{40}) ([0-9a-f]{40}) ([AM])")
PULL_ZERO_OID = b"0" * 40

# A separate enrollment token keeps the original standing scope unchanged.
REVIEWED_COMPONENT_PREFIX = "reviewed-component-v2:"
PULL_COMPONENT_MODULE = re.compile(
    rb"(?:apps/customer/src/app/(?:guest-menu-view|guest-help)|"
    rb"apps/merchant/src/app/(?:catalog-view|operational-report-view|inventory-view|stocktake-view)|"
    rb"libs/ui/src/(?:components|presentation))/"
    rb"(?:[a-z0-9]+(?:-[a-z0-9]+)*/)*"
    rb"[a-z0-9]+(?:-[a-z0-9]+)*(?:\.(?:component|format|view|domain))?(?:\.spec)?\.(?:ts|html|css)"
)
PULL_COMPONENT_PROTECTED = re.compile(
    rb"(?:^|[./-])(?:payment|payments|finance|refund|slip|auth|session|tenant|permission|"
    rb"token|credential|secret|api|route|routes|guard|interceptor|config|index|script|build)(?:[./-]|$)"
)
PULL_COMPONENT_RUNTIME = frozenset({
    b"apps/merchant/src/app/inventory.page.ts",
    b"apps/merchant/src/app/stocktake.page.ts",
    b"apps/merchant/src/app/merchant-catalog.page.ts",
})


def component_module(path):
    return (PULL_COMPONENT_MODULE.fullmatch(path) is not None
            and PULL_COMPONENT_PROTECTED.search(path) is None)



def pull_product_delta(parent, source, git, *, component=False):
    """Existing nonpayment UI areas only; no API, payment, auth or deploy surface."""
    parts = git("diff-tree", "--no-commit-id", "--raw", "-r", "-z",
                "--no-renames", "--no-abbrev", parent, source, "--").split(b"\0")
    require(parts[-1] == b"" and 3 <= len(parts) <= 101 and len(parts) % 2 == 1)
    seen = set()
    runtime_modified = False
    for metadata, path in zip(parts[:-1:2], parts[1:-1:2]):
        row = PULL_PRODUCT_RAW.fullmatch(metadata)
        module = (component_module(path) if component
                  else PULL_PRODUCT_MODULE.fullmatch(path) is not None)
        require(row is not None and path not in seen
                and (path in PULL_PRODUCT_RUNTIME or path in PULL_PRODUCT_TESTS or module
                     or (component and path in PULL_COMPONENT_RUNTIME)))
        mode, old, new, action = row.groups()
        require(old != new and new != PULL_ZERO_OID)
        if action == b"M":
            require(mode == b"100644" and old != PULL_ZERO_OID)
            runtime_modified |= not path.endswith(b".spec.ts")
        else:
            require(mode == b"000000" and old == PULL_ZERO_OID
                    and (module or path in PULL_PRODUCT_TESTS))
        for oid in (old, new):
            if oid == PULL_ZERO_OID:
                continue
            require(0 < int(git("cat-file", "-s", oid.decode("ascii"))) <= 262144)
            blob = git("cat-file", "blob", oid.decode("ascii"))
            require(0 < len(blob) <= 262144 and b"\0" not in blob)
            blob.decode("utf-8")
        seen.add(path)
    require(runtime_modified)
    return sorted(seen)


def reviewed_main(anchor, base, source, start, now, git, api, *, product=False, component=False):
    """Explicit opt-in only. Check every edge since the approved main anchor."""
    require(all(OID.fullmatch(v) and v != "0"*40 for v in (anchor, base, source)))
    history = git("rev-list", "--reverse", "--parents", anchor+".."+source).splitlines()
    if product:
        require(0 < len(history) <= 100
                and git("rev-parse", "HEAD").strip() == source.encode("ascii")
                and git("status", "--porcelain") == b"")
    previous = anchor
    product_delta = None
    for line in history:
        edge = line.split()
        require(len(edge) == 2 and edge[1] == previous.encode())
        child = edge[0].decode("ascii")
        require(OID.fullmatch(child) and child != previous)
        if product:
            product_delta = pull_product_delta(previous, child, git, component=component)
        else:
            rows = git("diff-tree", "--no-commit-id", "--raw", "-r", "-z",
                       "--no-renames", "--no-abbrev", previous, child, "--").split(b"\0")
            require(len(rows) == 3 and rows[1:] == [PULL_PATH.encode(), b""])
            pair = re.fullmatch(rb":100644 100644 ([0-9a-f]{40}) ([0-9a-f]{40}) M", rows[0])
            require(pair is not None and pair[1] != pair[2])
            pull_tokens(*(git("cat-file", "blob", oid.decode()) for oid in pair.groups()))
        matches = api("/commits/"+child+"/pulls?per_page=100")
        require(type(matches) is list and len(matches) == 1)
        number = matches[0]["number"]
        require(type(number) is int and number > 0)
        pins = dict(PULL_PR_HEAD=matches[0]["head"]["sha"],
                    PULL_PR_TREE=git("rev-parse", child+"^{tree}").strip().decode("ascii"))
        reviewed_merge(pins, child, start, now, git, api, number=number, current=source)
        previous = child
    require(history and history[-1].split() == [source.encode(), base.encode()])
    return product_delta if product else len(history)


def reviewed_merge(env, source, start, now, git, api, *, number=REVIEWED_PR, current=None):
    approved_head = env.get("PULL_PR_HEAD", "")
    approved_tree = env.get("PULL_PR_TREE", "")
    require(OID.fullmatch(approved_head) and OID.fullmatch(approved_tree)
         and all(x != "0" * 40 for x in (approved_head, approved_tree))
         and not env.get("PULL_EXACT_SOURCE", "") and not env.get("PULL_EXACT_TREE", "")
         and api is not None)
    pr = api("/pulls/" + str(number))
    require(pr.get("number") == number and pr.get("state") == "closed"
         and pr.get("merged") is True and pr.get("draft") is False
         and pr.get("merge_commit_sha") == source
         and (pr.get("merged_by") or {}).get("id") == OWNER_ID
         and start <= utc_timestamp(pr.get("merged_at")) <= now)
    head, base = pr.get("head") or {}, pr.get("base") or {}
    require(head.get("sha") == approved_head and base.get("ref") == "main"
         and all((ref.get("repo") or {}).get("id") == REPOSITORY_ID
                 and (ref.get("repo") or {}).get("full_name") == REPOSITORY
                 and (ref.get("repo") or {}).get("private") is False
                 for ref in (head, base)))
    reviewed = api("/git/commits/" + approved_head)
    require(reviewed.get("sha") == approved_head
         and (reviewed.get("tree") or {}).get("sha") == approved_tree)
    require(git("rev-parse", source + "^{tree}").strip() == approved_tree.encode())
    require(api("/git/ref/heads/main")["object"]["sha"] == (current or source))


REPAIR_ANCHOR = "729512d9034b6321d337bdfd671e939f5a1a8752"
REPAIR_PRODUCT = "95c77c9fd924ee310b48853dae547110958b7f60"
REPAIR_BASE = "5fe1f81b4ba619879984ca6ec8090e99b5f37e6f"
REPAIR_BASE_TREE = "08c363ecc95993a43b300df5941002159f7a9f21"
REPAIR_TOOLING = {
    b"scripts/ops/hda08-publisher-guard.py",
    b"tests/ops/test_hda08_publisher_guard.py",
}


def reviewed_publication_repair(env, base, source, start, now, git, api):
    """One exact reviewed retry via a genuine publisher repair main push."""
    require(base == env["PULL_BASE"] == REPAIR_BASE)
    require(git("rev-parse", "HEAD").strip() == source.encode("ascii")
            and git("status", "--porcelain") == b""
            and git("rev-parse", base + "^{tree}").strip() == REPAIR_BASE_TREE.encode("ascii"))
    for parent, child in ((REPAIR_ANCHOR, REPAIR_PRODUCT), (REPAIR_PRODUCT, base), (base, source)):
        require(git("rev-list", "--parents", "-n", "1", child).split()
                == [child.encode("ascii"), parent.encode("ascii")])
    product = _raw_delta(REPAIR_ANCHOR, REPAIR_PRODUCT, git)
    token_path = PULL_PATH.encode("ascii")
    require(set(product) == {token_path})
    result = pull_tokens(*(git("cat-file", "blob", oid.decode("ascii")) for oid in product[token_path]))
    require(set(_raw_delta(REPAIR_PRODUCT, base, git)) == REPAIR_TOOLING | {WORKFLOW.encode("ascii")}
            and set(_raw_delta(base, source, git)) == REPAIR_TOOLING)
    refs = api("/commits/" + source + "/pulls?per_page=100")
    require(type(refs) is list and len(refs) == 1 and type(refs[0]) is dict)
    number = refs[0].get("number")
    require(type(number) is int and number > 0)
    reviewed_merge(env, source, start, now, git, api, number=number)
    return result


# One exact maintenance bridge. This is not a standing scope or wildcard.
# The already-reviewed security/dependency source and its complete ancestry
# are immutable Git objects. Only this publisher and its test may change.
MAINTENANCE_CHAIN = (
    ("8d2a20a1a69858bf173813fbc82ed8db2e921a23", "75edeb7679ce84371097f4b09ea4457254d9586e"),
    ("59e73a70d8444aefd2e2bfe7060d1eb5f1da2486", "9daf357a00ab1fa16d3aad4c211fba5c42eba671"),
    ("b5395aaf62f02b8f82d95add160b530bc47e33a0", "cc514a3928aac003b8915a0576511697bd048cc6"),
    ("eeffa047287914ec3440c0b380b97be2ce159ad0", "4748cebe269b23dd3b62db6197cec8446a39a595"),
    ("1541cd5dbc9a49e3b14cc0fdcf8bcea1a10048b7", "3ceb6dfa14b35d0667a7ba1120632c22a94b2396"),
    ("c9813c63651443a8d49306484a92942ded52749d", "052d78544910da16a976b71e4f9fb770467eb6dc"),
    ("5ef456a3c56dce85a36246a0184a179fe90da712", "9bb8db882ef1e18ff87a91fa27ef350ec3f02960"),
)
MAINTENANCE_BASE = MAINTENANCE_CHAIN[-1][0]
MAINTENANCE_TOOLING = {
    b"scripts/ops/hda08-publisher-guard.py",
    b"tests/ops/test_hda08_publisher_guard.py",
}


def reviewed_maintenance_publication(env, base, source, start, now, git, api):
    """Admit one exact owner-approved publication-only push, never a future update."""
    end = utc_timestamp(env.get("PULL_EXPIRES_AT", ""))
    require(start <= now < end <= start + timedelta(hours=2)
            and base == env.get("PULL_BASE") == MAINTENANCE_BASE
            and env.get("GITHUB_SHA") == source
            and git("rev-parse", "HEAD").strip() == source.encode("ascii")
            and git("status", "--porcelain") == b"")
    for index, (commit, tree) in enumerate(MAINTENANCE_CHAIN):
        require(git("rev-parse", commit + "^{tree}").strip() == tree.encode("ascii"))
        if index:
            parent = MAINTENANCE_CHAIN[index - 1][0]
            require(git("rev-list", "--parents", "-n", "1", commit).split()
                    == [commit.encode("ascii"), parent.encode("ascii")])
    require(git("rev-list", "--parents", "-n", "1", source).split()
            == [source.encode("ascii"), base.encode("ascii")]
            and set(_raw_delta(base, source, git)) == MAINTENANCE_TOOLING)
    refs = api("/commits/" + source + "/pulls?per_page=100")
    require(type(refs) is list and len(refs) == 1 and type(refs[0]) is dict)
    number = refs[0].get("number")
    require(type(number) is int and number > 0)
    reviewed_merge(env, source, start, now, git, api, number=number)
    return sorted(MAINTENANCE_TOOLING)


def verify_pull_delta(env, base, source, git, *, now=None, api=None):
    if base == env.get("PULL_BASE") == MAINTENANCE_BASE:
        now = datetime.now(timezone.utc) if now is None else now
        return reviewed_maintenance_publication(
            env, base, source, utc_timestamp(env["PULL_ISSUED_AT"]), now, git, api or api_get)

    if env.get("PULL_BASE", "").startswith((REVIEWED_PRODUCT_PREFIX, REVIEWED_COMPONENT_PREFIX)):
        require(not any(env.get(k) for k in ("PULL_EXACT_SOURCE", "PULL_EXACT_TREE", "PULL_PR_HEAD", "PULL_PR_TREE")))
        now = datetime.now(timezone.utc) if now is None else now
        return reviewed_main(env["PULL_BASE"].split(":", 1)[1], base, source,
                             utc_timestamp(env["PULL_ISSUED_AT"]), now, git, api or api_get,
                             product=True, component=env["PULL_BASE"].startswith(REVIEWED_COMPONENT_PREFIX))
    if env.get("PULL_BASE", "").startswith("reviewed-main:"):
        require(not any(env.get(k) for k in ('PULL_EXACT_SOURCE', 'PULL_EXACT_TREE', 'PULL_PR_HEAD', 'PULL_PR_TREE')))
        now = datetime.now(timezone.utc) if now is None else now
        reviewed_main(env["PULL_BASE"].split(":", 1)[1], base, source,
                      utc_timestamp(env["PULL_ISSUED_AT"]), now, git, api or api_get)
    if any(env.get(k, "") for k in ("PULL_PR_HEAD", "PULL_PR_TREE")):
        now = datetime.now(timezone.utc) if now is None else now
        start = utc_timestamp(env["PULL_ISSUED_AT"])
        api = api_get if api is None else api
        if base == env.get("PULL_BASE") == REPAIR_BASE:
            return reviewed_publication_repair(env, base, source, start, now, git, api)
        reviewed_merge(env, source, start, now, git, api)
        return pull_exact_customer_delta(base, source,
                                         (source.encode(), env["PULL_PR_TREE"].encode()), git)
    pins = _exact_pins(env)
    if pins is not None:
        return pull_exact_customer_delta(base, source, pins, git)
    return pull_delta(base, source, git)


def pull_context(env, event, *, now=None):
    now = datetime.now(timezone.utc) if now is None else now
    start = utc_timestamp(env.get("PULL_ISSUED_AT", ""))
    end = utc_timestamp(env.get("PULL_EXPIRES_AT", ""))
    base, source = env.get("PULL_BASE", ""), env.get("GITHUB_SHA", "")
    if base.startswith(("reviewed-main:", REVIEWED_PRODUCT_PREFIX, REVIEWED_COMPONENT_PREFIX)):
        require(OID.fullmatch(base.split(":", 1)[1]))
        base = event["before"]
    require(start <= now < end <= start + timedelta(days=30)
            and env.get("PULL_ENABLED") == "true"
            and env.get("GITHUB_REPOSITORY") == "yiwssx/rcat-pos-system"
            and env.get("GITHUB_REPOSITORY_ID") == "1442358980"
            and env.get("GITHUB_EVENT_NAME") == "push"
            and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("GITHUB_WORKFLOW_REF") == "yiwssx/rcat-pos-system/" + WORKFLOW + "@refs/heads/main"
            and env.get("GITHUB_RUN_ATTEMPT") == "1"
            and env.get("GITHUB_ACTOR") == env.get("GITHUB_TRIGGERING_ACTOR") == "yiwssx"
            and env.get("GITHUB_ACTOR_ID") == "48784420"
            and re.fullmatch(r"[0-9a-f]{40}", base)
            and re.fullmatch(r"[0-9a-f]{40}", source) and base != source
            and event.get("before") == base and event.get("after") == source
            and event.get("ref") == "refs/heads/main"
            and event.get("deleted") is False and event.get("forced") is False
            and event.get("repository", {}).get("id") == 1442358980
            and event.get("repository", {}).get("private") is False
            and event.get("sender", {}).get("id") == 48784420)
    _exact_pins(env)
    return base, source


def pull_tokens(old, new):
    # Native pull permits only the canonical Spartan radius, not legacy tokens.
    # No structural CSS, palette or payment changes. Full tree mode/path comparison occurs before accepting blobs.
    require(0 < len(old) <= 16384 and 0 < len(new) <= 16384)
    before = old.decode("ascii").splitlines(keepends=True)
    after = new.decode("ascii").splitlines(keepends=True)
    require(len(before) == len(after))
    changed = set()
    for a, b in zip(before, after):
        if a == b:
            continue
        require(a.endswith("\n") and b.endswith("\n"))
        m, n = PULL_TOKEN.fullmatch(a[:-1]), PULL_TOKEN.fullmatch(b[:-1])
        require(m is not None and n is not None and m[1] == n[1] and m[1] not in changed)
        name = m[1]
        require(sum(PULL_TOKEN.fullmatch(x.rstrip("\n")) is not None
                    and PULL_TOKEN.fullmatch(x.rstrip("\n"))[1] == name for x in before) == 1)
        lo, hi = PULL_BOUNDS[name]
        require(old.count(b"--radius:") == 1 and lo <= Decimal(n[2]) <= hi
                and Decimal(m[2]) != Decimal(n[2]))
        changed.add(name)
    require(bool(changed))
    return sorted(changed)


def pull_delta(base, source, git):
    # git is the fixed runner command below, not an issue-supplied shell.
    require(git("rev-parse", "HEAD").strip() == source.encode("ascii")
            and git("rev-parse", "HEAD^1").strip() == base.encode("ascii")
            and git("rev-list","--parents","-n","1",source).split()==[source.encode(),base.encode()]
            and git("status", "--porcelain") == b"")
    rows = git("diff-tree", "--no-commit-id", "--raw", "-r", "-z",
               "--no-renames", "--no-abbrev", base, source, "--").split(b"\0")
    require(len(rows) == 3 and rows[1] == PULL_PATH.encode("ascii") and rows[2] == b"")
    pair = re.fullmatch(rb":100644 100644 ([0-9a-f]{40}) ([0-9a-f]{40}) M", rows[0])
    require(pair is not None and pair[1] != pair[2])
    return pull_tokens(*(git("cat-file", "blob", oid.decode("ascii")) for oid in pair.groups()))


def pull_ci(source, api, *, workflows=None, event="push"):
    workflows = [(wid, name) for wid, name in PULL_CI.items()] if workflows is None else workflows
    repo = "repos/yiwssx/rcat-pos-system"
    data = api(repo + "/actions/runs?head_sha=" + source + "&branch=main&event=" + event + "&per_page=100")
    rows = data["workflow_runs"]
    require(type(rows) is list and data["total_count"] == len(rows) <= 100)
    for wid, name in workflows:
        matches = [r for r in rows if r["workflow_id"] == wid]
        if not matches:
            return False
        require(len(matches) == 1)
        run = matches[0]
        require(run["head_sha"] == source and run["head_branch"] == "main" and run["event"] == event
                and type(run["id"]) is int and run["id"] > 0
                and all(run[k]["id"] == 1442358980 and run[k]["private"] is False
                        for k in ("repository", "head_repository")))
        if run["status"] != "completed":
            return False
        require(run["conclusion"] == "success")
        data = api(repo + "/actions/runs/" + str(run["id"]) + "/jobs?filter=latest&per_page=100")
        jobs = data["jobs"]
        require(type(jobs) is list and data["total_count"] == len(jobs) <= 100)
        actual = [j for j in jobs if j["name"] == name]
        require(len(actual) == 1 and actual[0]["head_sha"] == source
                and actual[0]["run_id"] == run["id"] and actual[0]["status"] == "completed"
                and actual[0]["conclusion"] == "success")
    return True


def maintenance_ci(source, api):
    # Build-and-inspect is already a required same-run job. Independently
    # verify the already-accepted runtime tree's DB/browser gates (these
    # workflows deliberately do not trigger on publisher-only files). The
    # exact tooling-only delta is proved before this function and checked
    # again after it. All three CodeQL analyses must be current-source.
    return (pull_ci(MAINTENANCE_BASE, api, workflows=[
                (404124064, "PostgreSQL 16 migration and RLS integration"),
                (407725434, "chromium-http-ordering"),
            ]) and pull_ci(source, api, event="dynamic", workflows=[
                (476700426, "Analyze (javascript-typescript)"),
                (476700426, "Analyze (actions)"),
                (476700426, "Analyze (python)"),
            ]))


def pull_event(env):
    with open(env["GITHUB_EVENT_PATH"], "rb") as file:
        raw = file.read(1048577)
    require(len(raw) <= 1048576)
    return json.loads(raw)


def pull_gate(env):
    import subprocess
    import time
    event=pull_event(env)
    base, source = pull_context(env, event)
    def command(args):
        return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=30, check=True).stdout
    def git(*args):
        return command(["git", "--no-replace-objects", *args])
    def api(path):
        return json.loads(command(["gh", "api", path]))
    try:
        verify_pull_delta(env, base, source, git)
    except (ValueError, UnicodeError):
        # A noneligible main change remains ordinary CI, not a release.
        print("eligible=false")
        return
    deadline = time.monotonic() + 1200
    while True:
        pull_context(env, event)
        require(api("repos/yiwssx/rcat-pos-system/git/ref/heads/main")["object"]["sha"] == source)
        if pull_ci(source, api) and (base != MAINTENANCE_BASE or maintenance_ci(source, api)):
            break
        require(time.monotonic() < deadline)
        time.sleep(20)
    verify_pull_delta(env, base, source, git)
    print("eligible=true")


if __name__ == "__main__":
    if sys.argv[1:] == ["guard"]:
        guard(os.environ, json.load(sys.stdin))
    elif sys.argv[1:] == ["pull-gate"]:
        pull_gate(os.environ)
    elif sys.argv[1:] == ["pull-context"]:
        pull_context(os.environ,pull_event(os.environ))
    elif sys.argv[1:] == ["pull-recheck"]:
        import subprocess

        def git(*args):
            return subprocess.check_output(["git", "--no-replace-objects", *args],
                                           stdin=subprocess.DEVNULL, timeout=30)
        env = os.environ
        base, source = pull_context(env, pull_event(env))
        verify_pull_delta(env, base, source, git)
    elif sys.argv[1:] == ["manifest"]:
        print(json.dumps(manifest(os.environ), sort_keys=True, separators=(",", ":")))
    else:
        raise SystemExit("invalid fixed operation")
