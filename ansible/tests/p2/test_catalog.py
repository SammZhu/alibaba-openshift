"""Offline contracts for the component policy catalog."""
from pathlib import Path
import sys
import unittest

from ansible.errors import AnsibleFilterError
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "playbooks/filter_plugins"))
from p2_identity import render

EXAMPLE = ROOT / "oidc-p2.example.yml"
INFRA = "22222222-2222-2222-2222-222222222222"


class Catalog(unittest.TestCase):
    def setUp(self):
        self.cfg = yaml.safe_load(EXAMPLE.read_text())
        self.components = self.cfg["p2_components"]

    def plan(self):
        return render(self.components, *(self.cfg[k] for k in
                      ("oidc_account", "oidc_cluster_id", "oidc_host", "p2_region", "oidc_sts_endpoint")))

    def test_distinct(self):
        identities = self.plan()
        for field in ("name", "arn", "policy_name"):
            self.assertEqual(len({t[field] for t in identities}), 3)
        for t in identities:
            s, = t["trust"]["Statement"]
            self.assertEqual(s["Action"], "sts:AssumeRole")
            self.assertEqual(s["Principal"], {"Federated": [t["provider"]]})
            self.assertEqual(s["Condition"]["StringEquals"], {
                "oidc:aud": "sts.aliyuncs.com", "oidc:iss": t["issuer"],
                "oidc:sub": f"system:serviceaccount:{t['namespace']}:{t['service_account']}"})
            policy, = t["policy"]["Statement"]
            self.assertIn(policy["Action"], [["ecs:DescribeInstances"], ["ecs:DescribeDisks"]])
            self.assertTrue(policy["Resource"].startswith("acs:ecs:cn-wulanchabu:1234567890123456:"))

    def test_worker(self):
        self.components["capa"].update(profile="worker", cluster_uid=INFRA, vpc_id="vpc-reviewed123")
        statements = self.plan()[0]["policy"]["Statement"]
        actions = {a: s for s in statements for a in s["Action"]}
        self.assertEqual(set(actions), {"ecs:DescribeInstances", "ecs:DescribeInstanceTypes", "ecs:RunInstances",
                                        "ecs:StopInstance", "ecs:DeleteInstance", "ecs:ModifyInstanceMetadataOptions"})
        tag = "/k8s.io/cluster-api-cluster-uid"
        self.assertEqual(actions["ecs:RunInstances"]["Condition"]["StringEquals"],
                         {"acs:RequestTag"+tag: INFRA, "vpc:VPC": "vpc-reviewed123", "acs:Region": "cn-wulanchabu"})
        self.assertEqual(actions["ecs:DeleteInstance"]["Condition"]["StringEquals"], {"acs:ResourceTag"+tag: INFRA})
        self.components["capa"]["worker_role"] = "dedicated-node"
        statement = self.plan()[0]["policy"]["Statement"][-1]
        self.assertEqual(statement["Action"], ["ram:PassRole"])
        self.assertEqual(statement["Resource"], "acs:ram::1234567890123456:role/dedicated-node")
        for change in (dict(worker_role="*"), dict(worker_role="ocp-other"), dict(cluster_uid=self.cfg["oidc_cluster_id"])):
            self.components["capa"].update(worker_role="dedicated-node")
            self.components["capa"].update(change)
            with self.assertRaises(AnsibleFilterError):
                self.plan()

    def test_invalid(self):
        for field in (dict(profile="admin"), dict(profile="worker"), dict(action="ecs:*"),
                      dict(service_account="*"), dict(namespace="other")):
            self.components["capa"] = {**yaml.safe_load(EXAMPLE.read_text())["p2_components"]["capa"], **field}
            with self.assertRaises(AnsibleFilterError):
                self.plan()

    def test_duplicate(self):
        self.components["ccm"] = self.components["csi"].copy()
        with self.assertRaises(AnsibleFilterError):
            self.plan()


if __name__ == "__main__":
    unittest.main()
