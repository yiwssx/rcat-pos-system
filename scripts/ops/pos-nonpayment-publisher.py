"""Owner-enrolled one-shot Publisher launcher. Not a deployment or generic API."""
import base64
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from contextlib import contextmanager

API = "https://api.github.com"
POS = "yiwssx/rcat-pos-system"
CONTROL = "yiwssx/rcat-deployment-control"
POS_ID, CONTROL_ID, OWNER = 1442358980, 1450929277, 48784420
PERMS = {"contents": "read", "issues": "read", "metadata": "read"}
ROOT = Path("/etc/rcat-pos-nonpayment-publisher")
STAGE = Path("/etc/rcat-pos-nonpayment-stage")
WORK = Path("/etc/rcat-pos-publisher-work")
EXPORT = Path("/tmp/rcat-pos-publisher-receipt")
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
TOKEN = re.compile(r"[A-Za-z0-9._~-]{30,8192}")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
GIT_ENV = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
           "GIT_TERMINAL_PROMPT": "0", "GIT_NO_REPLACE_OBJECTS": "1"}
CONTEXT = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
           "GITHUB_REPOSITORY": POS, "GITHUB_REPOSITORY_ID": str(POS_ID),
           "GITHUB_REF": "refs/heads/main", "GITHUB_RUN_ATTEMPT": "1",
           "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_ACTOR_ID": str(OWNER),
           "GITHUB_ACTOR": "yiwssx", "GITHUB_TRIGGERING_ACTOR": "yiwssx",
           "GITHUB_JOB": "protected-publisher",
           "GITHUB_WORKFLOW_REF": POS + "/.github/workflows/pos-nonpayment-publisher.yml@refs/heads/main"}


def need(value):
    if not value:
        raise RuntimeError("protected launch refused")


def exact(obj, keys):
    return type(obj) is dict and set(obj) == set(keys.split())


def positive(value):
    return type(value) is int and value > 0


def matches(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def fingerprint(value):
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        need(key not in result)
        result[key] = value
    return result


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique,
                      parse_constant=lambda _: need(False))


def utc(value):
    need(type(value) is str and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value))
    return dt.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)


def now():
    return dt.datetime.now(dt.timezone.utc)


def quota_valid(record, run_id, instant):
    # Owner must independently inspect the actual billing settings and available
    # included storage before supplying this short-lived protected observation.
    # This is NOT a live billing API. No billing credentials enter this job.
    return (exact(record, "kind repository_id hosted_run_id checked_at expires_at zero_overage_stop confirmed_headroom")
            and record["kind"] == "rcat.pos.nonpayment.quota-observation.v1"
            and type(record["repository_id"]) is int and record["repository_id"] == POS_ID
            and type(record["hosted_run_id"]) is int and record["hosted_run_id"] == run_id
            and record["zero_overage_stop"] is True
            and record["confirmed_headroom"] is True
            and utc(record["checked_at"]) <= instant < utc(record["expires_at"])
            <= utc(record["checked_at"]) + dt.timedelta(hours=2))


def validate(cfg, env, instant):
    need(exact(cfg, "control_sha reader issue_number adoption adoption_digest identity identity_digest hosted_run hosted_run_digest quota"))
    need(matches(SHA, cfg["control_sha"]) and positive(cfg["issue_number"])
         and all(env.get(k) == v for k, v in CONTEXT.items()))
    a, i, h, r = (cfg[k] for k in ("adoption", "identity", "hosted_run", "reader"))
    for k in ("adoption", "identity", "hosted_run"):
        need(type(cfg[k]) is dict and matches(DIGEST, cfg[k+"_digest"])
             and fingerprint(cfg[k]) == cfg[k+"_digest"])
    need(matches(SHA, a.get("candidate")) and env.get("GITHUB_SHA") == a["candidate"]
         and env.get("GITHUB_WORKFLOW_SHA") == a["candidate"]
         and positive(h.get("run_id")) and env.get("GITHUB_RUN_ID") == str(h["run_id"])
         and h.get("source") == a["candidate"] and h.get("adoption_digest") == cfg["adoption_digest"]
         and h.get("identity_digest") == cfg["identity_digest"]
         and positive(i.get("app_id")) and positive(i.get("installation_id"))
         and i.get("slug") == "rcat-pos-nonpayment-publisher"
         and exact(r, "app_id installation_id slug bot_id")
         and all(positive(r[k]) for k in ("app_id", "installation_id", "bot_id"))
         and matches(SLUG, r["slug"]) and len(r["slug"]) <= 100
         and r["app_id"] != i["app_id"] and r["installation_id"] != i["installation_id"]
         and r["bot_id"] not in (OWNER, a.get("requester"), a.get("publisher"))
         and quota_valid(cfg["quota"], h["run_id"], instant))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def call(method, endpoint, token, *, body=None, status=200):
    # Fixed internal call sites only: no endpoints or headers from the Issue.
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    req = urllib.request.Request(API + endpoint, method=method,
        data=canonical(body) if body is not None else None,
        headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json", "X-GitHub-Api-Version": "2026-03-10",
                 "User-Agent": "rcat-protected-pos-launcher/1"})
    with op.open(req, timeout=15) as resp:
        need(resp.status == status)
        raw = resp.read(65537)
    if status == 204:
        need(not raw)
        return None
    need(0 < len(raw) <= 65536)
    obj = decode(raw)
    need(type(obj) is dict)
    return obj


