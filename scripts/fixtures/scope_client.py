"""Strict doubles for the actual maintenance and teardown plays."""
import json
import os
from pathlib import Path
import sys

home = Path(__file__).parent
args = sys.argv[1:]
case = os.environ["SCOPE_CASE"]


def event(action):
    with (home / "events").open("a") as f:
        print(action, file=f)


def output(**values):
    print(json.dumps(values))
    sys.exit(0)


def value(flag):
    return args[args.index(flag)+1]


def again(key):
    marker = home / key
    old = marker.exists()
    marker.touch()
    return old


if Path(__file__).name == "oc":
    assert args[0] == "--kubeconfig"
    op, kind = args[2:4]
    if op == "delete":
        uid = json.load(sys.stdin)["preconditions"]["uid"]
        assert kind == "--raw=/api/v1/namespaces/demo/" + uid + "/mine", args
        event(uid)
        output()
    if op == "patch":
        event("patch")
        data = json.load(sys.stdin)
        assert data["metadata"]["resourceVersion"] == "42"
        assert data["spec"]["disk"]["enabled"] is False
        (home / "patched").touch()
    if kind == "clusterversion":
        changed = case == "wrong" or (case == "swapped" and again("seen"))
        output(spec=dict(clusterID="other" if changed else "target"))
    if kind == "alibabacloudcsidriver":
        off = (home / "patched").exists()
        output(metadata=dict(generation=2, uid="driver", resourceVersion="42",
                             finalizers=["csi.alibabacloud.com/storage-protection"]),
               spec=dict(disk=dict(enabled=not off), nas=dict(enabled=False)),
               status=dict(observedGeneration=2, conditions=[
                   dict(type="Available", status="True", reason="Disabled"),
                   dict(type="Degraded", status="False"), dict(type="Progressing", status="False")]))
    if kind == "deployments.apps,daemonsets.apps,pods":
        assert op == "get" and "-A" in args
        output(items=[])
    if kind in ("crd", "kube-system", "crd/alibabacloudcsidrivers.csi.alibabacloud.com"):
        sys.exit(0)
    if kind.startswith("storageclasses") or kind == "pv,pvc,volumesnapshotcontents.snapshot.storage.k8s.io":
        output(items=[])
    if kind == "pv":
        output(items=[dict(metadata=dict(name="pv", uid="pv"),
                           spec=dict(persistentVolumeReclaimPolicy="Retain" if case == "retain" else "Delete",
                                     csi=dict(driver="diskplugin.csi.alibabacloud.com", volumeHandle="d-mine")))])
    if kind.startswith("volumesnapshotcontents"):
        output(items=[dict(metadata=dict(name="snap", uid="snap"), spec=dict(deletionPolicy="Retain"),
                           status=dict(snapshotHandle="s-foreign"))] if case == "snapshot" else [])
    if kind in ("pvc", "svc", "pods"):
        uid = dict(pvc="persistentvolumeclaims", svc="services", pods="pods")[kind]
        if kind == "pvc" and case == "drift" and again("pvc"):
            uid = "replacement"
        rows = [dict(metadata=dict(name="mine", namespace="demo", uid=uid),
                     spec=dict(type="LoadBalancer", volumes=[dict(persistentVolumeClaim=dict(claimName="mine"))]))]
        if kind == "pods":
            rows.append(dict(metadata=dict(name="unrelated", namespace="demo", uid="foreign"), spec={}))
        output(items=rows)
    raise AssertionError(args)

op = args[1]
if op in ("ls", "GetRole"):
    output()
if op in ("cp", "rm", "ImportImage"):
    event(op)
    key = home / "transfer"
    if op == "cp":
        assert args[3].startswith("oss://stage/transit/") and args[3].endswith("/discovery.iso")
        key.write_text(args[3])
    elif op == "ImportImage":
        assert "oss://stage/"+value("--DiskDeviceMapping.1.OSSObject") == key.read_text()
        output(ImageId="m-test")
    else:
        assert args[2] == key.read_text()
    output()
if op == "GetStack":
    sid = value("--StackId")
    if (home / ("deleted-"+sid)).exists():
        output(Status="DELETE_COMPLETE")
    k, v = ("VpcId", "vpc") if sid == "mirror" else ("ApiLBEndpoint", "api")
    output(StackId=sid, StackName="demo-"+sid, Outputs=[dict(OutputKey=k, OutputValue=v)])
if op in ("CreateVSwitch", "CreateSnatEntry"):
    assert value("--profile") == "test"
    event(op)
    if op == "CreateVSwitch":
        assert value("--CidrBlock") == "10.0.1.0/24"
        output(VSwitchId="vsw-test")
    output(SnatEntryId="entry")
if op == "DescribeVSwitchAttributes":
    output(Status="Available", VSwitchId="vsw-test", VpcId="vpc", ZoneId="zone", CidrBlock="10.0.1.0/24")
if op == "DescribeSnatTableEntries":
    row = dict(SnatEntryId="entry", SnatTableId="table", SnatIp="192.0.2.1",
               SourceVSwitchId="foreign" if case == "snat" and again("snat") else "vsw-test")
    output(TotalCount=1, SnatTableEntries=dict(SnatTableEntry=[row]))
if op == "DescribeSnapshots":
    assert json.loads(value("--SnapshotIds")) == ["s-mine"]
    output(TotalCount=1, NextToken="more" if case == "partial" else "",
           Snapshots=dict(Snapshot=[dict(SnapshotId="s-mine", SourceDiskId="other" if case == "disk" else "d-mine")]))
if op == "DescribeImages":
    if case == "upload" and "--ImageName" in args:
        output(TotalCount=0, Images=dict(Image=[]))
    if case in ("upload", "reuse", "worker"):
        name = "rhcos-worker-aliyun" if case == "worker" else "openshift-demo-iso"
        output(TotalCount=1, Images=dict(Image=[dict(ImageId="m-test", ImageOwnerAlias="self", ImageName=name, Status="Available")]))
    if case == "fresh":
        output(TotalCount=0, Images=dict(Image=[]))
    snap = "s-other" if case == "remap" and again("map") else "s-image"
    output(TotalCount=1, Images=dict(Image=[dict(ImageId="m-test", ImageOwnerAlias="self", ImageName="demo-iso",
           DiskDeviceMappings=dict(DiskDeviceMapping=[dict(SnapshotId=snap)]))]))
if op.startswith("Delete"):
    event(op)
    assert "--Force" not in args
    if op == "DeleteStack":
        (home / ("deleted-"+value("--StackId"))).touch()
        if case == "interrupted":
            sys.exit("lost ROS response")
    elif op == "DeleteSnapshot":
        assert value("--SnapshotId") in ("s-mine", "s-image")
        if case == "error":
            sys.exit("Forbidden")
    elif op == "DeleteSnatEntry":
        assert value("--SnatEntryId") == "entry"
    elif op == "DeleteVSwitch":
        assert value("--VSwitchId") == "vsw-test"
    elif op == "DeleteImage":
        assert value("--ImageId") == "m-test"
    else:
        raise AssertionError(args)
    output()
raise AssertionError(args)
