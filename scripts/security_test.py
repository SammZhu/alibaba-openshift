"""Run the real Ansible entry points with no cloud, cluster or credentials."""
from pathlib import Path
import sys
import time
import json
import os
import base64
import shutil
import subprocess
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ansible/playbooks/filter_plugins"))
import platform_security as sec
import worker_client as wc

assert sec.fixed("4.20.50") and sec.fixed("4.20.101")
assert not any(map(sec.fixed, ("4.20.49","4.20.22","4.21.50","4.20.50-rc","4.20")))
cv = dict(status=dict(desired=dict(version="4.20.50"), history=[dict(state="Partial",version="4.20.50")]))
assert not sec.completed(cv)
config = dict(metadata=dict(name="cluster"),spec=dict(features=dict(roleAggregation=dict(disable=True,enableAPIs=[{}]))))
data = {k: [] for k in sec.KEYS}
data["cr"] = [dict(metadata=dict(name="edit"),rules=[dict(apiGroups=["csi.alibabacloud.com"], resources=["alibabacloudcsidrivers"], verbs=["patch"])])]
binding = dict(metadata=dict(namespace="tenant"),roleRef=dict(kind="ClusterRole",name="edit"),subjects=[dict(name="private-user")])
data["rb"] = [binding]


def audit():
    return sec.audit(cv, config, [dict(item=dict(key=k),stdout=json.dumps(dict(items=v))) for k,v in data.items()], "capa-workers")


assert "csi_write_grants" not in audit()["counts"]
data["crb"] = [binding]
assert audit()["counts"]["csi_write_grants"] == 1
assert "aggregation_exceptions" in audit()["findings"] and "bound_user_role_writes" in audit()["findings"]
try:
    sec.items(dict(items=[],metadata={"continue":"more"}))
    raise AssertionError()
except ValueError:
    pass
# Effective grants can come from another namespace and SA groups.
data["crb"] = []
data["cr"][0]["rules"] = [dict(apiGroups=[""], resources=["serviceaccounts/token"],
                               verbs=["create"], resourceNames=["another-account"])]
for subject in (dict(kind="ServiceAccount", namespace="capa-system", name="caworkers-client"),
                dict(kind="User", name=wc.ACCOUNT),
                dict(kind="Group", name="system:serviceaccounts:capa-system"),
                dict(kind="Group", name="system:authenticated")):
    binding["subjects"] = [subject]
    assert audit()["findings"]["worker_client_extra_grants"] == 1
binding["subjects"] = [dict(kind="ServiceAccount", namespace="other", name="caworkers-client")]
assert "worker_client_extra_grants" not in audit()["findings"]


def reject(fn, *args):
    try:
        fn(*args)
    except (ValueError, KeyError):
        return
    raise AssertionError(fn)


for book in ("12-capa-machinedeployment", "11-capa-routeb-join"):
    source = (ROOT / f"ansible/playbooks/{book}.yml").read_text()
    assert "/tmp/worker.ign" not in source and "--from-file=value=/root/kubeconfig" not in source
