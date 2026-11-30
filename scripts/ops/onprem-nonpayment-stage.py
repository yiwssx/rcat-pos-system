#!/usr/bin/env python3
"""Read-only config admission for the proposed isolated POS non-payment target.

No Docker calls, shell evaluation, installation, deployment, credential change,
artifact signature claim, or receipt/authorization creation. An independently
authorized Host setup and separate Stage policy are still necessary.
"""
from __future__ import annotations

import os
import hashlib
import json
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
# The exact reviewed, immutable standalone manifest from #187. Changing this
# file requires a new source review of its complete privilege/isolation delta.
COMPOSE_BLOB = "158d723e1f1e24298f3bb06444dda9d275c8647d"
COMPOSE_SHA256 = "adf263cc932bbf6b45f258c2dac64bb4436cdeef5497139347b7746661957293"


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


def _unique_json(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Refused("duplicate Compose JSON field")
        result[key] = value
    return result


def _invalid_constant(_):
    raise Refused("invalid Compose JSON constant")


def _object(raw: bytes, maximum: int) -> dict:
    if not 0 < len(raw) <= maximum:
        raise Refused("invalid bounded Compose JSON length")
    value = json.loads(raw, object_pairs_hook=_unique_json,
                       parse_constant=_invalid_constant)
    if not isinstance(value, dict):
        raise Refused("invalid Compose JSON object")
    return value


def _drop_default(value, key, default):
    # Only known, exact Compose defaults may disappear during normalization.
    if key in value and json.dumps(value[key], sort_keys=True) == json.dumps(default, sort_keys=True):
        del value[key]


def _renormalize(service, expected):
    """Convert only reviewed Compose long-form defaults back to short form."""
    # compose-go v2.10.2 deliberately serializes these omitted fields as
    # null (inherit the immutable image defaults). Empty string/list or a
    # command/entrypoint supplied where none was reviewed is not equivalent.
    for key in ("command", "entrypoint"):
        if key not in expected:
            _drop_default(service, key, None)
    if "networks" in service:
        nets = service["networks"]
        if not isinstance(nets, dict) or any(v is not None and v != {} for v in nets.values()):
            raise Refused("unexpected service network options")
        service["networks"] = sorted(nets)
    if "depends_on" in service:
        for value in service["depends_on"].values():
            _drop_default(value, "required", True)
            _drop_default(value, "restart", False)
    if "secrets" in service:
        names = []
        for secret in service["secrets"]:
            if (not isinstance(secret, dict) or set(secret) - {"source", "target"}
                    or secret.get("source") != "nonpayment_dba"
                    or ("target" in secret and secret["target"] not in (
                        "nonpayment_dba", "/run/secrets/nonpayment_dba"))):
                raise Refused("unexpected service secret options")
            names.append(secret["source"])
        service["secrets"] = names
    if "volumes" in service:
        mounts = []
        for mount in service["volumes"]:
            kind, source, target = mount["type"], mount["source"], mount["target"]
            if not isinstance(source, str) or not isinstance(target, str) or ":" in source + target:
                raise Refused("unexpected service mount")
            if kind == "volume":
                _drop_default(mount, "read_only", False)
                _drop_default(mount, "volume", {})
                if set(mount) != {"type", "source", "target"}:
                    raise Refused("unexpected volume options")
                mounts.append(source + ":" + target)
            elif kind == "bind":
                # The reviewed short-syntax manifest has this Compose default.
                # The later launcher must separately verify all actual source
                # paths/bytes/ownership and serialize before any Compose up.
                _drop_default(mount, "bind", {"create_host_path": True})
                # compose-go may omit the creation flag in its bind object.
                # Accept only the empty object; unrelated bind options or
                # explicit substitutions are not reviewed.
                _drop_default(mount, "bind", {})
                if (set(mount) != {"type", "source", "target", "read_only"}
                        or mount["read_only"] is not True):
                    raise Refused("unexpected or writable bind mount")
                mounts.append(source + ":" + target + ":ro")
            else:
                raise Refused("unexpected service mount type")
        service["volumes"] = sorted(mounts)
    if "ports" in service:
        ports = []
        for port in service["ports"]:
            _drop_default(port, "mode", "ingress")
            _drop_default(port, "protocol", "tcp")
            if (set(port) != {"host_ip", "target", "published"}
                    or type(port["target"]) is not int
                    or type(port["published"]) not in (str, int)):
                raise Refused("unexpected published port options")
            ports.append(f'{port["host_ip"]}:{port["published"]}:{port["target"]}')
        service["ports"] = ports


def validate_rendered_config(manifest_raw: bytes, config_raw: bytes,
                             db_secret: bytes, rendered_raw: bytes) -> None:
    """Inert guard for a future trusted local launcher; never grants authority.

    Its future caller must obtain the reviewed manifest and protected inputs
    from the fixed root-controlled checkout, not from an Issue or request;
    render with the clean local CLI using just that manifest/env/project; and
    recheck protected source, actual signed subjects/cache, resource identity,
    one-shot authorization and observed connectivity separately. No Docker or
    filesystem operation occurs here and no supplied data is ever logged.
    """
    if (len(manifest_raw) > 65536 or hashlib.sha256(manifest_raw).hexdigest() != COMPOSE_SHA256
            or hashlib.sha1(b"blob " + str(len(manifest_raw)).encode("ascii") + b"\0"
                            + manifest_raw).hexdigest() != COMPOSE_BLOB):
        raise Refused("standalone Compose differs from reviewed source")
    values = parse_config(config_raw, db_secret)
    try:
        # Substitute only the exact reviewed required variable placeholders.
        # Strict config values contain only hex or sha256:<hex>, not JSON
        # syntax, interpolation, whitespace or shell metacharacters.
        expanded = re.sub(r"\$\{([A-Z0-9_]+):\?[^}]+\}",
                          lambda m: values[m.group(1)], manifest_raw.decode("ascii"))
        expected = _object(expanded.encode("ascii"), 65536)
        observed = _object(rendered_raw, 131072)
        for service in expected["services"].values():
            for key in ("networks", "volumes"):
                if key in service:
                    service[key] = sorted(service[key])
        for name, service in observed["services"].items():
            _renormalize(service, expected["services"][name])
        for kind in ("networks", "volumes", "secrets"):
            for name, item in observed[kind].items():
                _drop_default(item, "external", False)
                if kind == "networks":
                    _drop_default(item, "ipam", {})
                    # Compose may render implicit false/internal and default
                    # bridge values explicitly. Never remove a reviewed field.
                    for key, default in (("driver", "bridge"), ("internal", False)):
                        if key not in expected[kind][name]:
                            _drop_default(item, key, default)
                    # The reviewed customer bridge is explicitly non-internal;
                    # compose-go omits its default false in JSON. The other
                    # two reviewed internal=true networks may never be omitted.
                    if expected[kind][name].get("internal") is False and "internal" not in item:
                        item["internal"] = False
                if kind == "secrets" and name == "nonpayment_dba":
                    _drop_default(item, "name", "rcat-pos-nonpayment-stage_nonpayment_dba")
        # Canonical JSON equality is type-sensitive (unlike Python's bool/int
        # equality) and rejects all additional privilege, mount, env, image,
        # service, network, label, command and resource overrides.
        if json.dumps(observed, sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise Refused("rendered Compose differs from standalone configuration")
    except Refused:
        raise
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeError, RecursionError):
        # Parsing exceptions may contain protected values. Never forward them.
        raise Refused("invalid or unsupported rendered Compose configuration") from None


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
