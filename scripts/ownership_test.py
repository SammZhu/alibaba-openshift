"""Run production Ansible guards and the actual teardown plan with strict fake clients."""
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
from ecs_ownership import verify_pages

binding = dict(namespace="default", uid="infra", pools={"caworkers-a": "pool"}, workers={"worker": "i-123"})
stack = dict(stack="cluster", mirror="mirror", vpc="vpc-a", endpoint="api", region="test", platform="public", name="demo")
state = dict(cluster_stack_id="cluster", mirror_stack_id="mirror", mirror_vpc_id="vpc-a", api_lb_endpoint="api",
             ownership=dict(cluster_id="target", stack=stack, capa=binding))


def run(case):
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        for sub in ("playbooks", "tasks", "templates", "vars"):
            shutil.copytree(root / "ansible" / sub, work / sub)
        shutil.copy(root / "ansible/inventory.yml", work)
        for exe in ("oc", "aliyun", "cloudcli"):
            path = work / exe
            path.write_text("#!" + sys.executable + "\n" + (root / "scripts/fixtures/ownership_client.py").read_text())
            path.chmod(0o700)
        config = work / "ansible.cfg"
        config.write_text("[defaults]\nretry_files_enabled=False\n")
        env = dict(os.environ, PATH=td+os.pathsep+os.environ["PATH"], OWNERSHIP_CASE=case, ANSIBLE_CONFIG=str(config),
                   ANSIBLE_LOCAL_TEMP=td+"/local", ANSIBLE_REMOTE_TEMP=td+"/remote")
        opts = dict(output_dir="/fake", region="test", cluster_name="demo", aliyun_profile="test",
                    teardown_target="cluster", teardown_plan_only=True)
        data = json.loads(json.dumps(state))
        if case == "mirror":
            data.update(ownership={}, cluster_stack_id="")
            opts.update(teardown_target="mirror")
        if case in ("offline", "offline-conflict", "denied", "reachable"):
            opts.update(teardown_offline_cluster="target")
        if case == "unregistered":
            del data["ownership"]
        if case == "apsara":
            opts.update(cloud_platform="apsara", cloud_cli="cloudcli")
            data["ownership"]["stack"]["platform"] = "apsara"
        tasks = []
        play = "99-teardown.yml"
        if case.startswith("health-"):
            play = "platform-diagnostics.yml"
            opts["teardown_plan_only"] = False
            opts["csi_nas_enabled"] = case != "health-nas"
        elif case in ("health", "degraded", "diagnostics", "audit", "audit-mismatch", "preview", "foreign"):
            play = "platform-" + {"degraded":"health", "preview":"teardown-plan", "audit":"resource-audit",
                                  "audit-mismatch":"resource-audit", "foreign":"resource-audit"}.get(case, case) + ".yml"
            opts["teardown_plan_only"] = False
        if case in ("online", "offline", "offline-conflict", "apsara"):
            tasks = ["load_state", "ownership/plan", "ownership/release"]
        if case in ("lifecycle", "hidden"):
            tasks = ["load_state", "ownership/install", "load_state", "ownership/phase12"]
            if case == "lifecycle":
                opts.update(_own_ns="default")
        if case == "enroll":
            del data["ownership"]
            opts.update(ownership_confirm_cluster="target", ownership_namespace="default")
            play = "platform-ownership.yml"
        if case.startswith("smoke"):
            tasks = ["ownership/smoke"]
            opts.update(_smoke_oc=["oc", "--kubeconfig", "/fake/auth/kubeconfig"],
                        _smoke_case="terminated" if case == "smoke-terminated" else "disappeared", smoke_region="test", smoke_cp_host="api",
                        smoke_image="m-test", smoke_zone="zone", smoke_vsw="vsw", smoke_sg="sg",
                        smoke_ram_role="role", smoke_vpc="vpc-a")
        if tasks:
            play = "fixture.yml"
            def include(t, **variables):
                return {"ansible.builtin.include_tasks": "../tasks/"+t+".yml", "vars": variables}
            plays = [dict(hosts="local", gather_facts=False, tasks=[include(t) for t in tasks])]
            if case == "lifecycle":
                plays[0]["tasks"].append({"ansible.builtin.add_host": dict(name="jumphost", ansible_connection="local")})
                plays.extend([dict(hosts="jumphost", gather_facts=False, tasks=[
                    include("ownership/expanded", ns="default", md_vpc="vpc-a", md_cp_host="api", md_recorded=binding["pools"],
                            md_worker_zones=[dict(key="a")], md_replicas_per_zone=1, _extra_replicas=0)]),
                    dict(hosts="local", gather_facts=False, tasks=[include("ownership/record", _own_mode="phase12")])])
            (work / "playbooks" / play).write_text(yaml.safe_dump(plays))
        saved = work / "state.yml"
        saved.write_text(yaml.safe_dump(data))
        result = subprocess.run(["ansible-playbook", "-i", "inventory.yml", "playbooks/"+play, "-e", json.dumps(opts)],
                                cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=160)
        assert "DO_NOT_EXPORT" not in result.stdout
        if case == "diagnostics" or case.startswith("health-"):
            report, = work.glob("platform-health-*.json")
            assert report.stat().st_mode & 0o777 == 0o600
            parsed = json.loads(report.read_text())
            assert set(parsed) == {"core", "capa", "operator", "healthy", "csi", "utc", "ccm", "workers",
                                   "disk", "nas", "capa_digest", "operator_digest", "ccm_digest", "ecs_ownership",
                                   "stuck_deletions", "pending_claims", "stale_attachments"}
            if case.startswith("health-"):
                assert not parsed[case.split("-")[1]], parsed
            if case == "health-workers":
                assert parsed["pending_claims"] == parsed["stale_attachments"] == parsed["stuck_deletions"] == 1, parsed
            assert not parsed["healthy"] and "DO_NOT_EXPORT" not in report.read_text()
        successes = {"health": [], "audit": [], "preview": [], "diagnostics": [], "lifecycle": [], "mirror": [], "plan": [], "enroll": [], "online": ["scale"], "apsara": ["scale"], "offline": ["release"],
                     "smoke-disappeared": ["namespace", "release", "cleanup"],
                     "smoke-terminated": ["namespace", "delete-machine", "cleanup"]}
        if case.startswith("health-"):
            successes[case] = []
        log = work / "events"
        events = log.read_text().splitlines() if log.exists() else []
        assert (result.returncode == 0) == (case in successes), (case, result.stdout[-2300:])
        if case not in successes:
            expected = {"oidc-active": "Block teardown until OIDC consumers", "degraded": "Require current rollouts", "audit-mismatch": "Read each disk or snapshot", "wrong": "Match the installed cluster", "denied": "Validate explicit recovery",
                        "outage": "Match the installed cluster", "reachable": "Validate explicit recovery",
                        "unregistered": "Match the installed cluster", "hidden": "Refuse an untracked cluster",
                        "replaced": "Refuse drift", "smoke-conflict": "Require consistent double lookup"}
            assert expected.get(case, "Require exact UID, region") in result.stdout, (case, result.stdout[-1200:])
        assert events == successes.get(case, ["namespace"] if case.startswith("smoke") else []), (case, events)
        assert yaml.safe_load(saved.read_text()) == (state if case == "enroll" else data)
        print(case, "OK", flush=True)


