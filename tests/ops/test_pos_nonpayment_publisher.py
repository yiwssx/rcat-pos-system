"""Source checks only: no real secret, API call, publication or deployment."""
import importlib.util
import datetime as dt
from pathlib import Path
import unittest

root = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("launcher", root/"scripts/ops/pos-nonpayment-publisher.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.instant = dt.datetime(2026, 1, 1, 0, 30, tzinfo=dt.timezone.utc)
        self.cfg = {"control_sha": "a"*40, "issue_number": 123,
                    "reader": {"app_id": 11, "installation_id": 12, "slug": "read-only",
                               "bot_id": 13},
                    "adoption": {"candidate": "b"*40, "requester": 14, "publisher": 15},
                    "identity": {"app_id": 16, "installation_id": 17,
                                 "slug": "rcat-pos-nonpayment-publisher"},
                    "hosted_run": {"source": "b"*40, "run_id": 18},
                    "quota": {"kind": "rcat.pos.nonpayment.quota-observation.v1",
                              "repository_id": m.POS_ID, "hosted_run_id": 18,
                              "checked_at": "2026-01-01T00:00:00Z",
                              "expires_at": "2026-01-01T01:00:00Z",
                              "zero_overage_stop": True, "confirmed_headroom": True}}
        for name in ("adoption", "identity"):
            self.cfg[name+"_digest"] = m.fingerprint(self.cfg[name])
            self.cfg["hosted_run"][name+"_digest"] = self.cfg[name+"_digest"]
        self.cfg["hosted_run_digest"] = m.fingerprint(self.cfg["hosted_run"])
        self.env = dict(m.CONTEXT, GITHUB_SHA="b"*40, GITHUB_WORKFLOW_SHA="b"*40, GITHUB_RUN_ID="18")

    def test_exact_protected_context(self):
        m.validate(self.cfg, self.env, self.instant)
        for key, value in (("GITHUB_RUN_ID", "19"), ("GITHUB_RUN_ATTEMPT", "2"),
                           ("GITHUB_ACTOR_ID", "999"), ("GITHUB_REF", "refs/heads/other"),
                           ("RUNNER_ENVIRONMENT", "self-hosted")):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                m.validate(self.cfg, dict(self.env, **{key: value}), self.instant)

    def test_missing_or_stale_independent_budget_observation(self):
        for key, value in (("zero_overage_stop", False), ("confirmed_headroom", False),
                           ("hosted_run_id", 19), ("expires_at", "2026-01-01T00:15:00Z")):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                cfg = dict(self.cfg, quota=dict(self.cfg["quota"], **{key: value}))
                m.validate(cfg, self.env, self.instant)

    def test_reader_cannot_be_requester_or_publisher(self):
        for actor in (14, 15, m.OWNER):
            with self.subTest(actor=actor), self.assertRaises(RuntimeError):
                m.validate(dict(self.cfg, reader=dict(self.cfg["reader"], bot_id=actor)),
                           self.env, self.instant)

    def test_adoption_pin_drift_and_duplicate_json_refused(self):
        with self.assertRaises(RuntimeError):
            m.validate(dict(self.cfg, adoption=dict(self.cfg["adoption"], candidate="c"*40)),
                       self.env, self.instant)
        with self.assertRaises(RuntimeError):
            m.decode('{"pin":1,"pin":2}')


if __name__ == "__main__":
    unittest.main()
