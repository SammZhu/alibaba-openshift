"""Offline checks for the P2 exit and Phase 99 workload gate."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from ansible.errors import AnsibleFilterError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"playbooks/filter_plugins"))
from p2_lifecycle import consumers, NAMES, CSI

assert len(NAMES) == len(set(NAMES)) == 7
for key in ["capa", "ccm"] + CSI:
    ns, sa = {"capa": ("capa-system", "capa-controller-manager"),
              "ccm": ("alibaba-cloud-controller-manager", "cloud-controller-manager")}.get(key, ("kube-system", key))
    pod = dict(serviceAccountName=sa, containers=[dict(name="test")], volumes=[
        dict(projected=dict(sources=[dict(serviceAccountToken=dict(audience="sts.aliyuncs.com"))]))])
    meta = dict(name="old", namespace=ns, deletionTimestamp="pending")
    item = dict(metadata=meta, spec=pod, kind="Pod")
    assert consumers(dict(items=[item]), {}) == [key]
    item.update(kind="DaemonSet" if key.endswith("-node") else "Deployment", spec=dict(template=dict(spec=pod)))
    assert consumers(dict(items=[item]), {}) == [key]
    pod.update(serviceAccountName="legacy", volumes=[])
    assert consumers(dict(items=[item]), {}) == []
    if key in ("capa", "ccm"):
        meta.update(name="capa-controller-manager" if key=="capa" else ns,
                    annotations={key+".openshift.io/oidc-transition": "staged"})
        assert consumers(dict(items=[item]), {}) == [key]
        assert consumers(dict(items=[item]), {"csi":dict(namespace="other",service_account="test")}) == []

for malformed in [{},dict(items=[],metadata={"continue":"page"})]:
    try:
        consumers(malformed,{})
    except AnsibleFilterError:
        continue
    raise AssertionError("partial inventory")
for phase in ("Prepare", "Active"):
    assert consumers(dict(items=[]),{},dict(spec=dict(auth=dict(oidc=dict(phase=phase))))) == sorted(CSI)

OC = r'''#!/usr/bin/env python3
import sys,os,json
assert "get" in sys.argv
mode=os.environ["FAULT"]
if "deployments.apps,daemonsets.apps,pods" in sys.argv:
    if mode=="denied":
        sys.exit("PRIVATE_SENTINEL")
    pod=dict(metadata=dict(name="old",namespace="capa-system"),kind="Pod",
             spec=dict(serviceAccountName="capa-controller-manager",containers=[dict(env=[
                 dict(name="ALIBABA_CLOUD_OIDC_TOKEN_FILE",value="PRIVATE_SENTINEL")])]))
    print(json.dumps(dict(items=[pod] if mode=="pod" else [])))
elif "alibabacloudcsidriver" in sys.argv:
    print(json.dumps(dict(spec=dict(auth=dict(oidc=dict(phase="Prepare"))))))
else:
    assert "crd/alibabacloudcsidrivers.csi.alibabacloud.com" in sys.argv
    if mode=="prepared":
        print("driver")
'''
with tempfile.TemporaryDirectory() as directory:
    root=Path(directory)
    shutil.copytree(ROOT/"playbooks/filter_plugins",root/"filter_plugins")
    shutil.copyfile(ROOT/"tasks/ownership/identity_exit.yml",root/"gate.yml")
    (root/"oc").write_text(OC)
    (root/"oc").chmod(0o700)
    (root/"test.yml").write_text("""---
- hosts: localhost
  gather_facts: false
  vars:
    _own_kc: /unused
  tasks:
    - ansible.builtin.include_tasks: gate.yml
""")
    for fault in ("legacy","pod","prepared","denied"):
        result=subprocess.run(["ansible-playbook","-i","localhost,ownership_target,","-c","local","test.yml"],
                              cwd=root,env=dict(PATH=directory+":"+os.environ["PATH"],HOME=directory,FAULT=fault),
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=150)
        assert "PRIVATE_SENTINEL" not in result.stdout
        assert (result.returncode==0)==(fault=="legacy"), result.stdout[-700:]
        if fault in ("pod","prepared"):
            assert "Outstanding components" in result.stdout
        print("99",fault,"passed",flush=True)
