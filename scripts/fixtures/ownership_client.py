"""Strict offline oc/aliyun fixture. No subprocesses, network, or credentials."""
import json
import os
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
events = here / "events"
case = os.environ["OWNERSHIP_CASE"]
args = sys.argv[1:]
smoke = case.startswith("smoke")
gone = (here / "gone").exists()
ns = "capa-smoke-test" if smoke else "default"
iid = "i-123"
provider = "alicloud://test." + iid


def event(name):
    with events.open("a") as f:
        print(name, file=f)


def out(**obj):
    print(json.dumps(obj))
    sys.exit(0)


def meta(uid, parent=None, controller=True, **extra):
    result = dict(uid=uid, namespace=ns, name=uid, **extra)
    if parent:
        result["ownerReferences"] = [dict(kind=parent[0], uid=parent[1], controller=controller)]
    return result


if Path(__file__).name != "oc":
    if args[1] == "DescribeDisks":
        assert json.loads(args[args.index("--DiskIds")+1]) == ["d-123"]
        out(TotalCount=1, Disks=dict(Disk=[dict(DiskId="d-123")]))
    if args[1] == "DescribeSnapshots":
        assert json.loads(args[args.index("--SnapshotIds")+1]) == ["s-123"]
        out(TotalCount=1, Snapshots=dict(Snapshot=[dict(SnapshotId="s-other" if case == "audit-mismatch" else "s-123")]))
    if args[:2] == ["ros", "GetStack"]:
        kind = args[args.index("--StackId")+1]
        assert kind in ("mirror", "cluster")
        key, value = ("VpcId", "vpc-a") if kind == "mirror" else ("ApiLBEndpoint", "api")
        out(StackId=kind, StackName="demo-"+kind, Outputs=[dict(OutputKey=key, OutputValue=value)])
    if args[:2] == ["ecs", "DeleteInstance"]:
        event("release")
        assert case in ("offline", "smoke-disappeared") and args[args.index("--InstanceId")+1] == iid
        (here / "gone").touch()
        out()
    assert args[:2] == ["ecs", "DescribeInstances"], args
    assert "--InstanceName" not in args
    if "--InstanceIds" in args:
        assert json.loads(args[args.index("--InstanceIds")+1]) == [iid]
    else:
        assert args[args.index("--Tag.1.Value")+1] in ("infra", "worker")
    if case == "truncated":
        out(TotalCount=1, Instances=dict(Instance=[]))
    if gone:
        out(TotalCount=0, Instances=dict(Instance=[]))
    tags = {"machine-uid": "worker", "cluster-uid": "infra", "namespace": ns}
    if case in ("foreign", "health-ecs_ownership"):
        tags["cluster-uid"] = "unrelated"
    if case in ("bad-tag", "smoke-conflict", "offline-conflict"):
        tags["machine-uid"] = "other"
    row = dict(InstanceId=iid, RegionId="test", VpcAttributes=dict(VpcId="other" if case == "vpc" else "vpc-a"),
               Tags=dict(Tag=[dict(TagKey="k8s.io/cluster-api-"+k, TagValue=v) for k, v in tags.items()]))
    out(TotalCount=1, Instances=dict(Instance=[row]))

assert args[:2] == ["--kubeconfig", "/fake/auth/kubeconfig"] or (case == "lifecycle" and args[:2] == ["--kubeconfig", "/root/kubeconfig"]), args
args = args[2:]
if args[0] == "-n":
    assert args[1] == ns
    args = args[2:]
cmd, kind = args[:2]
if cmd == "create":
    obj = json.load(sys.stdin)
    label = obj["kind"]
    if label == "Namespace":
        event("namespace")
        out(metadata=dict(name=ns, uid="ns-uid"))
    assert obj["metadata"]["namespace"] == ns
    ids = dict(Cluster="cluster", Machine="machine", AlibabaCloudCluster="infra", AlibabaCloudMachine="worker")
    out(kind=label, metadata=meta(ids.get(label, "bootstrap")))
