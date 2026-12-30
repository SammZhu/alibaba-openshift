"""Run the real 08 tagged path with synthetic registration, oc and Alibaba CLI."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import yaml
from test_candidate import fixture

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "playbooks/filter_plugins"))
from p2_identity import render
from capa_identity import legacy_safe

OC = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
root = Path(os.environ["P2_STATE"])
file = root / "deployment"
obj = json.loads(file.read_text())
fault = os.environ["FAULT"]
if "clusterversion" in args and args[-1] == "json":
    print(json.dumps({"spec": {"clusterID": os.environ["CID"]},
                      "status": {"desired": {"version": "4.20.50"},
                                 "history": [{"version": "4.20.50", "state": "Completed"}]}}))
elif "olmconfigs.operators.coreos.com" in args:
    print(json.dumps({"metadata": {"name": "cluster"}, "spec": {"features": {"roleAggregation": {"disable": True}}}}))
elif any(".k8s.io" in arg or ".coreos.com" in arg for arg in args) and not any("alibabacloud" in arg for arg in args):
    print('{"items":[]}')
elif "secret/alibaba-creds" in args:
    assert "get" in args and args[-1] == "jsonpath={.metadata.uid}/{.metadata.resourceVersion}"
    print("secret-uid/2" if fault == "secret" else "secret-uid/1")
elif "deployment/capa-controller-manager" not in args:
    os.execv(str(root / "fake/oc"), ["oc"] + args)
elif "get" in args:
    print(json.dumps(obj))
elif "rollout" in args:
    assert "status" in args
    if fault == "rollout" and "env" in obj["spec"]["template"]["spec"]["containers"][0]:
        sys.exit("PRIVATE_SENTINEL")
else:
    assert "patch" in args and "--patch-file=/dev/stdin" in args
    patch = json.load(sys.stdin)
    assert [op["op"] for op in patch[:2]] == ["test", "test"]
    for op in patch:
        node = obj
        parts = op["path"].split("/")[1:]
        for part in parts[:-1]:
            node = node[int(part)] if isinstance(node, list) else node[part]
        key = parts[-1].replace("~1", "/")
        if isinstance(node, list) and key != "-":
            key = int(key)
        if op["op"] == "test":
            assert node[key] == op["value"]
        elif op["op"] == "remove":
            del node[key]
        elif key == "-":
            node.append(op["value"])
        else:
            node[key] = op["value"]
    obj["metadata"]["resourceVersion"] = str(int(obj["metadata"]["resourceVersion"])+1)
    file.write_text(json.dumps(obj))
'''


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for part in ["tasks", "playbooks", "vars", "callback_plugins", "files"]:
            shutil.copytree(ROOT / part, root / part)
        for part in ["inventory.yml", "ansible.cfg"]:
            shutil.copyfile(ROOT / part, root / part)
        (root / "fake").mkdir()
        for name in ["aliyun", "fake/oc", "openssl", "curl"]:
            shutil.copyfile(ROOT / "tests/p2/fake", root / name)
            (root / name).chmod(0o700)
        (root / "oc").write_text(OC)
        (root / "oc").chmod(0o700)
        cfg = yaml.safe_load((ROOT / "oidc-p2.example.yml").read_text())
        cid, account = cfg["oidc_cluster_id"], cfg["oidc_account"]
        uid = "22222222-2222-2222-2222-222222222222"
        cfg.update(openshift_version="4.20.50", region=cfg["p2_region"], cluster_name="demo", output_dir="/unused",
                   oidc_host="issuer.test", oidc_ca_sha1="a"*40, capa_identity_reviewed=True,
                   **fixture(root / "candidate"))
        cfg["p2_components"]["capa"].update(profile="worker-v2", cluster_uid=uid, vpc_id="vpc-reviewed123",
                                           machine_namespace="capa-workers", instance_types=["ecs.g7.large"])
        stack = dict(stack="stack", mirror="mirror", region=cfg["region"], platform="public",
                     vpc="vpc-reviewed123", endpoint="api.test", name="demo")
        (root / "state.yml").write_text(json.dumps(dict(
            ownership=dict(stack=stack, cluster_id=cid), cluster_stack_id="stack", mirror_stack_id="mirror",
            mirror_vpc_id=stack["vpc"], api_lb_endpoint=stack["endpoint"])))
        target = render(cfg["p2_components"], account, cid, "issuer.test", cfg["region"], cfg["oidc_sts_endpoint"])[0]
        name = target["name"]
        (root / (name+".role")).write_text(json.dumps(dict(Arn=target["arn"], Description=target["marker"],
                                                           AssumeRolePolicyDocument=target["trust"])))
        (root / (name+".policy")).write_text(json.dumps(dict(
            Policy=dict(PolicyType="Custom", PolicyName=name+"-access", Description=target["marker"], DefaultVersion="v1"),
            DefaultPolicyVersion=dict(VersionId="v1", PolicyDocument=target["policy"]))))
        link = root / (name+".link")
        link.touch()
        images = yaml.safe_load((ROOT / "vars/images.yml").read_text())
        previous = images["capa_image_repo"]+"@"+images["capa_release_digest"]
        manager = dict(name="manager", image=previous, command=["/manager"], volumeMounts=[dict(name="cert")],
                       envFrom=[dict(secretRef=dict(name="alibaba-creds", optional=False))])
        pod = dict(serviceAccountName="capa-controller-manager", containers=[manager],
                   volumes=[dict(name="cert", secret=dict(secretName="capa-webhook-server-cert"))])
        baseline = dict(metadata=dict(name="capa-controller-manager", uid="fixture", namespace="capa-system",
                                      resourceVersion="1", annotations=dict(other="PRIVATE_SENTINEL")),
                        spec=dict(replicas=2, template=dict(spec=pod)))
        file = root / "deployment"
        file.write_text(json.dumps(baseline))

        def run(action, expect, fault="", tags=True, fail=False):
            cfg.update(capa_identity_action=action,
                       capa_identity_confirm=f"{action}/{account}/{cid}/{cfg['capa_oidc_digest']}")
            (root / "inputs").write_text(json.dumps(cfg))
            cmd = ["ansible-playbook", "-i", "inventory.yml", "playbooks/08-deploy-post-install.yml", "-e", "@inputs"]
            if action == "rollback" and not fault:
                params = dict(cfg, p2_stop="capa", p2_components={"capa": cfg["p2_components"]["capa"]})
                del params["capa_identity_action"]
                (root / "inputs").write_text(json.dumps(params))
                cmd[3] = "playbooks/identity-oidc-stop.yml"
            elif tags:
                cmd.extend(["--tags", "capa_identity"])
            result = subprocess.run(cmd, cwd=root, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    env=dict(HOME=directory, PATH=directory+os.pathsep+os.environ["PATH"], CID=cid,
                                             P2_STATE=directory, ANSIBLE_PIPELINING="True", MODE="audit", FAULT=fault))
            assert "PRIVATE_SENTINEL" not in result.stdout, "sensitive output"
            if (result.returncode != 0) != fail or expect not in result.stdout:
                raise AssertionError(result.stdout[-1400:])
            print(action, fault, "passed", flush=True)
            return json.loads(file.read_text())

        assert legacy_safe(baseline)
        run("plan", "changed=0")
        run("apply", "Isolate the CAPA", tags=False, fail=True)
        original = cfg.copy()
        cfg.update(installer_role_arn=f"acs:ram::{account}:role/installer", aliyun_profile="different-profile")
        run("plan", "changed=0")
        assert run("apply", "Bind the selected installer role", fail=True) == baseline
        cfg.clear()
        cfg.update(original)
        pin = cfg["capa_candidate_sha256"]
        cfg["capa_candidate_sha256"] = "0"*64
        assert run("apply", "Verify local OCI", fail=True) == baseline
        cfg["capa_candidate_sha256"] = pin
        assert run("preflight", "active=False") == baseline
        link.unlink()
        run("apply", "Refuse incomplete", fail=True)
        link.touch()
        assert run("apply", "original credential binding was verified", "rollout", fail=True)["spec"] == baseline["spec"]
        active = run("apply", "active=True")
        assert not legacy_safe(active)
        current = active["spec"]["template"]["spec"]
        container = current["containers"][0]
        assert "envFrom" not in container and container["image"].endswith(cfg["capa_oidc_digest"])
        assert {e["name"]: e["value"] for e in container["env"]} == dict(
            target["env"], ALIBABA_CLOUD_STS_ENDPOINT=target["sts_endpoint"])
        assert current["volumes"][1]["projected"]["sources"][0]["serviceAccountToken"]["audience"] == target["audience"]
        assert run("apply", "active=True") == active
        assert run("rollback", "Reject template drift", "secret", fail=True) == active
        link.unlink()
        (root / "candidate/candidate.json").unlink()
        restored = run("rollback", "active=False")
        assert restored["spec"] == baseline["spec"]
        assert restored["metadata"]["annotations"] == baseline["metadata"]["annotations"]
        assert run("rollback", "active=False") == restored


if __name__ == "__main__":
    main()
