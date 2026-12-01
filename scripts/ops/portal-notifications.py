#!/usr/bin/env python3
"""RCAT POS fixed-code GitHub alerts. No control-plane or application operations."""
from __future__ import annotations

import base64
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import uuid

LIB = Path("/usr/local/lib/rcat-pos")
CONF = Path("/etc/rcat-pos/portal-notifications")
STATE = Path("/var/lib/rcat-pos-portal-notifications")
BACKUP = Path("/var/lib/rcat-pos-portal-backup")
REPO = "yiwssx/rcat-pos-system"
REPO_ID = 1442358980
ISSUE = "/repos/" + REPO + "/issues/81"
OWNER_ID = 48784420
APP_NAME = "RCAT POS Ops Notifier"
PERMISSIONS = {"issues": "write", "metadata": "read"}
CODES = {"BACKUP_ATTENTION", "BACKUP_OVERDUE", "BACKUP_RPO_BREACH",
         "WATCHDOG_ATTENTION", "RETENTION_ATTENTION"}


class Blocked(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Blocked(reason)


def protected(path, directory=False, private=True):
    s = path.stat()
    require(path.resolve(strict=True) == path and s.st_uid == 0
            and not s.st_mode & (0o077 if private else 0o022)
            and (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)),
            "PROTECTED_PATH_INVALID")