def owner(obj):
    return (type(obj) is dict and type(obj.get("id")) is int and obj["id"] == OWNER
            and obj.get("type") == "User" and obj.get("login") == "yiwssx")


def repo(obj, name, repo_id, private):
    return (type(obj) is dict and type(obj.get("id")) is int and obj["id"] == repo_id
            and obj.get("full_name") == name and obj.get("private") is private)


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def write_once(path, raw, mode=0o600):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as f:
        os.fchmod(f.fileno(), mode)
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())


def jwt(app_id, key):
    t = int(now().timestamp())
    message = (b64(b'{"alg":"RS256","typ":"JWT"}') + "." +
               b64(canonical({"iat": t-60, "exp": t+480, "iss": app_id}))).encode("ascii")
    sig = subprocess.run(["/usr/bin/openssl", "dgst", "-sha256", "-sign", str(key)],
                         input=message, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         env=GIT_ENV, check=True, timeout=8).stdout
    need(128 <= len(sig) <= 1024)
    return message.decode("ascii") + "." + b64(sig)


@contextmanager
def reader_token(r, key):
    signed = jwt(r["app_id"], key)
    app = call("GET", "/app", signed)
    need(app.get("id") == r["app_id"] and app.get("slug") == r["slug"]
         and app.get("public") is False and owner(app.get("owner"))
         and app.get("permissions") == PERMS)
    endpoint = "/app/installations/" + str(r["installation_id"])
    inst = call("GET", endpoint, signed)
    need(inst.get("id") == r["installation_id"] and inst.get("app_id") == r["app_id"]
         and inst.get("app_slug") == r["slug"] and owner(inst.get("account"))
         and inst.get("repository_selection") == "selected"
         and "suspended_at" in inst and inst["suspended_at"] is None
         and inst.get("permissions") == PERMS)
    info = call("POST", endpoint+"/access_tokens", signed, status=201,
                body={"repository_ids": [CONTROL_ID], "permissions": PERMS})
    token = info.get("token")
    need(matches(TOKEN, token))
    try:
        repos = info.get("repositories")
        need(type(repos) is list and len(repos) == 1 and repo(repos[0], CONTROL, CONTROL_ID, True)
             and info.get("permissions") == PERMS)
        expires = utc(info.get("expires_at"))
        need(now()+dt.timedelta(minutes=5) < expires <= now()+dt.timedelta(minutes=65))
        bot = call("GET", "/users/" + urllib.parse.quote(r["slug"]+"[bot]", safe=""), token)
        need(bot.get("id") == r["bot_id"] and bot.get("type") == "Bot"
             and bot.get("login") == r["slug"]+"[bot]")
        yield token, bot, expires
    finally:
        call("DELETE", "/installation/token", token, status=204)


def git(*args, token=None):
    env = dict(GIT_ENV)
    if token is not None:
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
                   GIT_CONFIG_VALUE_0="Authorization: Basic " +
                   base64.b64encode(("x-access-token:"+token).encode()).decode())
    result = subprocess.run(["/usr/bin/git", "-c", "http.followRedirects=false",
        "-c", "core.hooksPath=/dev/null", *args], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, check=True, timeout=180)
    need(len(result.stdout) <= 65536)
    return result.stdout


