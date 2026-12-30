"""Synthetic CSI workloads and RAM state. Never invoke a real cluster or cloud CLI."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import yaml
from ansible.errors import AnsibleFilterError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"playbooks/filter_plugins"))
from p2_identity import render
from csi_identity import transition

OC = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
a = sys.argv[1:]
root = Path(os.environ["P2_STATE"])
file = root/"cr"
cr = json.loads(file.read_text())
fault = os.environ["FAULT"]
owner = dict(controller=True, uid="foreign" if fault=="owner" else "registered",
             kind="AlibabaCloudCSIDriver",name="cluster")
if "clusterversion" in a and a[-1]=="json":
    result = dict(spec=dict(clusterID=os.environ["CID"]),status=dict(desired=dict(version="4.20.50"),
                  history=[dict(version="4.20.50",state="Completed")]))
elif "olmconfigs.operators.coreos.com" in a:
    result = {"metadata":{"name":"cluster"},"spec":{"features":{"roleAggregation":{"disable":True}}}}
elif any(".k8s.io" in x or ".coreos.com" in x for x in a):
    result = {"items":[]}
elif "deployment/alibaba-cloud-csi-operator-controller-manager" in a:
    image = "quay.io/samzhu/alibaba-cloud-csi-operator@sha256:"+"b"*64
    result = dict(metadata=dict(generation=1),status=dict(observedGeneration=1,readyReplicas=1,updatedReplicas=1,replicas=1),
                  spec=dict(replicas=1,template=dict(spec=dict(containers=[dict(name="manager",image=image)]))))
elif "alibabacloudcsidriver" in a:
    if "patch" in a:
        assert "--patch-file=/dev/stdin" in a
        patch = json.load(sys.stdin)
        for op,k in zip(patch[:2],["uid","resourceVersion"]):
            assert op==dict(op="test",path="/metadata/"+k,value=cr["metadata"][k])
        assert len(patch)==3 and patch[2]["path"]=="/spec/auth/oidc"
        if patch[2]["op"]=="add":
            assert isinstance(patch[2]["value"]["account"],str)
            cr["spec"]["auth"]["oidc"]=patch[2]["value"]
        else:
            del cr["spec"]["auth"]["oidc"]
        cr["metadata"]["generation"]+=1
        cr["metadata"]["resourceVersion"]=str(cr["metadata"]["generation"])
        cr["status"]["observedGeneration"]+=1
        file.write_text(json.dumps(cr))
    result=cr
elif "sa" in a:
    result=dict(metadata=dict(ownerReferences=[owner]))
elif "deployment" in a or "daemonset" in a:
    name=a[a.index("get")+2]
    assert ("daemonset" in a)==name.endswith("-node")
    oidc=cr["spec"]["auth"].get("oidc",{})
    plugin=dict(name="csi-plugin",env=[])
    pod=dict(serviceAccountName="alibaba-cloud-csi-sa",containers=[plugin],volumes=[])
    if oidc.get("phase")=="Active":
        pod["serviceAccountName"]=name
        pod["volumes"]=[dict(name="csi-oidc",projected=dict(sources=[dict(serviceAccountToken=dict(
            path="token",audience="sts.aliyuncs.com",expirationSeconds=3600))]))]
        plugin["volumeMounts"]=[dict(name="csi-oidc",mountPath="/var/run/oidc",readOnly=True)]
        plugin["image"]="registry.cn-hangzhou.aliyuncs.com/acs/csi-plugin@"+oidc["pluginDigest"]
        env=json.loads((root/name).read_text())
        if fault=="mixed":
            env["ACCESS_KEY_ID"]="PRIVATE_SENTINEL"
        plugin["env"]=[dict(name=k,value=v) for k,v in env.items()]
    result=dict(metadata=dict(name=name,namespace="kube-system",ownerReferences=[owner]),spec=dict(template=dict(spec=pod)))
else:
    os.execv(str(root/"fake/oc"),["oc"]+a)
print(json.dumps(result))
'''

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    for folder in ("playbooks","tasks","vars","callback_plugins"):
        shutil.copytree(ROOT/folder,root/folder)
    for name in ("ansible.cfg","inventory.yml"):
        shutil.copyfile(ROOT/name,root/name)
    (root/"fake").mkdir()
    for name in ("aliyun","openssl","curl","fake/oc"):
        shutil.copyfile(ROOT/"tests/p2/fake",root/name)
        (root/name).chmod(0o700)
    (root/"oc").write_text(OC)
    (root/"oc").chmod(0o700)
    cfg = yaml.safe_load((ROOT/"oidc-p2.example.yml").read_text())
    cfg.update(yaml.safe_load((ROOT/"oidc-csi.example.yml").read_text()))
    cfg.update(openshift_version="4.20.50",oidc_host="issuer.test", oidc_ca_sha1="a"*40, cluster_name="demo", output_dir=tmp,
               region=cfg["p2_region"], csi_identity_reviewed=True, csi_identity_retries=1)
    cid, account = cfg["oidc_cluster_id"], cfg["oidc_account"]
    stack=dict(stack="s",mirror="m",region=cfg["region"],platform="public",vpc="vpc-reviewed",endpoint="api.test",name="demo")
    (root/"state.yml").write_text(json.dumps(dict(ownership=dict(cluster_id=cid,stack=stack),cluster_stack_id="s",
        mirror_stack_id="m",mirror_vpc_id=stack["vpc"],mirror_private_vsw_1="vsw-reviewed123",api_lb_endpoint=stack["endpoint"])))
    cr=dict(metadata=dict(uid="registered",name="cluster",generation=1,resourceVersion="1",
                          finalizers=["csi.alibabacloud.com/storage-protection"],annotations=dict(hidden="PRIVATE_SENTINEL")),
            spec=dict(auth=dict(ramToken="v2"),disk=dict(enabled=True,snapshot=dict(enabled=True)),nas=dict(enabled=True)),
            status=dict(observedGeneration=1,conditions=[dict(type=k,status=v) for k,v in
                                                        (("Available","True"),("Degraded","False"),("Progressing","False"))]))
    (root/"cr").write_text(json.dumps(cr))
    components=cfg["p2_components"]
    def plan(c):
        return render(c,account,cid,"issuer.test",cfg["region"],cfg["oidc_sts_endpoint"])
    for modified in (dict(service_account="default"),dict(profile="observe"),dict(vswitch_id="*"),dict(action="ecs:*")):
        try:
            plan({"csi-nas-controller":dict(components["csi-nas-controller"],**modified)})
        except AnsibleFilterError:
            continue
        raise AssertionError("bad profile")
    try:
        transition(cr,components,{},"apply")
    except AnsibleFilterError:
        pass
    else:
        raise AssertionError("skipped preparation")
    for t in plan(components):
        name=t["component"]
        assert t["trust"]["Statement"][0]["Condition"]["StringEquals"]["oidc:sub"]=="system:serviceaccount:kube-system:"+name
        for rule in t["policy"]["Statement"]:
            assert all("*" not in a and a.startswith("ecs:" if "-disk-" in name else "nas:") for a in rule["Action"])
            if name.endswith("-node"):
                assert all(":Describe" in a for a in rule["Action"])
        env=dict(t["env"],ALIBABA_CLOUD_STS_REGION=cfg["region"],ALIBABA_CLOUD_VPC_ENDPOINT_ENABLED="false",
                 ALIBABA_CLOUD_ECS_METADATA_DISABLED="true",ALIBABA_CLOUD_CLI_PROFILE_DISABLED="true",
                 ALIBABA_CLOUD_CREDENTIALS_FILE="/var/run/oidc/no-profile",ALIBABA_CLOUD_ACK_ADDON_TOKEN_PATH="/var/run/oidc/no-addon")
        if "-disk-" in name:
            env["DISK_AD_CONTROLLER"]="true"
        (root/name).write_text(json.dumps(env))

    def ram(action, changed):
        confirm="/".join([action,account,cid,",".join(sorted(components))])
        (root/"inputs").write_text(json.dumps(dict(cfg,p2_action=action,p2_reviewed=True,
                                                   p2_confirm=confirm,p2_consumers_stopped=True)))
        p=subprocess.run(["ansible-playbook","-i","inventory.yml","playbooks/identity-oidc-components.yml","-e","@inputs"],
                         cwd=root, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=440,
                         env=dict(HOME=tmp, PATH=tmp+":"+os.environ["PATH"], CID=cid, P2_STATE=tmp, FAULT="",
                                  MODE=action, ANSIBLE_PIPELINING="True"))
        assert "PRIVATE_SENTINEL" not in p.stdout
        assert p.returncode==0 and ("changed="+str(changed)+" ") in p.stdout,p.stdout[-1150:]
        assert len(list(root.glob("*.link")))==(4 if action=="apply" else 0)
        print("RAM",action,changed,"passed",flush=True)

    def run(action, generation, fault=""):
        confirm="/".join([action,account,cid,cfg["csi_oidc_operator_digest"],cfg["csi_oidc_plugin_digest"]])
        params=dict(cfg,csi_identity_confirm=confirm)
        play="identity-oidc-csi.yml"
        if action=="rollback" and generation==json.loads((root/"cr").read_text())["metadata"]["generation"]+1:
            params.update(p2_stop="csi")
            play="identity-oidc-stop.yml"
        else:
            params.update(csi_identity_action=action)
        (root/"inputs").write_text(json.dumps(params))
        p=subprocess.run(["ansible-playbook","-i","inventory.yml","playbooks/"+play,"-e","@inputs"],
                         cwd=root, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180,
                         env=dict(HOME=tmp, PATH=tmp+":"+os.environ["PATH"], CID=cid, P2_STATE=tmp, FAULT=fault,
                                  MODE="plan" if action=="plan" else "audit", ANSIBLE_PIPELINING="True"))
        assert "PRIVATE_SENTINEL" not in p.stdout
        assert (p.returncode!=0)==bool(fault),p.stdout[-1250:]
        assert json.loads((root/"cr").read_text())["metadata"]["generation"]==generation
        print(action,fault,"passed",flush=True)

    run("plan",1)
    run("prepare",2)
    run("prepare",2)
    ram("apply",12)
    ram("apply",0)
    run("apply",2,"owner")
    run("preflight",2)
    run("apply",3)
    run("apply",3)
    run("preflight",3,"mixed")
    run("rollback",4)
    run("rollback",4)
    assert json.loads((root/"cr").read_text())["spec"]==cr["spec"]
    ram("revoke",12)
    ram("revoke",0)
