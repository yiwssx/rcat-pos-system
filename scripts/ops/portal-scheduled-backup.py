#!/usr/bin/env python3
"""Additive, online backup of the authorized RCAT POS Staging portal only.

This is NOT the non-payment G4 operations helper. No container lifecycle,
database mutation, receiver/policy changes, repository initialization or
retention/deletion actions are implemented. The install is an operator gate.
"""
from __future__ import annotations

import argparse
import datetime as dt
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile

APPROVAL = "rcat-pos-portal-online-backup-v1"
ROOT = Path("/opt/rcat-pos-system")
STATE = Path("/var/lib/rcat-pos-portal-backup")
APPROVAL_FILE = Path("/etc/rcat-pos/portal-backup.approved")
REMOTE = "rcat-pos-backup:"
DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]
DBA = "rcat_pos_staging_dba"
DB = "rcat_pos_staging"
MIN_FREE = 256 * 1024 * 1024
# Unknown provider quota is not unlimited: use a conservative, measured
# repository-only budget with the same minimum headroom and growth gate.
UNKNOWN_QUOTA_BUDGET = 512 * 1024 * 1024
TAG = ["--tag", "rcat-pos-staging", "--tag", "rcat-pos-portal"]
DB_FILE = "rcat-pos-staging.dump"
ROLES_FILE = "rcat-pos-staging-roles.sql"
KEYS = ("RCAT_POS_ENVIRONMENT", "RESTIC_REPOSITORY", "RESTIC_PASSWORD_FILE", "RCLONE_CONFIG")
PSQL_SETUP = (
    'test "$POSTGRES_DB" = rcat_pos_staging; '
    'test "$POSTGRES_USER" = rcat_pos_staging_dba; '
    'test -s /run/secrets/staging_pg_password; PGPASSWORD="$(cat /run/secrets/staging_pg_password)"; export PGPASSWORD; '
)


class Blocked(Exception):
    pass


def require(ok: bool, label: str) -> None:
    if not ok:
        raise Blocked(label)


def protected(path: Path) -> None:
    """Never follow a symlink or use another user's secret/approval file."""
    require(path.is_absolute() and path.resolve(strict=True) == path, "invalid protected path")
    info = path.stat()
    require(stat.S_ISREG(info.st_mode) and info.st_size > 0
            and info.st_uid == os.geteuid() and not info.st_mode & 0o077,
            "protected file must be nonempty, owner-only and owned by operator")


def read_config(root: Path) -> dict[str, str]:
    path = root / ".env.portal"
    protected(path)
    result: dict[str, str] = {}
    # Read only the four needed literal values, never source shell code or
    # export OAuth, application or bank-related secrets to child processes.
    for line in path.read_text().splitlines():
        match = re.match(r"^([A-Z_]+)=(.*)$", line)
        if match and match[1] in KEYS:
            key = match[1]
            require(key not in result, "duplicate backup configuration entry")
            values = shlex.split(match[2], comments=True, posix=True)
            require(len(values) == 1, "invalid backup configuration literal")
            result[key] = values[0]
    require(result.get("RCAT_POS_ENVIRONMENT", "staging") == "staging", "not staging")
    require(result.get("RESTIC_REPOSITORY", "").startswith("rclone:" + REMOTE),
            "expected approved existing Google Drive repository")
    secrets = root / ".secrets/drive-backup"
    for key, filename in (("RCLONE_CONFIG", "rclone.conf"), ("RESTIC_PASSWORD_FILE", "restic.password")):
        path = secrets / filename
        require(result.get(key) == str(path), "unexpected backup credential path")
        protected(path)
    return result


def child_env(config: dict[str, str], state: Path) -> dict[str, str]:
    return {"PATH": os.environ["PATH"], "HOME": str(Path.home()),
            "LC_ALL": "C", "RESTIC_CACHE_DIR": str(state / "cache"),
            **{k: config[k] for k in KEYS[1:]}}


def call(argv: list[str], env: dict[str, str], label: str, timeout: int = 120) -> str:
    try:
        value = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=timeout)
        require(value.returncode == 0, label + " failed (exit " + str(value.returncode) + ")")
        return value.stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Blocked(label + " unavailable or timed out") from exc


@dataclass(frozen=True)
class Capacity:
    available: int
    repository_bytes: int | None = None

    def report(self) -> str:
        if self.repository_bytes is None:
            return f"DRIVE_CAPACITY=PASS FREE_BYTES={self.available}"
        return ("DRIVE_CAPACITY=UNREPORTED "
                f"REPOSITORY_BYTES={self.repository_bytes} "
                f"REPOSITORY_BUDGET_BYTES={UNKNOWN_QUOTA_BUDGET} "
                f"REPOSITORY_BUDGET_HEADROOM_BYTES={self.available}")