def b64(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def jwt(app_id, key, now):
    epoch = int(now.timestamp())
    payload = b64(b'{"alg":"RS256","typ":"JWT"}') + "." + b64(json.dumps(
        {"iat": epoch - 60, "exp": epoch + 480, "iss": str(app_id)},
        separators=(",", ":")).encode())
    signed = subprocess.run(["/usr/bin/openssl", "dgst", "-sha256", "-sign", str(key)],
                            input=payload.encode(), capture_output=True, timeout=10)
    require(signed.returncode == 0 and len(signed.stdout) >= 256, "APP_SIGNATURE_FAILED")
    return payload + "." + b64(signed.stdout)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Blocked("GITHUB_REDIRECT_REFUSED")


def request(method, path, token, data=None):
    # Only the fixed canonical API host, no inherited proxy, no redirects.
    req = urllib.request.Request("https://api.github.com" + path,
        data=None if data is None else json.dumps(data).encode(), method=method,
        headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json",
                 "User-Agent": "rcat-pos-ops-notifier"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(req, timeout=15) as res:
        raw = res.read(2_000_001)
        require(len(raw) <= 2_000_000, "GITHUB_RESPONSE_TOO_LARGE")
        return json.loads(raw) if raw else None


def authenticate(config, key, now, api=request, sign=jwt):
    require(isinstance(config, dict) and set(config) == {"appId", "installationId"}
            and all(type(v) is int and v > 0 for v in config.values()), "APP_CONFIG_INVALID")
    app_id, installation = config["appId"], config["installationId"]
    bearer = sign(app_id, key, now)
    app = api("GET", "/app", bearer)
    require(app["id"] == app_id and app["name"] == APP_NAME
            and app["owner"]["id"] == OWNER_ID and app.get("permissions") == PERMISSIONS
            and app.get("events") == [], "APP_IDENTITY_OR_PERMISSIONS_INVALID")
    slug = app["slug"]
    require(isinstance(slug, str) and re.fullmatch(r"[a-z0-9-]{1,80}", slug), "APP_IDENTITY_INVALID")
    installation_path = "/app/installations/" + str(installation)
    details = api("GET", installation_path, bearer)
    require(details["id"] == installation and details["app_id"] == app_id
            and details["account"]["id"] == OWNER_ID and details["repository_selection"] == "selected"
            and details.get("permissions") == PERMISSIONS and details.get("suspended_at") is None,
            "APP_INSTALLATION_SCOPE_INVALID")
    # First inspect the installation's *full* repository set (without limiting
    # the first token), then require the one exact authorized target.
    full = api("POST", installation_path + "/access_tokens", bearer, {"permissions": PERMISSIONS})
    token = full["token"]
    require(isinstance(token, str) and token, "TOKEN_SCOPE_INVALID")
    try:
        require(full.get("permissions") == PERMISSIONS, "TOKEN_SCOPE_INVALID")
        repositories = api("GET", "/installation/repositories?per_page=2", token)
        require(repositories["total_count"] == 1 and len(repositories["repositories"]) == 1
                and repositories["repositories"][0]["id"] == REPO_ID
                and repositories["repositories"][0]["full_name"] == REPO, "REPOSITORY_SCOPE_INVALID")
    finally:
        api("DELETE", "/installation/token", token)
    scoped = api("POST", installation_path + "/access_tokens", bearer,
                 {"repository_ids": [REPO_ID], "permissions": PERMISSIONS})
    token = scoped.get("token")
    require(isinstance(token, str) and token, "TOKEN_SCOPE_INVALID")
    if scoped.get("permissions") != PERMISSIONS:
        api("DELETE", "/installation/token", token)
        raise Blocked("TOKEN_SCOPE_INVALID")
    return token, slug + "[bot]"


def unit_ok(show, name):
    timer = show(name + ".timer", ("LoadState", "ActiveState", "SubState", "UnitFileState"))
    service = show(name + ".service", ("LoadState", "ActiveState", "Result"))
    return (timer["LoadState"] == "loaded" and timer["ActiveState"] == "active"
            and timer["SubState"] in {"waiting", "running"} and timer["UnitFileState"] == "enabled"
            and service["LoadState"] == "loaded" and service["Result"] == "success"
            and service["ActiveState"] in {"inactive", "activating", "active", "deactivating"})


def collect(watchdog, now):
    codes = []
    show = watchdog["unit_state"]
    try:
        age = watchdog["inspect"](BACKUP, now)
        if age >= watchdog["RPO_SECONDS"]:
            codes.append("BACKUP_RPO_BREACH")
        elif age >= watchdog["WARNING_SECONDS"]:
            codes.append("BACKUP_OVERDUE")
    except Exception:
        codes.append("BACKUP_ATTENTION")
    for unit, code in (("watchdog", "WATCHDOG_ATTENTION"), ("retention", "RETENTION_ATTENTION")):
        try:
            if not unit_ok(show, "rcat-pos-portal-" + unit):
                codes.append(code)
        except Exception:
            codes.append(code)
    return sorted(codes)


def valid_codes(codes):
    return isinstance(codes, list) and all(isinstance(c, str) and c in CODES for c in codes) and codes == sorted(set(codes))


def next_event(state, codes, now, test=False):
    if state["pending"] is not None:
        return state["pending"]
    if test:
        if state["testSent"]:
            return None
        kind = "TEST"
        codes = []
    else:
        if codes == state["last"]:
            return None
        kind = "ATTENTION" if codes else "RECOVERED"
    return {"id": uuid.uuid4().hex, "kind": kind, "codes": codes,
            "created": now.isoformat()}


def validate_event(event):
    require(isinstance(event, dict) and set(event) == {"id", "kind", "codes", "created"}
            and isinstance(event["id"], str) and re.fullmatch(r"[0-9a-f]{32}", event["id"])
            and event["kind"] in {"TEST", "ATTENTION", "RECOVERED"} and valid_codes(event["codes"])
            and bool(event["codes"]) == (event["kind"] == "ATTENTION"), "NOTIFIER_STATE_INVALID")
    created = dt.datetime.fromisoformat(event["created"])
    require(created.tzinfo is not None, "NOTIFIER_STATE_INVALID")
    return created


def body(event):
    validate_event(event)
    status = ", ".join(event["codes"]) if event["codes"] else event["kind"]
    # Public issue; no raw logs, paths, snapshot IDs, host names, customer
    # identifiers, secrets or exception text may cross this boundary.
    return ("@yiwssx RCAT POS maintenance notification: **" + status +
            "**. " + ("Delivery test; no incident or data deletion." if event["kind"] == "TEST"
              else "Check the authorized local operations journal." if event["codes"]
              else "Previously reported maintenance checks recovered.") +
            "\n\n<!-- rcat-pos-notify:" + event["id"] + " -->")


def deliver(api, token, author, event):
    expected = body(event)
    since = (validate_event(event) - dt.timedelta(minutes=2)).isoformat()
    # Persist event before send. If delivery succeeded but response/receipt
    # was lost, match the exact bot-authored comment before retrying POST.
    rows = api("GET", ISSUE + "/comments?" + urllib.parse.urlencode({"since": since, "per_page": 100}), token)
    require(isinstance(rows, list) and len(rows) < 100, "COMMENT_INVENTORY_LIMIT")
    matches = [c for c in rows if c.get("body") == expected
               and c.get("user", {}).get("login") == author and c.get("user", {}).get("type") == "Bot"]
    require(len(matches) <= 1, "DUPLICATE_DELIVERY")
    if matches:
        return
    result = api("POST", ISSUE + "/comments", token, {"body": expected})
    require(result.get("body") == expected and result.get("user", {}).get("login") == author
            and result.get("user", {}).get("type") == "Bot" and type(result.get("id")) is int,
            "DELIVERY_UNVERIFIED")


def save(path, state):
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as out:
            json.dump(state, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def operate(test):
    require(os.geteuid() == 0 and Path(__file__).resolve().parent == LIB, "INSTALLED_OPERATOR_REQUIRED")
    for path in (LIB,):
        protected(path, True, False)
    for path in (CONF, STATE):
        protected(path, True)
    for path in (CONF / "app.json", CONF / "app.pem"):
        protected(path)
    protected(LIB / "portal-watchdog.py", private=False)
    config = json.loads((CONF / "app.json").read_text())
    lock = os.open(STATE / "lock", os.O_NOFOLLOW | os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(lock, "r+") as fd:
        protected(STATE / "lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = STATE / "last.json"
        if path.exists():
            protected(path)
            state = json.loads(path.read_text())
        else:
            require(test, "INITIAL_DELIVERY_REQUIRED")
            state = {"last": [], "testSent": False, "pending": None}
        require(set(state) == {"last", "testSent", "pending"} and valid_codes(state["last"])
                and type(state["testSent"]) is bool, "NOTIFIER_STATE_INVALID")
        now = dt.datetime.now(dt.timezone.utc)
        watchdog = runpy.run_path(str(LIB / "portal-watchdog.py"))
        event = next_event(state, collect(watchdog, now), now, test)
        if event is None:
            print("PORTAL_GITHUB_NOTIFICATIONS=PASS NO_NEW_EVENT=yes")
            return
        validate_event(event)
        state["pending"] = event
        save(path, state)
        token, author = authenticate(config, CONF / "app.pem", now)
        try:
            deliver(request, token, author, event)
        finally:
            # Short-lived installation tokens expire even if revoke fails.
            request("DELETE", "/installation/token", token)
        if event["kind"] == "TEST":
            state["testSent"] = True
        else:
            state["last"] = event["codes"]
        state["pending"] = None
        save(path, state)
        print("PORTAL_GITHUB_NOTIFICATIONS=PASS DELIVERY=" + event["kind"])


def main():
    os.umask(0o077)
    if sys.argv[1:] not in (["--test"], ["--run"]):
        return 1
    try:
        operate(sys.argv[1:] == ["--test"])
        return 0
    except Blocked as exc:
        print("PORTAL_GITHUB_NOTIFICATIONS=BLOCKED REASON=" + str(exc), file=sys.stderr)
    except Exception:
        print("PORTAL_GITHUB_NOTIFICATIONS=BLOCKED REASON=PROTECTED_OPERATION_FAILED", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