if cmd == "patch":
    body = json.load(sys.stdin)
    if smoke:
        assert body["metadata"]["uid"] in ("infra", "worker")
        out()
    event("scale")
    assert kind == "machinedeployments.cluster.x-k8s.io" and args[2] == "caworkers-a"
    assert body[0] == dict(op="test", path="/metadata/uid", value="pool")
    assert body[-1]["value"] == 0
    (here / "gone").touch()
    out()
if cmd == "delete":
    uid = json.load(sys.stdin)["preconditions"]["uid"]
    if uid == "worker":
        event("delete-machine")
        (here / "gone").touch()
        (here / "held").touch()
    else:
        assert uid == "ns-uid" and gone
        event("cleanup")
    out()
assert cmd == "get", args
if kind == "deployments.apps,daemonsets.apps,pods":
    assert "-A" in args
    pod = dict(kind="Pod", metadata=dict(namespace="capa-system", name="old"),
               spec=dict(serviceAccountName="capa-controller-manager",
                         containers=[dict(env=[dict(name="ALIBABA_CLOUD_OIDC_TOKEN_FILE", value="DO_NOT_EXPORT")])]))
    out(items=[pod] if case == "oidc-active" else [])
if kind in ("deployment", "daemonset", "pods") and "-n" in args:
    scope = args[args.index("-n")+1]
    key = {"capa-system":"capa", "alibaba-cloud-csi-operator-system":"csi",
           "alibaba-cloud-controller-manager":"ccm"}.get(scope, "")
    ref = ""
    if key:
        import yaml
        lock = yaml.safe_load((here/"vars/images.yml").read_text())
        ref = lock["csi_operator_image_repo" if key=="csi" else key+"_image_repo"]+"@"+lock[key+"_release_digest"]
    container = "cloud-controller-manager" if key=="ccm" else "manager"
    if kind == "pods":
        if case == "health-capa_digest" and key == "capa":
            ref = "wrong"
        out(items=[dict(metadata=dict(labels=dict(app=key)), status=dict(containerStatuses=[
            dict(name=container, ready=True, imageID=ref)]))])
    if scope == "kube-system":
        container = "csi-plugin"
        ref = "registry.cn-hangzhou.aliyuncs.com/acs/csi-plugin:v1.35.3"
    out(metadata=dict(generation=2, ownerReferences=[dict(controller=True, uid="driver")]),
        spec=dict(replicas=1, env="DO_NOT_EXPORT",selector=dict(matchLabels=dict(app=key)),
                  template=dict(spec=dict(containers=[dict(name=container,image=ref)]))),
        status=dict(readyReplicas=1, updatedReplicas=1, availableReplicas=1, replicas=1,
                    observedGeneration=1 if case=="health-ccm" and key=="ccm" else 2, desiredNumberScheduled=1,
                    numberAvailable=1, currentNumberScheduled=1, updatedNumberScheduled=1,
                    numberReady=0 if case=="health-disk" and args[2]=="csi-disk-node" else 1))
if kind=="nodes":
    out(items=[dict(metadata=dict(name="node",uid="node"),spec=dict(providerID=provider),
                    status=dict(conditions=[dict(type="Ready",status="True")]))])
if kind=="volumeattachments.storage.k8s.io":
    out(items=[dict(metadata=dict(creationTimestamp="2025-01-01T00:00:00Z"), spec=dict(attacher="diskplugin.csi.alibabacloud.com",
                   source=dict(persistentVolumeName="pv"),nodeName="node"))] if case=="health-workers" else [])
if kind=="pvc" and case=="health-workers":
    out(items=[dict(metadata=dict(creationTimestamp="2025-01-01T00:00:00Z"), status=dict(phase="Pending"))])
if kind == "alibabacloudcsidriver":
    out(spec=dict(disk=dict(enabled=True), nas=dict(enabled=case!="health-nas")), metadata=dict(uid="driver",generation=2, finalizers=["csi.alibabacloud.com/storage-protection"]),
        status=dict(observedGeneration=1 if case in ("diagnostics", "degraded") else 2, conditions=[
            dict(type="Available", status="True", reason="Enabled", message="DO_NOT_EXPORT"),
            dict(type="Progressing", status="False"), dict(type="Degraded", status="False")]))