def capacity(env: dict[str, str]) -> Capacity:
    quota = json.loads(call(["rclone", "about", REMOTE, "--json"], env, "Drive quota"))
    require(isinstance(quota, dict), "invalid Drive quota response")
    if "free" in quota:
        free = quota["free"]
        require(type(free) is int and free >= MIN_FREE, "Drive free capacity invalid or below 256 MiB")
        return Capacity(free)
    # Observed operator response: {}. rclone omits values not supplied by a
    # backend. Never equate an omitted quota with unlimited free storage.
    # Reject inconsistent/malformed reports rather than bypass a known limit.
    require("total" not in quota and set(quota) <= {"used", "trashed", "other", "objects"}
            and all(type(v) is int and v >= 0 for v in quota.values()),
            "incomplete or invalid Drive quota response")
    repository = env["RESTIC_REPOSITORY"].removeprefix("rclone:")
    require(repository.startswith(REMOTE), "unexpected measured repository")
    usage = json.loads(call(["rclone", "size", repository, "--json", "--fast-list"],
                            env, "repository size", 300))
    require(isinstance(usage, dict), "invalid repository size response")
    size, count, sizeless = usage.get("bytes"), usage.get("count"), usage.get("sizeless", 0)
    require(type(size) is int and size > 0 and type(count) is int and count > 0
            and type(sizeless) is int and sizeless == 0, "repository size unavailable or incomplete")
    remaining = UNKNOWN_QUOTA_BUDGET - size
    require(remaining >= MIN_FREE, "unreported Drive quota: repository budget headroom below 256 MiB")
    return Capacity(remaining, size)


def preflight(root: Path, env: dict[str, str]) -> tuple[str, Capacity]:
    # Identify the running container, not a mutable Compose release tag.
    # Exact local Docker socket, project, service and portal-manifest identity.
    ids = call(DOCKER + ["ps", "--no-trunc", "--filter", "label=com.docker.compose.project=rcat-pos-staging",
                         "--filter", "label=com.docker.compose.service=postgres",
                         "--format", "{{.ID}}"], env, "portal database discovery").splitlines()
    require(len(ids) == 1 and re.fullmatch(r"[0-9a-f]{64}", ids[0]) is not None,
            "expected exactly one running Staging database")
    cid = ids[0]
    fmt = '{{json .Config.Labels}}'
    labels = json.loads(call(DOCKER + ["inspect", "-f", fmt, cid], env, "portal identity"))
    require(labels.get("com.docker.compose.project.working_dir") == str(root)
            and labels.get("com.docker.compose.project.config_files") == str(root / "compose.portal.yaml")
            and labels.get("com.docker.compose.project") == "rcat-pos-staging"
            and labels.get("com.docker.compose.service") == "postgres",
            "database not owned by the selected single-entry Staging portal")
    version = call(DOCKER + ["exec", cid, "sh", "-ec", PSQL_SETUP +
                   'exec postgres --version'], env, "database identity")
    require(re.search(r"PostgreSQL\) 16\.", version) is not None, "expected PostgreSQL 16")
    # Prove current repository access, never initialize a repository.
    snapshots = json.loads(call(["restic", "snapshots", "--json", "--tag", "rcat-pos-staging,rcat-pos-portal,postgres16"],
                                env, "encrypted repository access"))
    require(isinstance(snapshots, list) and bool(snapshots), "no existing portal database snapshot")
    return cid, capacity(env)


def backup(env: dict[str, str], cid: str, run: str, filename: str, role_dump: bool) -> tuple[str, int]:
    command = ("exec pg_dumpall --no-password --roles-only --no-role-passwords "
               f"-U {DBA} -l {DB}" if role_dump else
               f"exec pg_dump --no-password -U {DBA} -d {DB} --format=custom --lock-wait-timeout=30s")
    tags = ["--tag", "rcat-pos-portal-roles"] if role_dump else ["--tag", "postgres16"]
    # stdin-from-command cancels an incomplete snapshot on producer failure.
    rows = call(["restic", "backup", "--json", "--stdin-from-command", "--stdin-filename", filename,
                 *TAG, *tags, "--tag", run, "--", *DOCKER, "exec", cid, "sh", "-ec", PSQL_SETUP + command],
                env, "roles backup" if role_dump else "database backup", 1800)
    summaries = [row for row in map(json.loads, rows.splitlines()) if row.get("message_type") == "summary"]
    require(len(summaries) == 1, "backup summary missing")
    summary = summaries[0]
    sid = summary.get("snapshot_id")
    size = summary.get("total_bytes_processed")
    require(isinstance(sid, str) and re.fullmatch(r"[0-9a-f]{64}", sid) is not None
            and type(size) is int and size > 0, "invalid snapshot summary")
    return sid, size


