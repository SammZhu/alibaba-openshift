"""Local oc double for OLM checks. No cluster access."""
import json
import os
import sys
from pathlib import Path

root = Path(__file__).parent
args = sys.argv[1:]
case = os.environ['SCENARIO']
assert args[:2] in (["--kubeconfig", "/fake/auth/kubeconfig"], ["--kubeconfig", "/root/kubeconfig"])
assert "SENSITIVE" not in str(args)
with (root / "calls").open("a") as log:
    print(*args, file=log)

ns = "openshift-adp"
pkg = "redhat-oadp-operator"
csv = "oadp-operator.v1.4.0"
api = "dataprotectionapplications.oadp.openshift.io"


def reply(**obj):
    print(json.dumps(obj))
    sys.exit()


def meta(name, uid):
    return dict(name=name, namespace=ns, uid=uid)


if "create" in args:
    obj = json.load(sys.stdin)
    assert case == "missing" and obj["kind"] in ("Namespace", "OperatorGroup", "Subscription")
    if obj["kind"] == "Subscription":
        assert obj["spec"]["installPlanApproval"] == "Manual" and obj["spec"]["channel"] == "stable-test"
    reply()
if "apply" in args:
    body = sys.stdin.read()
    assert case == "ready" and ("kind: Secret" in body and "SENSITIVE" in body or "kind: DataProtectionApplication" in body)
    reply()
i = args.index("get")
key = args[i+1].split(".")[0]
if key == "clusterversion":
    reply(spec=dict(clusterID="id"), status=dict(desired=dict(version="4.20.50"),
          history=[dict(version="4.20.50",state="Completed")]))
if key == "olmconfigs":
    reply(metadata=dict(name="cluster"),spec=dict(features=dict(roleAggregation=dict(disable=True))))
if "-A" in args or "-n" not in args:
    if key == "namespace":
        sys.exit()
    if key == "installplans":
        if case == "partial":
            reply(metadata={"continue":"more"},items=[])
        reply(items=[dict(status=dict(phase="RequiresApproval"))])
    if key == "subscriptions" and case == "conflict":
        reply(items=[dict(spec=dict(name="alibaba-cloud-csi-operator",installPlanApproval="Manual"))])
    if key == "crd":
        reply(metadata={}, spec=dict(scope="Namespaced", versions=[dict(name="v1alpha1",served=case!="unserved")]),
              status=dict(conditions=[dict(type="Established",status="True")]))
    reply(items=[])
assert args[args.index("-n")+1] == ns
if case == "missing":
    reply(items=[])
if key == "operatorgroups":
    reply(items=[dict(metadata=meta("openshift-adp-operatorgroup","og"),
                      spec=dict(targetNamespaces=[] if case=="global" else [ns]))])
if key == "subscriptions":
    reply(items=[dict(metadata=meta(pkg, "sub"), spec=dict(name=pkg,sourceNamespace="openshift-marketplace",
          source="redhat-operators", channel="stable-test",installPlanApproval="Automatic" if case=="automatic" else "Manual"),
          status=dict(state="AtLatestKnown",installedCSV=csv,currentCSV=csv,
                      installPlanRef=dict(name="install-1",uid="plan",namespace=ns,kind="InstallPlan")))])
if key == "installplans":
    assert args[i+2] == "install-1"
    owner = dict(kind="Subscription",name=pkg,uid="wrong" if case=="foreign" else "sub")
    reply(metadata=dict(meta("install-1","other" if case=="replaced" else "plan"),ownerReferences=[owner]),
          spec=dict(approval="Manual",approved=case!="pending",clusterServiceVersionNames=[csv]),
          status=dict(phase="Complete" if case!="pending" else "RequiresApproval"))
if key == "clusterserviceversions":
    assert args[i+2] == csv
    reply(metadata=dict(meta(csv,"csv"),labels={"olm.copiedFrom":"elsewhere"} if case=="copied" else {}),spec=dict(customresourcedefinitions=dict(owned=[
          dict(name=api,kind="DataProtectionApplication",version="v1alpha1")])),
          status=dict(phase="Failed" if case=="failed" else "Succeeded"))
raise AssertionError(args)
