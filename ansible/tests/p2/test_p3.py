"""Use isolated doubles for the complete P3 play. No registry or cloud calls."""
from datetime import datetime, timezone, timedelta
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
sys.path.insert(0, str(ROOT/"playbooks/filter_plugins"))
from p3_readiness import window, images

FAKE = r'''#!/usr/bin/env python3
import sys, os, json
from pathlib import Path
root=Path(os.environ["P2_STATE"])
fault=os.environ["FAULT"]
cmd=Path(sys.argv[0]).name
a=sys.argv[1:]
with (root/"calls").open("a") as f:
    print(cmd,file=f)
assert os.environ["MODE"]!="plan"
def out(x):
    print(json.dumps(x))
    sys.exit()
conditions=[dict(type=k,status=v) for k,v in (("Available","True"),("Progressing","False"),("Degraded","False"))]
cid=os.environ["CID"]
vpc="vpc-reviewed123"
if cmd=="skopeo":
    assert a[0]=="inspect" and a[-1].startswith("docker://")
    out(dict(Os="linux",Architecture="amd64",Digest="wrong" if fault=="digest" else a[-1].split("@")[1]))
if cmd=="aliyun":
    assert a[1] in ("GetCallerIdentity","GetOIDCProvider","GetRole","GetPolicy","DescribeInstances","DescribeVSwitchAttributes")
    if a[1]=="DescribeInstances":
        out(dict(Instances=dict(Instance=[dict(InstanceId="i-abc",VpcAttributes=dict(VpcId=vpc))])))
    if a[1]=="DescribeVSwitchAttributes":
        out(dict(VpcId=vpc,VSwitchId="vsw-reviewed123",AvailableIpAddressCount=5))
    if a[1]=="GetRole" and fault=="shared":
        out(dict(Role=dict(Description="PRIVATE_SENTINEL")))
if cmd=="oc":
    assert "get" in a
    if "clusterversion" in a and a[-1]=="json":
        out(dict(spec=dict(clusterID=cid),status=dict(desired=dict(version="4.20.50"))))
    if "authentication.config.openshift.io" in a:
        out(dict(metadata=dict(uid="auth",generation=3 if fault=="snapshot" else 2),
                 spec=dict(serviceAccountIssuer="https://issuer.test/ocp-"+cid)))
    if "/readyz" in a:
        print("ok")
        sys.exit()
    if "clusteroperators" in a:
        if fault=="health":
            conditions[-1]["status"]="True"
        out(dict(items=[dict(metadata=dict(name=k),status=dict(conditions=conditions))
                        for k in a[a.index("clusteroperators")+1:a.index("-o")]]))
    if "configmap/alibaba-cloud-config" in a:
        out(dict(metadata=dict(uid="cm"),data={"cloud.conf":json.dumps(dict(Global=dict(
            region="cn-wulanchabu",clusterID="demo",zoneid="test",vpcid=vpc,vswitchid="vsw-reviewed123")))}))
    if "nodes" in a:
        out(dict(items=[dict(metadata=dict(uid="node"),spec=dict(providerID="cn-wulanchabu.i-abc"),
                             status=dict(conditions=[dict(type="Ready",status="True")]))]))
    if "services" in a:
        out(dict(items=[]))
    if "alibabacloudcsidriver" in a:
        out(dict(metadata=dict(uid="driver",generation=1, name="cluster",finalizers=["csi.alibabacloud.com/storage-protection"]),status=dict(observedGeneration=1,conditions=conditions),
                 spec=dict(auth={},disk=dict(enabled=True,snapshot=dict(enabled=True)),nas=dict(enabled=True))))
    if "deployments.apps,daemonsets.apps,pods" in a:
        out(json.loads((root/"deployments").read_text()))
os.execv(str(root/"fake"/cmd),[cmd]+a)
'''

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp).resolve()/"project"/"ansible"
    for part in ("playbooks","vars","files","tasks","callback_plugins"):
        shutil.copytree(ROOT/part,root/part)
    for file in ("ansible.cfg","inventory.yml"):
        shutil.copyfile(ROOT/file,root/file)
    (root/"fake").mkdir()
    for name in ("oc","aliyun","skopeo","curl","openssl"):
        shutil.copyfile(ROOT/"tests/p2/fake",root/"fake"/name)
        (root/"fake"/name).chmod(0o700)
        (root/name).write_text(FAKE)
        (root/name).chmod(0o700)
    cfg={}
    for name in ("p2","p3"):
        cfg.update(yaml.safe_load((ROOT/f"oidc-{name}.example.yml").read_text()))
    cid=cfg["oidc_cluster_id"]
    account=cfg["oidc_account"]
    def run(action, fault="", expected=""):
        (root/"inputs").write_text(json.dumps(dict(cfg,p3_action=action,p3_confirm=f"{action}/{account}/{cid}")))
        (root/"calls").write_text("")
        res=subprocess.run(["ansible-playbook","-i","inventory.yml","playbooks/identity-oidc-p3.yml","-e","@inputs"],
            cwd=root,env=dict(PATH=str(root)+":"+os.environ["PATH"],HOME=str(root),ANSIBLE_PIPELINING="True",
                             P2_STATE=str(root),CID=cid,MODE=action,FAULT=fault),text=True,
            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=480)
        assert not any(x in res.stdout for x in ("PRIVATE_SENTINEL",account,cid,"issuer.test"))
        calls=(root/"calls").read_text().splitlines()
        assert (res.returncode!=0)==bool(expected) and expected in res.stdout, res.stdout[-1400:]
        if action=="plan" or fault=="unapproved":
            assert not calls
        if not expected and action=="preflight":
            assert calls.count("skopeo")==7
        if action=="baseline":
            assert "skopeo" not in calls
        print(action,fault,"passed",flush=True)
    run("plan")
    run("baseline","unapproved","Allow only isolated")
    expires=(datetime.now(timezone.utc)+timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cfg["p3_window"].update(expires_utc=expires,isolated=True,backup_verified=True,legacy_verified=True,
                            budget_cny=1,exit_owner="PRIVATE_SENTINEL")
    assert window(cfg["p3_window"],True)
    assert not window(dict(cfg["p3_window"],rollback_minutes=1440),True)
    assert not images(["mutable:latest"]*4,True)
    with tempfile.TemporaryDirectory(dir=root.parent.parent) as directory:
        saved=Path(directory)/"baseline.json"
        saved.write_text(json.dumps(dict(cluster=cid,uid="auth",target="https://issuer.test/ocp-"+cid,
                                         generation=1,present=False,original="")))
        saved.chmod(0o600)
        cfg.update(oidc_host="issuer.test",oidc_snapshot=str(saved),oidc_ca_sha1="a"*40,output_dir=str(root),
                   cluster_name="demo",region=cfg["p2_region"],openshift_version="4.20.50",p3_images_reviewed=True,
                   csi_oidc_operator_digest="sha256:"+"bc"*32,csi_oidc_plugin_digest="sha256:"+"cd"*32,
                   ccm_oidc_image=cfg["ccm_oidc_image"].replace("d"*64,"de"*32),**fixture(root/"candidate"))
        stack=dict(stack="s",mirror="m",region=cfg["region"],platform="public",vpc="vpc-reviewed123",endpoint="api.test",name="demo")
        (root/"state.yml").write_text(json.dumps(dict(ownership=dict(cluster_id=cid,stack=stack),cluster_stack_id="s",
            mirror_stack_id="m",mirror_vpc_id=stack["vpc"],mirror_private_vsw_1="vsw-reviewed123",api_lb_endpoint=stack["endpoint"])))
        pins=yaml.safe_load((ROOT/"vars/images.yml").read_text())
        items=[]
        for k,ns,name in [("capa","capa-system","capa-controller-manager"),
                          ("csi","alibaba-cloud-csi-operator-system","alibaba-cloud-csi-operator-controller-manager"),
                          ("ccm","alibaba-cloud-controller-manager","alibaba-cloud-controller-manager")]:
            ref=pins[k+("_operator" if k=="csi" else "")+"_image_repo"]+"@"+pins[k+"_release_digest"]
            pod=dict(containers=[dict(image=ref)])
            items.append(dict(kind="Deployment",metadata=dict(namespace=ns,name=name,generation=1),
                              spec=dict(replicas=1,template=dict(spec=pod)),
                              status=dict(observedGeneration=1,replicas=1,availableReplicas=1,updatedReplicas=1,readyReplicas=1)))
        (root/"deployments").write_text(json.dumps(dict(items=items)))
        run("preflight")
        run("baseline")
        for fault,expected in [("account","Verify operator account"),("snapshot","Require the exact original"),
                               ("health","Require healthy control plane"),("shared","Require explicit absence"),
                               ("digest","Check digest and architecture")]:
            run("preflight",fault,expected)
