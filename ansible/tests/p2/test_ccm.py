"""Synthetic CCM workloads and RAM state. Never invoke a real cluster or cloud CLI."""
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
import re
import jinja2
from ccm_identity import fingerprint, services, transition, legacy_safe
OC = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
a = sys.argv[1:]
root = Path(os.environ["P2_STATE"])
file = root/"cr"
cr = json.loads(file.read_text())
fault = os.environ["FAULT"]
if "clusterversion" in a and a[-1]=="json":
    result = dict(spec=dict(clusterID=os.environ["CID"]),status=dict(desired=dict(version="4.20.50"),
                  history=[dict(version="4.20.50",state="Completed")]))
elif "olmconfigs.operators.coreos.com" in a:
    result = {"metadata":{"name":"cluster"},"spec":{"features":{"roleAggregation":{"disable":True}}}}
elif any(".k8s.io" in x or ".coreos.com" in x for x in a):
    result = {"items":[]}
elif "deployment/alibaba-cloud-controller-manager" in a:
    if "patch" in a:
        assert "--patch-file=/dev/stdin" in a
        patch=json.load(sys.stdin)
        for op,k in zip(patch[:2],["uid","resourceVersion"]):
            assert op==dict(op="test",path="/metadata/"+k,value=cr["metadata"][k])
        for op in patch[2:]:
            *parts,key=op["path"][1:].replace("~1","%").split("/")
            key=key.replace("%","/")
            parent=cr
            for k in parts:
                parent=parent[k]
            if op["op"]=="remove":
                del parent[key]
            else:
                parent[key]=op["value"]
        cr["metadata"]["generation"]+=1
        cr["metadata"]["resourceVersion"]=str(cr["metadata"]["generation"])
        cr["status"]["observedGeneration"]+=1
        for k in ("replicas","availableReplicas","updatedReplicas","readyReplicas"):
            cr["status"][k]=cr["spec"]["replicas"]
        file.write_text(json.dumps(cr))
    result=cr
elif "networks.config.openshift.io" in a:
    result=dict(spec=dict(networkType="OVNKubernetes"))
elif "serviceaccount/cloud-controller-manager" in a:
    result=dict(metadata=dict(name="cloud-controller-manager",uid="sa-uid"))
elif "configmap/alibaba-cloud-config" in a:
    result=json.loads((root/"cm").read_text())
elif "services" in a:
    result=dict(items=[])
elif "nodes" in a:
    uid="drift" if fault=="drift" and cr["spec"]["replicas"]==0 else "ready"
    result=dict(items=[dict(metadata=dict(uid=uid),spec=dict(providerID="cn-wulanchabu.i-abc"),
                            status=dict(conditions=[dict(type="Ready",status="True")]))])
elif a[:2]==["ecs","DescribeInstances"]:
    result=dict(Instances=dict(Instance=[dict(InstanceId="i-abc",VpcAttributes=dict(VpcId="vpc-reviewed123"))]))