def pagination():
    rows = []
    workers = {}
    for n in range(101):
        mid = "m"+str(n)
        workers[mid] = "i-"+str(n)
        tags = {"machine-uid": mid, "cluster-uid": "infra", "namespace": "default"}
        rows.append(dict(InstanceId=workers[mid], RegionId="test", VpcAttributes=dict(VpcId="vpc-a"),
                         Tags=dict(Tag=[dict(TagKey="k8s.io/cluster-api-"+k, TagValue=v) for k, v in tags.items()])))
    record = dict(binding, workers=workers)
    pages = [dict(TotalCount=101, Instances=dict(Instance=part)) for part in [rows[:100], rows[100:]]]
    assert len(verify_pages(pages, record, "test", "vpc-a")) == 101
    for invalid in [pages[:1], [pages[0], dict(TotalCount=101, Instances=dict(Instance=rows[:1]))]]:
        try:
            verify_pages(invalid, record, "test", "vpc-a")
        except ValueError:
            continue
        raise AssertionError("invalid pages accepted")


pagination()
for scenario in sys.argv[1:] or ["health-ecs_ownership", "health-workers", "health-capa_digest", "health-disk", "health-nas", "health-ccm",
                                  "health", "degraded", "diagnostics", "audit", "audit-mismatch", "preview", "foreign",
                                  "lifecycle", "hidden", "oidc-active", "plan", "mirror", "wrong", "denied", "outage", "reachable", "unregistered", "vpc",
                                  "bad-tag", "truncated", "replaced", "enroll", "online", "apsara", "offline",
                                  "offline-conflict", "smoke-disappeared", "smoke-terminated", "smoke-conflict"]:
    run(scenario)
