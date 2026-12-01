"""Pure guard and manifest producer for the proposed POS publisher bootstrap."""
from datetime import datetime, timedelta, timezone
import json
import os
import re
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


if __name__ == "__main__":
    if sys.argv[1:] == ["guard"]:
        guard(os.environ, json.load(sys.stdin))
    elif sys.argv[1:] == ["manifest"]:
        print(json.dumps(manifest(os.environ), sort_keys=True, separators=(",", ":")))
    else:
        raise SystemExit("invalid fixed operation")
