"""Stateful oc and read-only ECS doubles for platform_regression_test.py."""
import json
import os
from pathlib import Path
import sys

import yaml

work = Path(__file__).parent
events = work / "events"
events.touch()
case = os.environ["CASE"]
args = sys.argv[1:]
state = work / "client.json"
data = json.loads(state.read_text()) if state.exists() else {"generation": 1}
name = data.get("name")
disk = "diskplugin.csi.alibabacloud.com"
provider = "alicloud://test.i-123"
md = "machinedeployments.cluster.x-k8s.io"
digest = "sha256:" + "a"*64


def event(action):
    with events.open("a") as stream:
        print(action, file=stream)


def reply(**obj):
    state.write_text(json.dumps(data))
    print(json.dumps(obj))
    sys.exit()


def owner(uid):
    return dict(ownerReferences=[dict(uid=uid)])


if Path(__file__).name != "oc":
    assert args[:2] == ["ecs", "DescribeInstances"]
    private = os.environ["CLOUD_PLATFORM"] == "apsara"
    assert Path(__file__).name == ("cloudcli" if private else "aliyun")
    if "--VpcId" not in args and case == "api-timeout":
        sys.exit("API timeout")
    if "--VpcId" not in args and case == "partial":
        reply(TotalCount=1, Instances=dict(Instance=[]))
    if "--VpcId" not in args and case == "next-page":
        reply(TotalCount=1, NextToken="more", Instances=dict(Instance=[{}]))
    tags = {"machine-uid": "wrong" if case == "tag" else "infra", "cluster-uid": "cluster", "namespace": "default"}
    instance = dict(RegionId="test", InstanceId="i-123", VpcAttributes=dict(VpcId="vpc-test"),
                    Tags=dict(Tag=[dict(TagKey="k8s.io/cluster-api-"+k, TagValue=v) for k, v in tags.items()]))
    if "--VpcId" not in args:
        assert ("--Tag.1.Value" in args and "infra" in args) or json.loads(args[args.index("--InstanceIds")+1]) == ["i-123"]
        if not data["replicas"]:
            reply(TotalCount=0, Instances=dict(Instance=[]))
    reply(TotalCount=1, Instances=dict(Instance=[instance]))

if args[0] == "image":
    assert "--filter-by-os=linux/amd64" in args
    assert ("-apsara" in args[2]) == (case not in ("public", "inspect", "wrong", "tag", "mirror-drift"))
    reply(digest="sha256:"+"f"*64 if case == "mirror-drift" else digest)

assert args[:2] == ["--kubeconfig", "/root/kubeconfig"]
args = args[2:]
ns = None
if args[0] == "-n":
    ns, args = args[1], args[2:]
