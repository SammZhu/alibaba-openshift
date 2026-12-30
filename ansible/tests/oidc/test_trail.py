"""Offline checks for ID correlation and non-disclosure."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "files" / "oidc"))
import trail


class TrailTest(unittest.TestCase):
    def test_project(self):
        event = dict(eventName="AssumeRoleWithOIDC", requestId="ABC", eventId="other",
                     errorMessage="oidc:sub PRIVATE_MARKER", requestParameters={"value": "PRIVATE_MARKER"},
                     responseElements={"AccessDeniedDetail": "PRIVATE_MARKER"})
        result = trail.project(json.dumps(event), "abc")
        self.assertTrue(result["mentions_sub"])
        self.assertNotIn("PRIVATE_MARKER", json.dumps(result))
        self.assertEqual(trail.project(event, "other"), "event_id_only")
        self.assertEqual(trail.project(event, "xyz"), "different_id_error")
        event["eventName"] = "Other"
        self.assertEqual(trail.project(event, "abc"), "request_id_other_api")


if __name__ == "__main__":
    unittest.main()