elif sys.argv[0].endswith("aliyun"):
    os.execv(str(root/"fake/aliyun"),["aliyun"]+a)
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
    for name in ("fake/aliyun","openssl","curl","fake/oc"):
        shutil.copyfile(ROOT/"tests/p2/fake",root/name)
        (root/name).chmod(0o700)
    (root/"aliyun").write_text(OC)
    (root/"aliyun").chmod(0o700)
    (root/"oc").write_text(OC)
    (root/"oc").chmod(0o700)
    cfg = yaml.safe_load((ROOT/"oidc-p2.example.yml").read_text())
    cfg.update(yaml.safe_load((ROOT/"oidc-ccm.example.yml").read_text()))
    cfg.update(openshift_version="4.20.50",oidc_host="issuer.test", oidc_ca_sha1="a"*40, cluster_name="demo", output_dir=tmp,
               region=cfg["p2_region"], ccm_identity_reviewed=True, ccm_identity_retries=1)
    cid, account = cfg["oidc_cluster_id"], cfg["oidc_account"]
    stack=dict(stack="s",mirror="m",region=cfg["region"],platform="public",vpc="vpc-reviewed123",endpoint="api.test",name="demo")
    (root/"state.yml").write_text(json.dumps(dict(ownership=dict(cluster_id=cid,stack=stack),cluster_stack_id="s",
        mirror_stack_id="m",mirror_vpc_id=stack["vpc"],mirror_private_vsw_1="vsw-reviewed123",api_lb_endpoint=stack["endpoint"])))
    cfg.update(base_domain="test",ccm_oidc_image=cfg["ccm_oidc_image"].replace("a"*64,"b"*64))
    env=jinja2.Environment()
    env.filters["mandatory"]=lambda x:x
    env.tests["match"]=lambda x,pattern:bool(re.match(pattern,x))
    images=yaml.safe_load((ROOT/"vars/images.yml").read_text())
    template=env.from_string((ROOT.parent/"custom_manifests/01-alibaba-ccm.yaml.j2").read_text())
    manifest=template.render(**cfg,_verified_ccm_digest=images["ccm_release_digest"],ccm_image_repo=images["ccm_image_repo"])
    cr=next(x for x in yaml.safe_load_all(manifest) if x and x["kind"]=="Deployment")
    cr["metadata"].update(uid="registered",generation=1,resourceVersion="1",annotations=dict(hidden="PRIVATE_SENTINEL"))
    cr["status"]=dict(observedGeneration=1,replicas=2,availableReplicas=2,updatedReplicas=2,readyReplicas=2)
    cm=dict(metadata=dict(uid="cm"),data={"cloud.conf":json.dumps(dict(Global=dict(region=cfg["region"],clusterID="demo",
            zoneid="test",vpcid=stack["vpc"],vswitchid="vsw-reviewed123")))})
    (root/"cm").write_text(json.dumps(cm))
    (root/"cr").write_text(json.dumps(cr))
    components=cfg["p2_components"]
    def plan(c):
        return render(c,account,cid,"issuer.test",cfg["region"],cfg["oidc_sts_endpoint"])
    target=plan(components)[0]
    assert target["policy"]["Statement"][0]["Action"]==["ecs:DescribeInstances"] and len(target["policy"]["Statement"])==1
    spec=components["ccm"]
    full=dict(spec,load_balancers=["clb","nlb"],vswitch_ids=["vsw-reviewed123"],route_table_ids=["vtb-reviewed123"])
    rules=plan(dict(ccm=full))[0]["policy"]["Statement"]
    actions={a for r in rules for a in r["Action"]}
    assert {"vpc:CreateRouteEntries","slb:CreateLoadBalancer","nlb:CreateLoadBalancer"} <= actions
    assert not any("*" in a or a.startswith("ram:") for a in actions)
    for modified in (dict(service_account="default"),dict(route_table_ids=["*"]),dict(load_balancers=["nlb"]),dict(action="ecs:*")):
        try:
            plan(dict(ccm=dict(spec,**modified)))
        except AnsibleFilterError:
            continue
        raise AssertionError("bad profile")
    approval=fingerprint([target,spec,cfg["ccm_oidc_image"]])
    def rejected(fn, *args):
        try:
            fn(*args)
        except AnsibleFilterError:
            return
        raise AssertionError("expected rejection")

    svc=dict(metadata={},spec=dict(type="LoadBalancer"))
    rejected(services,[svc],[])
    assert services([svc],["clb"])
    svc["spec"]["loadBalancerClass"]="alibabacloud.com/nlb"
    rejected(services,[svc],["clb"])
    assert services([svc],["nlb"])
    sa=dict(metadata=dict(name="cloud-controller-manager",uid="sa-uid"))
    previous=cr["spec"]["template"]["spec"]["containers"][0]["image"]
    def stage(obj,config,selection,net):
        return transition(obj,config,sa,plan(dict(ccm=selection))[0],selection,previous,cfg["ccm_oidc_image"],
                          cfg["region"],"demo","test",dict(networkType=net,clusterNetwork=[dict(cidr="10.0.0.0/16")]),"stage")
    mixed=json.loads(json.dumps(cr))
    mixed["spec"]["template"]["spec"]["containers"][0]["env"].append(dict(name="ACCESS_KEY_ID",value="PRIVATE_SENTINEL"))
    rejected(stage,mixed,cm,spec,"OVNKubernetes")
    routed=json.loads(json.dumps(cr))
    command=routed["spec"]["template"]["spec"]["containers"][0]["command"]
    command[2]="--configure-cloud-routes=true"
    command.append("--cluster-cidr=10.0.0.0/16")
    config=json.loads(cm["data"]["cloud.conf"])
    config["Global"]["routeTableIDs"]="vtb-reviewed123"
    tables=dict(cm,data={"cloud.conf":json.dumps(config)})
    rejected(stage,routed,tables,full,"OVNKubernetes")
    patch=stage(routed,tables,full,"custom")["patch"]
    pod=patch[-2]["value"]["spec"]
    assert "--controllers=node,route,service,nlb" in pod["containers"][0]["command"]
    assert not legacy_safe(dict(metadata={},spec=dict(template=dict(spec=pod))))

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
        assert len(list(root.glob("*.link")))==(1 if action=="apply" else 0)
        print("RAM",action,changed,"passed",flush=True)

    def run(action, generation, fault=""):
        confirm=action+"/"+approval
        params=dict(cfg,ccm_identity_confirm=confirm)
        play="identity-oidc-ccm.yml"
        if action=="rollback" and generation==json.loads((root/"cr").read_text())["metadata"]["generation"]+1:
            params.update(p2_stop="ccm")
            play="identity-oidc-stop.yml"
        else:
            params.update(ccm_identity_action=action)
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
    ram("apply",3)
    ram("apply",0)
    run("preflight",1)
    run("activate",1,"skip")
    run("stage",3,"drift")
    run("stage",4)
    run("stage",4)
    run("activate",5)
    run("activate",5)
    run("rollback",6)
    run("rollback",6)
    assert json.loads((root/"cr").read_text())["spec"]==cr["spec"]
    ram("revoke",3)
    ram("revoke",0)
