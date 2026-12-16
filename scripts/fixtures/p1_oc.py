#!/usr/bin/env python3
"""Stateful oc double for the isolated Ansible maintenance tests."""
import json
import sys
from pathlib import Path

root = Path(__file__).parent
state = root / "state.json"
s = json.loads(state.read_text())
args = sys.argv[1:]
assert args[:2] == ["--kubeconfig", "/unused"]
args = args[2:]
ns = None
if args[0] == "-n":
    ns = args[1]
    args = args[2:]
mode = s["mode"]
if args[0] == "apply":
    obj = json.load(sys.stdin)
    assert obj["kind"] == "Secret"
    name = obj["metadata"]["name"]
    s["secrets"].append(name)
    if name == "custom-csi":
        assert obj["metadata"]["namespace"] == "kube-system"
        if s.get("data") != obj["data"]:
            s["data"] = obj["data"]
            s["version"] += 1
            print("configured")
        else:
            print("unchanged")
    else:
        assert name == "alibaba-ccm-creds"
        print("configured")
elif args[0] == "rollout":
    assert ns == "alibaba-cloud-controller-manager"
    s["restart"] = True
elif args[:2] == ["get", "secret"]:
    assert ns == "kube-system" and args[2] == "custom-csi"
    print("uid:" + str(s["version"]))
elif args[0] == "create":
    obj = json.load(sys.stdin)
    m = obj["metadata"]
    if obj["kind"] == "Namespace":
        assert "name" not in m
        s["count"] += 1
        m["name"] = s["ns"] = m["generateName"] + str(s["count"])
        m["uid"] = s["uid"] = "ns-" + str(s["count"])
        s["children"] = {}
    else:
        assert m["namespace"] == ns == s["ns"]
        assert m["labels"]["smoke.alibabacloud.com/run"] == s["uid"]
        key = obj["kind"].lower() + "/" + m["name"]
        assert key not in s["children"]
        m["uid"] = s["uid"] + "-" + m["name"]
        s["children"][key] = obj
    print(json.dumps(obj))
elif args[0] == "delete":
    assert args[1] == "--raw=/api/v1/namespaces/" + s["ns"]
    assert json.load(sys.stdin)["preconditions"] == {"uid": s["uid"]}
    s["deletes"].append(s["ns"])
elif args[:2] == ["get", "namespace"]:
    assert "--ignore-not-found" in args and args[2] == s["deletes"][-1]
    if mode == "timeout":
        print("namespace/" + args[2])
elif args[0] == "get" and ns == s["ns"]:
    if args[1].startswith("services,"):
        rows = list(s["children"].values())
        if mode == "foreign":
            rows.append({"metadata": {"uid": "unrelated"}})
        print(json.dumps({"items": rows}))
    elif args[1] == "pods":
        assert "smoke.alibabacloud.com/run!=" + s["uid"] in args
    else:
        obj = s["children"][args[1]]
        if mode == "replaced":
            obj["metadata"]["uid"] = "different"
        print(json.dumps(obj))
else:
    raise AssertionError(args)
state.write_text(json.dumps(s))