suite = sys.argv[1] if len(sys.argv) > 1 else "all"
assert suite in ("all", "baseline", "renewal")
with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)/"installer"/"ansible"
    work.mkdir(parents=True)
    for name in ("oc", "cloudcli"):
        cli = work / name
        cli.write_text("#!"+sys.executable+"\n"+(ROOT / "scripts/fixtures/security_client.py").read_text())
        cli.chmod(0o700)
    for name in ("playbooks", "tasks", "vars"):
        shutil.copytree(ROOT / "ansible" / name, work / name)
    (work / "inventory.yml").write_text("all:\n  hosts:\n    local:\n      ansible_connection: local\n")
    (work / "ansible.cfg").write_text("[defaults]\nretry_files_enabled=False\n")
    state = dict(cluster_stack_id="s",mirror_stack_id="m",mirror_vpc_id="b",mirror_vpc_cidr="10.1.0.0/16",api_lb_endpoint="api",
                 ownership=dict(cluster_id="id",capa={},stack=dict(stack="s",mirror="m",platform="public",vpc="b",endpoint="api",region="test",name="demo")))
    saved = work / "state.yml"
    saved.write_text(yaml.safe_dump(state))
    token = Path(temp) / "token"
    opts = dict(openshift_version="4.20.50",output_dir="/fake",region="test",cluster_name="demo",cloud_platform="public",aliyun_profile="test",
                worker_token_file=str(token),cloud_cli="cloudcli",_cs_stack_id="m",apsara_peer_operator_vpc_id="a",mirror_sg_id="sg")
    events = work / "events"

    def run(book, case="ok", success=True, **extra):
        events.write_text("")
        env = dict(os.environ, PATH=str(work)+os.pathsep+os.environ["PATH"],SCENARIO=case,ANSIBLE_CONFIG=str(work/"ansible.cfg"),
                   ANSIBLE_LOCAL_TEMP=temp+"/local",ANSIBLE_REMOTE_TEMP=temp+"/remote")
        result = subprocess.run(["ansible-playbook","-i","inventory.yml","playbooks/"+book+".yml","-e",json.dumps(opts | extra)],
                                cwd=work,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=150)
        assert "SENSITIVE" not in result.stdout and "SENSITIVE" not in events.read_text()
        assert (result.returncode==0)==success, (case,result.stdout[-1800:])
        print(book, case, "OK", flush=True)
        return events.read_text()

    if suite != "renewal":
        assert not run("11-capa-routeb-join","blocked",False)
        for case in ("ok","unsafe","wrong","forbidden"):
            log = run("platform-security-audit",case,case=="ok")
            assert log and all(" get " in line and "secret" not in line for line in log.splitlines())
        run("platform-security-audit","unsafe",security_report_only=True)
        report = work/"security-audit.json"
        assert report.stat().st_mode & 0o777 == 0o600 and not json.loads(report.read_text())["passed"]
        assert "private-user" not in json.dumps(audit())
        assert yaml.safe_load(saved.read_text()) == state

    def play(name, tasks):
        (work / "playbooks" / (name+".yml")).write_text(yaml.safe_dump([dict(hosts="local",gather_facts=False,
            tasks=[{"ansible.builtin.include_tasks":"../tasks/"+t+".yml"} if isinstance(t,str) else t for t in ["load_state"]+tasks])]))

    timer = "platform-worker-timer"
    assert not run(timer, worker_confirm_cluster="id", worker_confirm_secret="secret-uid")
    assert not run(timer, success=False, worker_confirm_cluster="id", worker_confirm_secret="uid -e extra=value")
    assert not run(timer, success=False, worker_confirm_cluster="id", worker_confirm_secret="uid", worker_timer_path="/bin:.:/tmp")
    play("worker",["worker_access"])
    with tempfile.TemporaryDirectory() as outside:
        src = ROOT / "custom_manifests/worker-client-rbac.yaml"
        (work.parent / "custom_manifests").mkdir()
        shutil.copy(src, work.parent/"custom_manifests")
        new = Path(outside)/"worker"
        args = dict(worker_confirm_cluster="id",worker_client_action="create",worker_token_file=str(new))
        run("platform-worker-client",**args)
        shutil.copy(new, token)
        assert new.read_text().endswith(".SENSITIVE") and new.stat().st_mode & 0o777 == 0o600
        if suite != "renewal":
            args["worker_token_file"] = str(Path(outside)/"second")
            assert "create -f" not in run("platform-worker-client","occupied",False,**args)
    if suite != "renewal":
        for case in ("admin","occupied","unsafe"):
            log = run("worker",case,False)
            assert "create -f" not in log and "replace -f" not in log
    assert run("worker").count("create -f") == 3
    if suite != "renewal":
        assert "replace -f" not in run("worker")
    if suite != "baseline":
        key = work/"caworkers-kubeconfig"
        initial = key.read_text()
        state["ownership"]["capa"] = dict(namespace="capa-workers", uid="infra")
        saved.write_text(yaml.safe_dump(state))
        client = "platform-worker-client"
        renew = dict(worker_confirm_cluster="id", worker_confirm_secret="id", worker_client_action="renew")
        status = work / "worker-client-status.json"

        def change_expiry(seconds):
            obj = json.loads(initial)
            config = json.loads(base64.b64decode(obj["data"]["value"]))
            user = config["users"][0]["user"]
            payload = json.loads(base64.urlsafe_b64decode(user["token"].split(".")[1]+"=="))
            end = int(time.time()) + seconds
            payload.update(iat=end-3600, exp=end)
            user["token"] = "offline." + base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=") + ".SENSITIVE"
            obj["data"]["value"] = base64.b64encode(json.dumps(config).encode()).decode()
            key.write_text(json.dumps(obj))
            return user["token"]

        source = token.read_text()
        exp = wc.claims(source, "sa")
        for seconds, expected in [(1801,"healthy"), (1800,"warning"), (901,"warning"), (900,"due"), (0,"expired")]:
            assert wc.lifetime(source, "sa", 1800, 900, exp-seconds)["state"] == expected
        reject(wc.lifetime, source, "wrong", 1800, 900)
        reject(wc.lifetime, source, "sa", 900, 900)
        reject(wc.lifetime, "legacy", "sa", 1800, 900)
        reject(wc.issued, {"status": {"token":source,"expirationTimestamp":"2000-01-01T00:00:00Z"}}, "sa", 1800, 900)
        obj = json.loads(initial)
        cfg = json.loads(base64.b64decode(obj["data"]["value"]))
        api = cfg["clusters"][0]["cluster"]
        reject(wc.current, obj, "capa-workers", "other", api)
        reject(wc.current, obj, "capa-workers", "id", dict(api, server="https://wrong"))
        cfg["users"][0]["user"]["exec"] = {"command":"unsafe"}
        obj["data"]["value"] = base64.b64encode(json.dumps(cfg).encode()).decode()
        reject(wc.current, obj, "capa-workers", "id", api)
        assert "create token" not in run(client,**renew)
        assert json.loads(status.read_text())["state"] == "healthy"
        change_expiry(1500)
        assert "create token" not in run(client,success=False,**renew)
        assert json.loads(status.read_text())["state"] == "warning"
        change_expiry(780)
        old = key.read_text()
        for case in ("foreign","escalated","indeterminate","short","conflict"):
            log = run(client,case,False,**renew)
            assert ("create token" in log) == (case in ("short","conflict"))
            assert ("replace -f" in log) == (case == "conflict")
            assert json.loads(status.read_text())["state"] == "failed" and key.read_text() == old
        assert "create token" not in run(client,success=False,**(renew | dict(worker_confirm_secret="other")))
        log = run(client,**renew)
        assert log.count("replace -f") == 1 and log.count("create token") == 1
        assert "get secret caworkers-bootstrap" not in log and "worker-user-data" not in log
        assert status.stat().st_mode & 0o777 == 0o600 and "SENSITIVE" not in status.read_text()
        assert json.loads(status.read_text())["updated"] and key.read_text() != old
        assert "create token" not in run(client) and yaml.safe_load(saved.read_text()) == state
        play("rerun",["security_target","worker_policy","worker_endpoint","worker_credentials"])
        params = dict(_worker_ns="capa-workers",_worker_sa_uid="sa",_w_id="id",_w_oc=["oc","--kubeconfig","/fake/auth/kubeconfig"])
        assert "replace -f" not in run("rerun",**params)
        change_expiry(-60)
        assert "create token" not in run(client,success=False,**renew)
        assert json.loads(status.read_text())["state"] == "expired"
        with tempfile.TemporaryDirectory() as outside:
            rotated = Path(outside)/"rotated"
            rotate = run(client,**(renew | dict(worker_client_action="rotate",worker_token_file=str(rotated))))
            assert rotate.count("replace -f") == 1
            config = json.loads(base64.b64decode(json.loads(key.read_text())["data"]["value"]))
            assert config["users"][0]["user"] == dict(token=rotated.read_text())
    if suite != "renewal":
        opts.update(cloud_platform="apsara")
        play("peer",["apsara_peer_vpc"])
        play("delete",[{"ansible.builtin.set_fact":{"_td_peer":"{{ pipeline_state.mirror_peer_receipt }}"}}, "apsara_unpeer_vpc"])
        run("peer")
        receipt = saved.read_text()
        assert "Create" not in run("peer")
        for case in ("partial","foreign","hop","denied"):
            log = run("delete",case,False)
            assert "DeleteRouterInterface" not in log and ("DeleteRouteEntry" not in log or case=="denied")
            if case == "denied":
                assert log.count("DeleteRouteEntry") == 1
            assert saved.read_text() == receipt
        saved.write_text(yaml.safe_dump(state))
        assert "Create" not in run("peer","unowned",False)
        saved.write_text(receipt)
        log = run("delete")
        assert log.count("DeleteRouteEntry") == log.count("DeleteRouterInterface") == 2