cmd, kind = args[:2]
if cmd == "get":
    if "--ignore-not-found" in args:
        assert not data["replicas"]
        sys.exit()
    if kind == "clusterversion":
        reply(spec=dict(clusterID="target"), status=dict(desired=dict(version="4.20.50"), history=[dict(version="4.20.50", state="Completed")]))
    if kind == "deployment":
        repo = "openshift-capi-alicloud" if ns == "capa-system" else "alibaba-cloud-csi-operator"
        manager = dict(name="manager", image="quay.io/samzhu/"+repo+"@"+digest)
        reply(metadata=dict(generation=1), spec=dict(replicas=1, template=dict(spec=dict(containers=[manager]))),
              status=dict(replicas=1, readyReplicas=1, updatedReplicas=1, availableReplicas=1, observedGeneration=1))
    if kind == md:
        if args[2] == name:
            reply(metadata=dict(uid="changed" if case=="recover-swapped" else "pool",labels=dict(pool=name)),
                  spec=dict(clusterName="caworkers",selector=dict(matchLabels=dict(pool=name)),
                            template=dict(metadata=dict(labels=dict(pool=name))),replicas=data["replicas"]),
                  status=dict(readyReplicas=data["replicas"]))
        assert args[2] == "caworkers-a"
        template = dict(spec=dict(infrastructureRef=dict(kind="AlibabaCloudMachineTemplate"), bootstrap=dict(dataSecretName="bootstrap")))
        reply(apiVersion="cluster.x-k8s.io/v1beta2", metadata=dict(uid="original"),
              spec=dict(replicas=1, clusterName="caworkers", template=template), status=dict(readyReplicas=1))
    if kind == "alibabacloudcsidriver":
        gen = data["generation"]
        on = gen != 2
        message = "unrelated" if case == "unrelated" else disk + " in use by PV pv-a"
        reason = "Enabled" if on else "Blocked"
        if case == "old-status":
            reason = "AsExpected"
        elif case == "wrong-reason" and not on:
            reason = "Degraded"
        conditions = [dict(type="Available", status=str(on), reason=reason),
                      dict(type="Progressing", status="False", reason=reason),
                      dict(type="Degraded", status=str(not on), reason="ReconcileError", message=message)]
        reply(metadata=dict(uid="replacement" if case == "new-cr" and not on else "owner", generation=gen, resourceVersion=str(gen),
                            annotations={} if on else {"regression.alibabacloud.com/run": name},
                            finalizers=["csi.alibabacloud.com/storage-protection"]),
              spec=dict(disk=dict(enabled=on), nas=dict(enabled=case == "nas")),
              status=dict(observedGeneration=gen, diskDriverReady=on, conditions=conditions))
    if kind.startswith("storageclass/"):
        reply(provisioner=disk, reclaimPolicy="Delete")
    if kind.startswith("volumesnapshotclass/"):
        reply(driver=disk, deletionPolicy="Delete")
    if kind == "alibabacloudcluster":
        reply(metadata=dict(uid="cluster"), spec=dict(region="test"))
    if kind == "machines.cluster.x-k8s.io":
        if any(x.endswith("deployment-name=caworkers-a") for x in args):
            reply(items=[dict(metadata=dict(uid="old-machine"),
                             spec=dict(clusterName="caworkers", providerID="alicloud://test.i-old",
                                       infrastructureRef=dict(name="old-acm")),
                             status=dict(nodeRef=dict(name="old-node")))])
        if case.startswith("recover-") and os.environ.get("FIRST"):
            sys.exit("interrupt after scale")
        assert data["replicas"] == 1
        obj = dict(metadata=dict(uid="machine", labels=dict(pool=name),
                                 ownerReferences=[dict(kind="MachineSet", name="set", uid="set")]),
                   spec=dict(infrastructureRef=dict(name="different-name"), providerID=provider),
                   status=dict(nodeRef=dict(name="new-worker")))
        reply(items=[obj])
    if kind == "machinesets.cluster.x-k8s.io":
        reply(metadata=dict(uid="set", **owner("pool")))
    if kind == "alibabacloudmachine":
        if args[2] == "old-acm":
            reply(metadata=dict(uid="old-acm", **owner("old-machine")),
                  spec=dict(providerID="alicloud://test.i-old"), status=dict(instanceID="i-old"))
        assert args[2] == "different-name"
        reply(metadata=dict(uid="infra", name=args[2], resourceVersion="17", **owner("machine")),
              status=dict(instanceID="i-123"), spec=dict(providerID=provider))
    if kind == "node":
        if args[2] == "old-node":
            uid = "replaced" if case == "replace-node" and name else "old-node"
            reply(metadata=dict(uid=uid), spec=dict(providerID="alicloud://test.i-old"))
        reply(metadata=dict(labels={"node-role.kubernetes.io/worker": ""}), spec=dict(providerID=provider),
              status=dict(conditions=[dict(type="Ready", status="True")]))
    if kind == "volumesnapshot":
        reply(status=dict(readyToUse=True, boundVolumeSnapshotContentName="content"))
    if kind == "pvc":
        reply(items=[dict(spec=dict(volumeName=v)) for v in ("pv-a", "pv-b")])
    if kind == "pv":
        if not name:
            reply(items=[] if case != "occupied" else [dict(spec=dict(csi=dict(driver=disk)))])
        volumes = ["pv-a", "pv-b"] + (["foreign"] if case == "shared" else [])
        reply(items=[dict(metadata=dict(name=v), spec=dict(claimRef=dict(namespace=name),
                   csi=dict(driver=disk, volumeHandle=v), persistentVolumeReclaimPolicy="Delete")) for v in volumes])
    if kind.startswith(("csidriver/", "deployment/", "daemonset/")):
        assert data["generation"] == 2
        reply(metadata=owner("owner"))