def readback(env: dict[str, str], cid: str, sid: str, filename: str, role_dump: bool) -> None:
    # Authenticate/read every byte from Drive. The database parser generates
    # SQL to /dev/null, never connects to a database and never restores live.
    command = ["restic", "dump", sid, "/" + filename]
    if role_dump:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, env=env, timeout=900)
        require(result.returncode == 0, "roles snapshot readback failed")
        return
    source = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env)
    try:
        assert source.stdout is not None
        result = subprocess.run(DOCKER + ["exec", "-i", cid, "pg_restore", "--file=/dev/null"],
                                stdin=source.stdout, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, env=env, timeout=900)
        source.stdout.close()
        require(source.wait(timeout=60) == 0 and result.returncode == 0,
                "database archive readback or parsing failed")
    finally:
        if source.poll() is None:
            source.kill()
            source.wait()


def save_receipt(state: Path, receipt: dict) -> None:
    fd, name = tempfile.mkstemp(dir=state, prefix=".receipt-")
    try:
        with os.fdopen(fd, "w") as file:
            json.dump(receipt, file, separators=(",", ":"))
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, state / "last-success.json")
    finally:
        if os.path.exists(name):
            os.unlink(name)


def lockfile(path: Path):
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        os.close(fd)
        raise Blocked("unsafe lock file")
    return os.fdopen(fd, "r+")


def operate(args: argparse.Namespace) -> None:
    root, state = args.portal_root, args.state_dir
    config = read_config(root)
    if args.action == "backup":
        require(args.apply, "--apply required")
        protected(args.approval_file)
        require(args.approval_file.read_text().strip() == APPROVAL, "backup-only owner approval required")
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = state.stat()
    require(not state.is_symlink() and info.st_uid == os.geteuid() and not info.st_mode & 0o077,
            "state directory must be owner-only")
    env = child_env(config, state)
    with lockfile(state / "backup.lock") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Blocked("backup already running") from exc
        # Coordinate with the proven migration-054 rollout lock. This is not
        # permission to deploy; future schema-changing rollouts must coordinate.
        with lockfile(args.rollout_lock) as rollout:
            try:
                fcntl.flock(rollout, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Blocked("migration rollout active; backup deferred") from exc
            cid, space = preflight(root, env)
            print(space.report(), flush=True)
            prior_receipt = state / "last-success.json"
            if prior_receipt.exists():
                protected(prior_receipt)
                last = json.loads(prior_receipt.read_text())
                previous_size = last["databaseBytes"] + last["roleBytes"]
                require(type(previous_size) is int and previous_size > 0
                        and space.available >= max(MIN_FREE, 60 * previous_size),
                        "insufficient projected capacity; retention not authorized")
            if args.action == "check":
                print("PORTAL_BACKUP_PREFLIGHT=PASS", flush=True)
                return
            since = dt.datetime.now(dt.timezone.utc)
            run = "rcat-pos-backup-" + since.strftime("%Y%m%dT%H%M%S%fZ")
            roles_id, roles_size = backup(env, cid, run, ROLES_FILE, True)
            readback(env, cid, roles_id, ROLES_FILE, True)
            db_id, db_size = backup(env, cid, run, DB_FILE, False)
            readback(env, cid, db_id, DB_FILE, False)
            # Conservative 30-day full-copy projection, even without dedup.
            projected = 60 * (roles_size + db_size)
            save_receipt(state, {
                "backupStartedAt": since.isoformat(),
                "verifiedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
                "databaseSnapshot": db_id, "rolesSnapshot": roles_id,
                "databaseBytes": db_size, "roleBytes": roles_size, "runTag": run,
                "readbackVerified": True, "isolatedRestoreRepeated": False,
            })
            space = capacity(env)
            print(space.report(), flush=True)
            require(space.available >= max(MIN_FREE, projected), "verified backup saved, but insufficient 30-day capacity; no deletion authorized")
            print(f"RCAT_POS_PORTAL_BACKUP=PASS DATABASE_BYTES={db_size} ROLE_BYTES={roles_size} "
                  f"PROJECTED_30DAY_BYTES={projected}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "backup"))
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--portal-root", type=Path, default=ROOT)
    parser.add_argument("--state-dir", type=Path, default=STATE)
    parser.add_argument("--approval-file", type=Path, default=APPROVAL_FILE)
    parser.add_argument("--rollout-lock", type=Path, default=Path("/run/lock/rcat-pos-staging-054.lock"))
    args = parser.parse_args()
    os.umask(0o077)
    try:
        operate(args)
        return 0
    except Blocked as exc:
        print("RCAT_POS_PORTAL_BACKUP=BLOCKED " + str(exc), file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        # Do not leak raw paths, secret configuration, or subprocess stderr.
        print("RCAT_POS_PORTAL_BACKUP=BLOCKED invalid configuration or unreadable backup", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