if kind in ("pvc", "svc", "pods", "pv", "volumesnapshotcontents.snapshot.storage.k8s.io") and case not in ("audit", "audit-mismatch"):
    out(items=[])
if kind == "pv":
    out(items=[dict(spec=dict(csi=dict(driver="diskplugin.csi.alibabacloud.com",volumeHandle="d-123")))])
if kind == "volumesnapshotcontents.snapshot.storage.k8s.io":
    out(items=[dict(spec=dict(driver="diskplugin.csi.alibabacloud.com"),status=dict(snapshotHandle="s-123"))])
if kind == "clusterversion":
    if case.startswith("offline") or case == "outage":
        sys.exit("connection refused")
    if case == "denied":
        sys.exit("Forbidden")
    out(spec=dict(clusterID="wrong" if case == "wrong" else "target"))
if kind == "namespace":
    sys.exit(0)
if kind == "alibabacloudmachine/smoke-test-worker":
    md = meta("worker", ("Machine", "machine"), resourceVersion="1",
              finalizers=["alibabacloudmachine.infrastructure.cluster.x-k8s.io"])
    if gone and case == "smoke-terminated":
        if not (here / "held").exists():
            sys.exit(0)
        (here / "held").unlink()
        md["deletionTimestamp"] = "now"
    out(metadata=md, spec=dict(providerID=provider),
        status=dict(instanceID=iid, instanceState="Running", failureReason="InstanceDisappeared" if gone else ""))
if kind == "alibabacloudclusters.infrastructure.cluster.x-k8s.io":
    out(metadata={}, items=[dict(metadata=dict(name="caworkers",namespace=ns))])
if kind == "crd" or "name" in args:
    print(kind)
    sys.exit(0)
if kind == "clusters.cluster.x-k8s.io/caworkers":
    out(metadata=meta("cluster"))
if kind.startswith("machinedeployments.cluster.x-k8s.io/"):
    if kind.endswith("-a"):
        out(metadata=meta("pool"))
    if case == "hidden":
        out(metadata=meta("foreign"))
    sys.exit(0)
if kind == "clusters.cluster.x-k8s.io":
    out(metadata=dict(name="caworkers", uid="cluster"), spec=dict(infrastructureRef=dict(name="caworkers", kind="AlibabaCloudCluster")))
if kind == "alibabacloudcluster":
    md = meta("infra", ("Cluster", "cluster"))
    md["name"] = "caworkers"
    out(metadata=md, spec=dict(region="test", controlPlaneEndpoint=dict(host="api")))
if gone:
    out(items=[])
if kind == "machinedeployments.cluster.x-k8s.io":
    md = meta("other" if case == "replaced" else "pool", ("Cluster", "cluster"), False)
    md["name"] = "caworkers-a"
    out(items=[dict(metadata=md, status=dict(readyReplicas=1), spec=dict(replicas=1,clusterName="caworkers", template=dict(spec=dict(infrastructureRef=dict(name="caworkers-worker")))))])
if kind == "machinesets.cluster.x-k8s.io":
    out(items=[dict(metadata=meta("set", ("MachineDeployment", "other" if case == "replaced" else "pool")))])
if kind == "machines.cluster.x-k8s.io":
    out(items=[dict(metadata=meta("machine", ("MachineSet", "set"), **({"deletionTimestamp":"2025-01-01T00:00:00Z"} if case=="health-workers" else {})), status=dict(nodeRef=dict(name="node")),
                    spec=dict(infrastructureRef=dict(name="worker", kind="AlibabaCloudMachine"), providerID=provider))])
if kind == "alibabacloudmachines":
    out(items=[dict(metadata=meta("worker", ("Machine", "machine")), status=dict(instanceID=iid),
                    spec=dict(regionID="test", providerID=provider))])
sys.exit("unknown command " + repr(args))