if cmd == "create":
    if kind == "namespace":
        assert args[2] == name
        event("create-ns")
        reply(metadata=dict(uid="sandbox"))
    docs = list(yaml.safe_load_all(sys.stdin))
    obj = docs[0]
    if obj["kind"] == "MachineDeployment":
        data["name"] = obj["metadata"]["name"]
        assert data["name"].startswith("ali-reg-") and obj["spec"]["replicas"] == 0
        data["replicas"] = 0
        event("create-md")
        reply(metadata=dict(uid="pool"))
    assert ns == name
    if obj["kind"] == "VolumeSnapshot":
        assert obj["spec"]["source"]["persistentVolumeClaimName"] == "source"
        data["snapshot"] = data["source"]
    else:
        assert docs[1]["kind"] == "Pod"
        if obj["metadata"]["name"] == "source":
            assert name in docs[1]["spec"]["containers"][0]["args"][0]
            data["source"] = name
        else:
            assert obj["spec"]["dataSource"]["name"] == "point"
            assert "echo" not in docs[1]["spec"]["containers"][0]["args"][0]
            data["restored"] = "bad" if case == "corrupt" else data["snapshot"]
    reply()
if cmd == "patch":
    patch = json.load(sys.stdin)
    if kind == md:
        assert args[2] == name and patch[0]["value"] == "pool" and patch[1]["value"] == data["replicas"]
        data["replicas"] = patch[2]["value"]
        event("scale-"+str(data["replicas"]))
        reply()
    if kind == "alibabacloudmachine" and "--dry-run=server" in args:
        assert patch["spec"]["tags"][0]["key"] == "k8s.io/cluster-api-machine-uid"
        sys.exit("cluster-api identity tags are reserved for the controller")
    if kind == "alibabacloudcsidriver":
        assert patch[0]["value"] == "owner" and str(patch[1]["value"]) == str(data["generation"])
        assert patch[2]["value"] != patch[-1]["value"] and patch[-1]["path"] == "/spec/disk/enabled"
        if patch[-1]["value"]:
            assert patch[3]["op"] == "test" and patch[3]["value"] == name and patch[4]["op"] == "remove"
            if case == "conflict" or (case.startswith("restore-") and os.environ.get("FIRST")):
                event("conflict")
                sys.exit("generation changed")
        else:
            assert patch[3]["value"]["regression.alibabacloud.com/run"] == name
        event("restore" if patch[-1]["value"] else "disable")
        data["generation"] += 1
        reply()
if cmd == "wait" and ns == name:
    sys.exit()
if cmd == "exec" and ns == name:
    if "sh" in args:
        data["source"] = "changed"
        state.write_text(json.dumps(data))
    print(data[kind])
    sys.exit()
if cmd == "delete":
    opts = json.load(sys.stdin)
    uid = opts["preconditions"]["uid"]
    if kind == "--raw=/api/v1/namespaces/"+name and uid == "sandbox":
        assert data["generation"] != 2
        event("delete-ns")
        reply()
    if kind == "--raw=/apis/cluster.x-k8s.io/v1beta2/namespaces/default/machinedeployments/"+name and uid == "pool":
        data["replicas"] = 0  # foreground deletion also drains the temporary pool on failure
        event("delete-md")
        reply()
event("unsafe")
raise AssertionError(args)
