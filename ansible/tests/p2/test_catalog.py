"""Offline contracts for the component policy catalog."""
from pathlib import Path
import sys
import unittest

from ansible.errors import AnsibleFilterError
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "playbooks/filter_plugins"))
from p2_identity import check_node_role, lifecycle_matches, render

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

    def worker(self, **options):
        self.components["capa"].update(profile="worker-v2", cluster_uid=INFRA, vpc_id="vpc-reviewed123",
                                       machine_namespace="capa-workers", instance_types=["ecs.g7.large"])
        self.components["capa"].update(options)
        statements = self.plan()[0]["policy"]["Statement"]
        return {a: s for s in statements for a in s["Action"]}

    def test_ignition(self):
        cfg = dict(bucket="ocp-ignition-" + INFRA, cluster_name="demo")
        baseline = self.worker()
        actions = self.worker(ignition_oss=cfg)
        grants = {"oss:PutObject", "oss:GetObject", "oss:DeleteObject"}
        self.assertEqual(set(actions) - set(baseline), grants)
        for action in grants:
            self.assertEqual(actions[action]["Resource"],
                             "acs:oss:*:1234567890123456:" + cfg["bucket"] + "/capi-ignition/demo/capa-workers/*.ign")
        target = self.plan()[0]
        self.assertEqual(target["env"]["CAPA_IGNITION_PREFIX"], target["ignition"]["rule"]["Prefix"])
        for bad in (None, {}, dict(cfg, bucket="other"), dict(cfg, cluster_name="*"), dict(cfg, prefix="/")):
            with self.assertRaises(AnsibleFilterError):
                self.worker(ignition_oss=bad)

    def test_lifecycle(self):
        rule = dict(ID="test", Status="Enabled", Prefix="dedicated/", Expiration=dict(Days=1))
        xml = ("<LifecycleConfiguration><Rule><ID>test</ID><Prefix>dedicated/</Prefix><Status>Enabled</Status>"
               "<Expiration><Days>1</Days></Expiration></Rule></LifecycleConfiguration>")
        self.assertTrue(lifecycle_matches(xml, rule))
        for change in (xml.replace("dedicated/", ""), xml.replace(">1<", ">3<"),
                       xml.replace("</Rule>", "</Rule><Rule/>"), xml.replace("<ID>", "<Filter/><ID>")):
            self.assertFalse(lifecycle_matches(change, rule))

    def test_legacy_worker(self):
        spec = self.components["capa"]
        spec.update(profile="worker", cluster_uid=INFRA, vpc_id="vpc-reviewed123")
        base = self.plan()[0]["policy"]["Statement"]
        self.assertEqual(len(base), 4)
        self.assertEqual(base[2]["Condition"]["StringEquals"], {
            "acs:Region": "cn-wulanchabu", "vpc:VPC": spec["vpc_id"],
            "acs:RequestTag/k8s.io/cluster-api-cluster-uid": INFRA})
        self.assertEqual(base[3]["Action"], ["ecs:StopInstance", "ecs:DeleteInstance",
                                             "ecs:ModifyInstanceMetadataOptions"])
        self.assertEqual(base[3]["Condition"]["StringEquals"], {"acs:ResourceTag/k8s.io/cluster-api-cluster-uid": INFRA})
        spec["worker_role"] = "dedicated-node"
        with_node = self.plan()[0]["policy"]["Statement"]
        self.assertEqual(with_node[:-1], base)
        self.assertEqual(with_node[-1]["Action"], ["ram:PassRole"])
        spec["profile"] = "worker-v2"
        with self.assertRaises(AnsibleFilterError):
            self.plan()

    def test_guide_worker(self):
        guide = (ROOT.parent / "docs/OIDC-P2.md").read_text()
        self.components = yaml.safe_load(guide.split("```yaml")[1].split("```")[0])["p2_components"]
        self.assertEqual(self.components["capa"]["profile"], "worker-v2")
        self.assertEqual(len(self.plan()[0]["policy"]["Statement"]), 4)

    def test_worker(self):
        actions = self.worker()
        self.assertEqual(set(actions), {"ecs:DescribeInstances", "ecs:DescribeInstanceTypes", "ecs:RunInstances",
                                        "ecs:StopInstance", "ecs:DeleteInstance"})
        run = actions["ecs:RunInstances"]
        self.assertEqual(run["Resource"], "*")
        self.assertEqual(run["Condition"], {"StringEquals": {
            "vpc:VPC": "acs:vpc:cn-wulanchabu:1234567890123456:vpc/vpc-reviewed123",
            "ecs:InstanceChargeType": "PostPaid", "ecs:InstanceType": ["ecs.g7.large"],
            "acs:RequestTag/k8s.io/cluster-api-cluster-uid": INFRA,
            "acs:RequestTag/k8s.io/cluster-api-namespace": "capa-workers"}})
        hardened = self.worker(post_boot_metadata=True)
        self.assertEqual(set(hardened) - set(actions), {"ecs:ModifyInstanceMetadataOptions"})
        for op in ("StopInstance", "DeleteInstance", "ModifyInstanceMetadataOptions"):
            s = hardened["ecs:" + op]
            self.assertEqual(s["Resource"], "acs:ecs:cn-wulanchabu:1234567890123456:instance/*")
            self.assertEqual(s["Condition"], {"StringEquals": {
                "acs:ResourceTag/k8s.io/cluster-api-cluster-uid": INFRA,
                "acs:ResourceTag/k8s.io/cluster-api-namespace": "capa-workers"}})

    def test_pass_role(self):
        statement = self.worker(worker_role="dedicated-node", worker_role_id="123456789")["ram:PassRole"]
        self.assertEqual(statement, dict(Action=["ram:PassRole"], Effect="Allow",
                         Resource="acs:ram::1234567890123456:role/dedicated-node",
                         Condition={"StringEquals": {"acs:Service": "ecs.aliyuncs.com"}}))

    def test_worker_invalid(self):
        for change in (dict(worker_role="*"), dict(worker_role="ocp-other"), dict(worker_role="aliyunserviceroleforecs"),
                       dict(worker_role="dedicated-node"), dict(worker_role_id="123"), dict(worker_role_id=123),
                       dict(cluster_uid=self.cfg["oidc_cluster_id"]), dict(vpc_id="vpc-*"), dict(machine_namespace="*"),
                       dict(post_boot_metadata="true"), dict(instance_types=[]), dict(instance_types=["ecs.*"]),
                       dict(instance_types=["ecs.g7.large"]*2), dict(instance_types="ecs.g7.large")):
            with self.subTest(change=change), self.assertRaises(AnsibleFilterError):
                self.setUp()
                if change.get("worker_role") in ("*", "ocp-other", "aliyunserviceroleforecs"):
                    change["worker_role_id"] = "123"
                self.worker(**change)

    def test_node_trust(self):
        cfg = dict(worker_role="dedicated-node", worker_role_id="123")
        stmt = dict(Effect="Allow", Action="sts:AssumeRole", Principal={"Service": ["ecs.aliyuncs.com"]})
        role = dict(Arn="acs:ram::1234567890123456:role/dedicated-node", RoleId="123",
                    AssumeRolePolicyDocument=dict(Version="1", Statement=[stmt]))
        self.assertTrue(check_node_role(role, self.cfg["oidc_account"], cfg))
        for change in (dict(RoleId="456"), dict(Arn="acs:ram::1234567890123457:role/dedicated-node"),
                       dict(AssumeRolePolicyDocument=dict(Version="1", Statement=[stmt, stmt])),
                       dict(AssumeRolePolicyDocument=dict(Version="1", Statement=[dict(stmt, Principal={"RAM": "*"})]))):
            with self.assertRaises(AnsibleFilterError):
                check_node_role({**role, **change}, self.cfg["oidc_account"], cfg)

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