def launch():
    need(os.geteuid() == 0)
    raw = os.environ.pop("RCAT_PUBLISHER_CONFIG")
    pem = os.environ.pop("RCAT_PUBLISHER_PEM").encode("ascii")
    read_pem = os.environ.pop("RCAT_CONTROL_READER_PEM").encode("ascii")
    pos_token = os.environ.pop("RCAT_POS_READ_TOKEN")
    need(len(raw) <= 32768 and 0 < len(pem) <= 16384 and 0 < len(read_pem) <= 16384
         and pem != read_pem and matches(TOKEN, pos_token)
         and not any(os.environ.get(k) for k in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN")))
    cfg = decode(raw)
    validate(cfg, os.environ, now())
    need(repo(call("GET", "/repos/"+POS, pos_token), POS, POS_ID, False))
    # Fresh disposable domain only. Never adopt or reset existing directories.
    os.umask(0o077)
    for folder in (ROOT, STAGE, WORK):
        folder.mkdir(mode=0o700)
    key = ROOT/"app.pem"
    reader_key = WORK/"reader.pem"
    write_once(key, pem)
    write_once(reader_key, read_pem)
    try:
        for folder, name, value in (
            (ROOT, "identity.json", cfg["identity"]),
            (ROOT, "hosted-run.json", cfg["hosted_run"]),
            (STAGE, "recurring-pilot.json", cfg["adoption"])):
            write_once(folder/name, canonical(value))
        with reader_token(cfg["reader"], reader_key) as (token, bot, expires):
            # Only the independently approved exact PRIVATE main commit is
            # executable. Do not checkout or run code from a request or PR.
            need(repo(call("GET", "/repos/"+CONTROL, token), CONTROL, CONTROL_ID, True))
            ref = call("GET", "/repos/"+CONTROL+"/git/ref/heads/main", token)
            need(ref.get("ref") == "refs/heads/main" and
                 type(ref.get("object")) is dict and ref["object"].get("type") == "commit"
                 and ref["object"].get("sha") == cfg["control_sha"])
            src, mirror = WORK/"control", WORK/"pos.git"
            git("init", str(src))
            git("-C", str(src), "fetch", "--no-tags", "--depth=1",
                "https://github.com/"+CONTROL+".git", "+refs/heads/main:refs/heads/main", token=token)
            need(git("-C", str(src), "rev-parse", "refs/heads/main").strip().decode() == cfg["control_sha"])
            git("-C", str(src), "checkout", "--detach", cfg["control_sha"])
            git("init", "--bare", str(mirror))
            git("--git-dir="+str(mirror), "fetch", "--no-tags",
                "https://github.com/"+POS+".git", "+refs/heads/main:refs/heads/main")
            need(git("--git-dir="+str(mirror), "rev-parse", "refs/heads/main").strip().decode()
                 == cfg["adoption"]["candidate"])
            sys.path.insert(0, str(src))
            from rcat_ops.github import GitHub
            from rcat_ops.identity import Principal
            from rcat_ops.pos_nonpayment_publisher import publish_once

            class Reader:
                def token(self):
                    need(now()+dt.timedelta(seconds=60) < expires)
                    return token

                def current_identity(self):
                    self.token()
                    return Principal.from_github(bot)

            class ReadOnly(GitHub):
                def _api(self, method, url, payload=None):
                    need(method == "GET" and payload is None)
                    return super()._api(method, url)

            control = ReadOnly(None, CONTROL, app_provider=Reader())
            pos = ReadOnly(pos_token, POS)
            for client in (control, pos):
                client.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

            def quota():
                return (quota_valid(cfg["quota"], cfg["hosted_run"]["run_id"], now())
                        and repo(pos._api("GET", pos.base), POS, POS_ID, False))

            envelope = publish_once(expected_digest=cfg["adoption_digest"],
                identity_digest=cfg["identity_digest"], control_reader=control, pos_reader=pos,
                issue_number=cfg["issue_number"], mirror=mirror, quota_observer=quota,
                hosted_run_digest=cfg["hosted_run_digest"])
            receipt = (ROOT/"run.json").read_bytes()
            need(0 < len(receipt) <= 8192 and receipt == canonical(envelope))
        # Only sanitized, signed original bytes may be exported; after both
        # installation tokens have been revoked. No identity, key or Issue body.
    finally:
        key.unlink(missing_ok=True)
        for path in (ROOT/"identity.json", ROOT/"hosted-run.json", STAGE/"recurring-pilot.json"):
            path.unlink(missing_ok=True)
        shutil.rmtree(WORK)
    EXPORT.mkdir(mode=0o755)
    os.chmod(EXPORT, 0o755)
    write_once(EXPORT/"run.json", receipt, 0o644)


if __name__ == "__main__":
    try:
        launch()
    except Exception:
        # Never emit private exception text, token, key, request or Git output.
        print("Protected Publisher refused or outcome unconfirmed; do not retry.", file=sys.stderr)
        sys.exit(1)
