"""Exercise the real OADP entry, Phase 08 gates and writer with an isolated inventory."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import yaml

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "ansible/playbooks/filter_plugins"))
import platform_security as sec

for name in ("04-csi-subscription", "05-oadp-subscription"):
    docs = list(yaml.safe_load_all((root / f"custom_manifests/{name}.yaml").read_text()))
    assert docs[-1]["spec"]["installPlanApproval"] == "Manual"
objects = {k: [] for k in sec.KEYS}
objects["cr"] = [dict(metadata=dict(name="view"),rules=[dict(apiGroups=["csi.alibabacloud.com"],
                resources=["alibabacloudcsidrivers/status"],verbs=["patch"])])]
objects["crd"] = [dict(metadata=dict(name=sec.CSI), spec=dict(scope="Namespaced"))]
objects["sub"] = [dict(spec=dict(name="redhat-oadp-operator"))]
objects["plans"] = [dict(status=dict(phase="Failed"))]
cv = dict(status=dict(desired=dict(version="4.20.50"), history=[dict(version="4.20.50", state="Completed")]))
result = sec.audit(cv, {}, [dict(item=dict(key=k), stdout=json.dumps(dict(items=v))) for k,v in objects.items()], "capa-workers")
assert result["counts"]["automatic_platform_subscriptions"] == result["counts"]["failed_install_plans"] == 1
assert result["findings"]["unexpected_platform_scope"] == result["findings"]["aggregated_or_effective_writes"] == 1
with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp) / "ansible"
    work.mkdir()
    for d in ("playbooks", "tasks"):
        shutil.copytree(root / "ansible" / d, work / d)
    shutil.copytree(root / "custom_manifests", work.parent / "custom_manifests")
    shutil.copy(root / "scripts/fixtures/olm_client.py", work / "oc")
    oc = work / "oc"
    oc.write_text("#!" + sys.executable + "\n" + oc.read_text())
    oc.chmod(0o700)
    (work/"inventory.yml").write_text("all:\n  hosts:\n    local:\n      ansible_connection: local\n")
    (work/"ansible.cfg").write_text("[defaults]\nretry_files_enabled=False\n")
    (work/"state.yml").write_text(yaml.safe_dump(dict(cluster_stack_id="s",mirror_stack_id="m",mirror_vpc_id="b",
        api_lb_endpoint="api", ownership=dict(cluster_id="id",capa={},stack=dict(stack="s",mirror="m",
        platform="apsara",vpc="b",endpoint="api",region="test",name="demo")))))
    args = dict(openshift_version="4.20.50",output_dir="/fake",cluster_name="demo",region="test",cloud_platform="apsara",
                oadp_enabled=True,oadp_channel="stable-test",oadp_confirm_cluster="id",deploy_repo=tmp,kubeconfig_file="/root/kubeconfig",
                oadp_oss_access_key_id="SENSITIVE",oadp_oss_access_key_secret="SENSITIVE",oadp_region="test",
                oadp_oss_bucket="backup",oadp_backup_prefix="test")
    for book, includes in (("pre",["phase08_olm"]), ("writer",["security_target","oadp_backup"])):
        (work / "playbooks" / (book+".yml")).write_text(yaml.safe_dump([dict(hosts="local",gather_facts=False,
            tasks=[{"ansible.builtin.include_tasks":"../tasks/"+t+".yml"} for t in includes])]))
    def run(book, case, success, **extra):
        events = work/"calls"
        events.write_text("")
        env = dict(os.environ,PATH=str(work)+os.pathsep+os.environ["PATH"],SCENARIO=case,
                   ANSIBLE_CONFIG=str(work/"ansible.cfg"),ANSIBLE_LOCAL_TEMP=tmp+"/local",ANSIBLE_REMOTE_TEMP=tmp+"/remote")
        (work/"test-vars.yml").write_text(yaml.safe_dump(args | extra))
        result = subprocess.run(["ansible-playbook","-i","inventory.yml","playbooks/"+book+".yml","-e","@test-vars.yml"],
            cwd=work, env=env, stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=120)
        assert "SENSITIVE" not in result.stdout
        assert (result.returncode==0)==success, result.stdout[-1800:]
        log = events.read_text()
        assert "patch" not in log and " get secret" not in log
        if not success or book not in ("platform-oadp", "writer"):
            assert "create -f" not in log and "apply -f" not in log
        print(book,case,"OK",flush=True)
        return log

    assert run("platform-oadp","missing",True,oadp_action="prepare").count("create -f") == 3
    assert "create -f" not in run("platform-oadp","ready",True,oadp_action="prepare")
    assert "create -f" not in run("platform-oadp","ready",True)
    report = work / "security-audit.json"
    assert json.loads(report.read_text())["counts"]["pending_approval"] == 1
    run("platform-oadp","partial",False,security_report_only=True)
    assert json.loads(report.read_text())["findings"] == {"audit_incomplete":1}
    for case in ("global","automatic"):
        run("platform-oadp",case,False,oadp_action="prepare")
    run("pre","conflict",False,oadp_enabled=False)
    run("pre","conflict",True,oadp_enabled=False,csi_managed=False)
    run("pre","ready",True)
    for case in ("pending","replaced","failed","foreign","copied","unserved"):
        calls = run("writer",case,False)
        assert "get installplans." in calls
        if case in ("failed", "copied", "unserved"):
            assert "get clusterserviceversions." in calls
    run("writer","ready",False,oadp_oss_access_key_secret="")
    assert run("writer","ready",True).count("apply -f") == 2
