"""Strict offline double for the Ansible security playbooks."""
import base64
import json
import os
from pathlib import Path
import sys

root = Path(__file__).resolve().parent
args = sys.argv[1:]
case = os.environ["SCENARIO"]
secret = "offline.SENSITIVE.token"
assert secret not in str(args)
with (root / "events").open("a") as f:
    print(*args, file=f)


def reply(**kw):
    print(json.dumps(kw))
    sys.exit()


def flag(key):
    return args[args.index(key) + 1]


if args[0] == "vpc" or args[0] == "ecs":
    action = args[1]
    pair = ["ri-a", "ri-b"]
    if action in ("DescribeVpcs", "DescribeRouteTableList"):
        v = flag("--VpcId")
        if action == "DescribeVpcs":
            reply(TotalCount=1, Vpcs=dict(Vpc=[dict(VpcId=v, VRouterId="router-"+v,
                  CidrBlock="10.0.0.0/16" if v == "a" else "10.1.0.0/16")]))
        reply(TotalCount=1, RouterTableList=dict(RouterTableListType=[dict(VpcId=v, RouteTableId="table-"+v, RouteTableType="System")]))
    if action == "CreateRouterInterface":
        rid = "ri-"+flag("--RouterId")[-1]
        (root / rid).touch()
        reply(RouterInterfaceId=rid)
    if action == "DescribeRouterInterfaces":
        rows = []
        for i, v in enumerate("ab"):
            if not (root / pair[i]).exists():
                continue
            rows.append(dict(RouterInterfaceId=pair[i], RouterId="router-"+v,
                             Role=["InitiatingSide","AcceptingSide"][i], OppositeInterfaceId=pair[1-i],
                             OppositeRouterId="bad" if case == "foreign" else "router-"+"ba"[i],
                             Status="Inactive" if (root / "inactive").exists() else "Active"))
        reply(TotalCount=len(rows)+int(case=="partial"), RouterInterfaceSet=dict(RouterInterfaceType=rows))
    if action in ("CreateRouteEntry", "DescribeRouteEntryList"):
        v = flag("--RouteTableId")[-1]
        route = root / ("route-"+v)
        if action == "CreateRouteEntry":
            route.touch()
            reply(RouteEntryId=route.name)
        row = dict(RouteEntryId=route.name, RouteTableId="table-"+v,
                   DestinationCidrBlock=flag("--DestinationCidrBlock"),
                   NextHops=[dict(NextHopType="RouterInterface", NextHopId="bad" if case=="hop" else "ri-"+v)])
        reply(RouteEntrys=[row] if route.exists() else [])
    if action == "DeleteRouteEntry":
        if case == "denied":
            sys.exit(1)
        (root / flag("--RouteEntryId")).unlink()
    elif action == "DeactivateRouterInterface":
        (root / "inactive").touch()
    elif action == "DeleteRouterInterface":
        (root / flag("--RouterInterfaceId")).unlink()
    else:
        assert action in ("AuthorizeSecurityGroup", "ModifyRouterInterfaceAttribute","ConnectRouterInterface")
    reply()

if args[0] == "--kubeconfig=/dev/stdin":
    config = json.load(sys.stdin)
    assert config["users"][0]["user"] == {"token": secret}
    if args[1] == "whoami":
        print("system:serviceaccount:capa-system:caworkers-client")
        sys.exit()
    assert args[1:3] == ["auth", "can-i"]
    allowed = args[4] == "nodes" or case == "admin"
    print("yes" if allowed else "no")
    sys.exit(0 if allowed else 1)

assert args[:2] == ["--kubeconfig", "/fake/auth/kubeconfig"]
if "token" in args:
    print(secret)
    sys.exit()
if "get" in args and flag("get") in ("ServiceAccount", "ClusterRole", "ClusterRoleBinding"):
    file = root / flag("get")
    if file.exists():
        print(file.read_text())
    sys.exit()
if "config" in args:
    print(json.dumps([{"server":"https://api:6443", "certificate-authority-data":"Y2E="}]))
    sys.exit()
if "create" in args or "replace" in args:
    obj = json.load(sys.stdin)
    if obj["kind"] in ("ServiceAccount", "ClusterRole", "ClusterRoleBinding"):
        (root / obj["kind"]).write_text(json.dumps(obj))
        reply()
    path = root / obj["metadata"]["name"]
    if "replace" in args:
        assert obj["metadata"]["uid"] == json.loads(path.read_text())["metadata"]["uid"]
    else:
        assert not path.exists()
    obj["metadata"].update(uid="id", resourceVersion="1")
    obj["status"] = dict(phase="Active")
    path.write_text(json.dumps(obj))
    reply()
key = flag("get")
if key == "clusterversion":
    reply(spec=dict(clusterID="wrong" if case == "wrong" else "id"),
          status=dict(desired=dict(version="4.20.50"), history=[dict(version="4.20.50",state="Completed")]))
if key == "olmconfigs.operators.coreos.com":
    reply(metadata=dict(name="cluster"),spec=dict(features=dict(roleAggregation=dict(disable=case!="unsafe"))))
if key == "crd":
    print("found")
    sys.exit()
if key == "namespace" or key == "secret":
    if "-n" in args and flag("-n") == "default":
        sys.exit()
    name = args[args.index("get")+2]
    if name == "worker-user-data":
        reply(data=dict(userData=base64.b64encode(b'{"ignition":{"version":"3.2.0"}}').decode()))
    if case == "occupied" and name == "caworkers-bootstrap":
        reply(metadata=dict(annotations={"alibaba-openshift.io/cluster-id":"other"}))
    if (root / name).is_file():
        print((root / name).read_text())
    sys.exit()
if "--ignore-not-found" in args:
    sys.exit()
if case == "forbidden" and key.startswith("clusterroles."):
    sys.exit(1)
reply(metadata={},items=[])
