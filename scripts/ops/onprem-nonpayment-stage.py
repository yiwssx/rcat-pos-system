#!/usr/bin/env python3
"""Read-only config admission for the proposed isolated POS non-payment target.

No Docker calls, shell evaluation, installation, deployment, credential change,
artifact signature claim, or receipt/authorization creation. An independently
authorized Host setup and separate Stage policy are still necessary.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import stat
import sys

ROOT = Path("/etc/rcat-pos-nonpayment-stage")
SOURCE = Path("/opt/rcat-pos-nonpayment-stage/source")
DIGESTS = tuple("RCAT_NONPAYMENT_" + service + "_DIGEST"
                for service in ("API", "CUSTOMER", "POSTGRES", "SETUP"))
SECRETS = tuple("RCAT_NONPAYMENT_" + name
                for name in ("AUTH_PASSWORD", "TENANT_PASSWORD", "PEPPER"))
KEYS = set(DIGESTS + SECRETS)
DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
HEX = re.compile(r"[0-9a-f]{64}\Z")


class Refused(ValueError):
    pass


def parse_config(raw: bytes, db_secret: bytes) -> dict[str, str]:
    """Strict assignment format; no shell sourcing, expansion or unknown keys."""
    if not 0 < len(raw) <= 8192 or not 64 <= len(db_secret) <= 65:
        raise Refused("invalid bounded configuration length")
    try:
        lines = raw.decode("ascii").splitlines()
        database_password = db_secret.decode("ascii").removesuffix("\n")
    except UnicodeError as exc:
        raise Refused("configuration must be ASCII") from exc
    # Reject CR, controls and whitespace in all noncomment assignment lines.
    if b"\r" in raw or any(byte < 32 and byte != 10 for byte in raw):
        raise Refused("unexpected control character")
    values: dict[str, str] = {}
    for line in lines:
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or key not in KEYS or key in values:
            raise Refused("unexpected or duplicate configuration key")
        if (DIGEST if key in DIGESTS else HEX).fullmatch(value) is None:
            raise Refused("invalid immutable digest or generated secret")
        values[key] = value
    if set(values) != KEYS or HEX.fullmatch(database_password) is None:
        raise Refused("incomplete or invalid isolated configuration")
    if (len({values[k] for k in DIGESTS}) != len(DIGESTS)
            or len({database_password, *(values[k] for k in SECRETS)}) != len(SECRETS) + 1):
        raise Refused("distinct image subjects and independent secret values required")
    return values


def read_private(path: Path, maximum: int) -> bytes:
    """Root-only bounded file, no symlinks or mutable ancestor directories."""
    base = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
    dfd = os.open("/", base | os.O_DIRECTORY)
    try:
        for component in path.parts[1:-1]:
            next_fd = os.open(component, base | os.O_DIRECTORY, dir_fd=dfd)
            os.close(dfd)
            dfd = next_fd
            info = os.fstat(dfd)
            if info.st_uid != 0 or info.st_mode & 0o022:
                raise Refused("unsafe protected ancestor")
        if stat.S_IMODE(os.fstat(dfd).st_mode) != 0o700:
            raise Refused("protected directory must be root-private")
        fd = os.open(path.name, base | os.O_NONBLOCK, dir_fd=dfd)
        with os.fdopen(fd, "rb") as f:
            before = os.fstat(f.fileno())
            if not (stat.S_ISREG(before.st_mode) and before.st_uid == 0
                    and stat.S_IMODE(before.st_mode) == 0o600 and before.st_nlink == 1
                    and 0 < before.st_size <= maximum):
                raise Refused("unsafe protected file")
            raw = f.read(maximum + 1)
            after = os.fstat(f.fileno())
            if len(raw) != before.st_size or (before.st_mtime_ns, before.st_ctime_ns,
                    before.st_size) != (after.st_mtime_ns, after.st_ctime_ns, after.st_size):
                raise Refused("protected file changed during read")
            return raw
    finally:
        os.close(dfd)


def main() -> int:
    try:
        if (sys.argv[1:] != ["config-check"] or os.geteuid() != 0
                or Path(__file__).resolve().parents[2] != SOURCE):
            raise Refused("config-check only from the authorized isolated checkout as local root")
        # Do not interpret inherited Compose variables/contexts or read the pilot.
        parse_config(read_private(ROOT / "stage.env", 8192),
                     read_private(ROOT / "db-password", 65))
        print("NONPAYMENT_CONFIG_FORMAT=PASS; HOST/ARTIFACT/RUNTIME/DEPLOYMENT=NOT_VERIFIED")
        return 0
    except (Refused, OSError):
        # Never display paths, configuration values or OS errors that may
        # reveal protected information.
        print("NONPAYMENT_CONFIG_BLOCKED: isolated protected configuration is unavailable or invalid",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
