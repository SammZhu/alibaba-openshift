"""Isolated Phase 09/11 and Phase 12 Worker boundary, render and mutation helpers."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "playbooks/filter_plugins"))
from capa_identity import MARK, MOUNT, VOLUME, MANAGER, worker_ready
from p2_identity import render
from ansible.errors import AnsibleFilterError

FAKE = r'''
import json, sys
import os
os.chdir(os.path.dirname(__file__))
from pathlib import Path
a = sys.argv[1:]
with open("calls", "a") as out:
    print(a, file=out)
if "GetCallerIdentity" in a or "GetRole" in a:
    assert a[-2:] == ["--profile", "operator"]
    print(Path(a[1]).read_text())
elif "get" in a:
    for key in ("deployment/capa-controller-manager", "alibabacloudcluster/caworkers",
                "alibabacloudmachinetemplate/caworkers-worker", "clusterversion"):
        if key in a:
            print(Path(key.split("/")[0]).read_text())
            break
    else:
        assert "retired" in a
elif "patch" in a:
    patch = json.load(sys.stdin)
    assert patch[0] == dict(op="test",path="/metadata/uid",value="pool")
    assert patch[1]["op"]=="test" and patch[1]["value"]==int(Path("count").read_text())
    assert patch[2]["op"]=="replace"
    Path("count").write_text(str(patch[2]["value"]))
elif "delete" in a:
    assert json.load(sys.stdin)["preconditions"] == {"uid":"old"}
else:
    sys.exit("PRIVATE_SENTINEL")
'''

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root/"ansible.cfg").write_text("[defaults]\n")
    for folder in ("tasks", "playbooks", "vars"):
        shutil.copytree(ROOT / folder, root / folder)
    for name in ("oc", "aliyun"):
        (root/name).write_text("#!"+sys.executable+"\n"+FAKE)
        (root/name).chmod(0o700)
    (root/"hosts").write_text("local ansible_connection=local ansible_python_interpreter="+sys.executable+"\n")
    cfg = yaml.safe_load((ROOT/"oidc-p2.example.yml").read_text())
    cfg.update(yaml.safe_load((ROOT/"oidc-capa-08.example.yml").read_text()))
    profile = cfg["p2_components"]["capa"]
    profile["post_boot_metadata"] = True
    cid, region = cfg["oidc_cluster_id"], cfg["p2_region"]
    stack = dict(stack="s", mirror="m", region=region, platform="public", vpc=profile["vpc_id"],
                 endpoint="api.test", name="demo")
    reg = dict(stack=stack, cluster_id=cid, capa=dict(uid=profile["cluster_uid"], namespace="capa-workers", pools={}))
    cfg.update(aliyun_profile="operator", oidc_host="issuer.test", cloud_platform="public", region=region, output_dir=tmp, cluster_name="demo",
               cluster_stack_id="s", mirror_stack_id="m", mirror_vpc_id=stack["vpc"], api_lb_endpoint="api.test",
               capa_worker_identity="oidc", worker_instance_type="ecs.g7.large")
    target = render(cfg["p2_components"], cfg["oidc_account"], cid, "issuer.test", region, cfg["oidc_sts_endpoint"])[0]
    image = "quay.io/samzhu/openshift-capi-alicloud@"+cfg["capa_oidc_digest"]
    env = dict(target["env"], ALIBABA_CLOUD_STS_ENDPOINT=cfg["oidc_sts_endpoint"])
    manager = dict(name="manager", image=image, command=["/manager"], volumeMounts=[dict(name="cert"), MOUNT],
                   env=[dict(name=k, value=v) for k, v in sorted(env.items())])
    pod = dict(containers=[manager], serviceAccountName=MANAGER,
               volumes=[dict(name="cert", secret=dict(secretName="capa-webhook-server-cert")), VOLUME])
    dep = dict(metadata=dict(name=MANAGER, namespace="capa-system", generation=1,
                             annotations={MARK:"implicit-"+"a"*64, "private":"PRIVATE_SENTINEL"}),
               spec=dict(replicas=1, template=dict(spec=pod)),
               status=dict(observedGeneration=1, replicas=1, availableReplicas=1, readyReplicas=1, updatedReplicas=1))
    for change in (dict(image="tag"), dict(envFrom=[{}]), dict(env=[]), dict(args=["--worker-namespace=default"])):
        bad = deepcopy(dep)
        bad["spec"]["template"]["spec"]["containers"][0].update(change)
        try:
            worker_ready(bad, target, image, "capa-workers")
        except AnsibleFilterError:
            continue
        raise AssertionError("unsafe controller accepted")

    def write(key, data):
        (root/key).write_text(json.dumps(data))

    write("GetCallerIdentity", dict(AccountId=cfg["oidc_account"]))
    trust = dict(Version="1", Statement=[dict(Effect="Allow", Action="sts:AssumeRole",
                                               Principal=dict(Service=["ecs.aliyuncs.com"]))])
    write("GetRole", dict(Role=dict(Arn="acs:ram::"+cfg["oidc_account"]+":role/dedicated-node",
                                     RoleId="123", AssumeRolePolicyDocument=trust)))
    write("state.yml", dict(ownership=reg))
    write("clusterversion", dict(spec=dict(clusterID=cid)))
    write("deployment", dep)
    write("alibabacloudcluster", dict(metadata=dict(uid=reg["capa"]["uid"]), spec=dict(region=region, vpcID=stack["vpc"])))
    (root/"alibabacloudmachinetemplate").touch()
    (root/"count").write_text("1")

    def run(book, ok=True, **overrides):
        write("input", dict(cfg, **overrides))
        result = subprocess.run(["ansible-playbook", "-i", "hosts", "playbooks/"+book+".yml", "-e", "@input"],
                                cwd=root, env=dict(os.environ, PATH=tmp+":"+os.environ["PATH"], HOME=tmp,
                                                  ANSIBLE_CONFIG=tmp+"/ansible.cfg", ANSIBLE_NOCOLOR="1"),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=100)
        assert "PRIVATE_SENTINEL" not in result.stdout
        assert (result.returncode == 0) == ok, result.stdout[-1200:]
        return result.stdout

    smoke = "09-capa-smoke"
    assert "OIDC binding checked only" in run(smoke)
    assert all("'get'" in line and "secret" not in line for line in (root/"calls").read_text().splitlines())
    run(smoke, False, capa_worker_identity="legacy")
    assert "Phase 11 is retired" in run("11-capa-routeb-join", False)
    source = yaml.safe_load((root/"playbooks/12-capa-machinedeployment.yml").read_text())
    gate = next(t for t in source[1]["pre_tasks"] if "worker_binding" in str(t))
    template = next(t for t in source[1]["tasks"] if "ansible.builtin.template" in t)
    template["ansible.builtin.template"].update(src=str(ROOT.parent/"custom_manifests/capa-worker-machinedeployment.yaml"),
                                                dest=tmp+"/rendered")
    binding = next(t for t in source[1]["tasks"] if t.get("name", "").startswith("Bind render inputs"))
    role = next(t["ansible.builtin.add_host"]["md_ram_role"] for t in source[0]["tasks"] if "ansible.builtin.add_host" in t)
    settings = dict(_own_stack=stack, pipeline_state=dict(ownership=reg), ns="capa-workers", md_region=region,
                    md_recorded={}, md_vpc=stack["vpc"], md_instance_type="{{ worker_instance_type }}", md_boot_image="image",
                    md_sg="sg", md_ram_role=role, md_cp_host="api.test", _k8s_version="v1.33.0",
                    md_worker_zones=[dict(zone="a", key="a", vsw="vsw")], md_replicas_per_zone=1,
                    _md_args=["oc"], _reg_md="md", _reg_id="pool", _md_uid="pool", _reg_uid="old",
                    _reg_oc=["oc"], _reg_path="/test", _reg_get=["oc","get","retired"], _reg_attempts=1, _reg_delay=0)
    tasks = [{"set_fact": dict(_own_stack=stack, pipeline_state=dict(ownership=reg))}, gate, binding, template]
    for before, after in ((1,2),(2,1)):
        tasks.append({"include_tasks":"../tasks/regression/scale.yml", "vars":dict(_from=before,_to=after)})
    tasks.append({"include_tasks":"../tasks/regression/cleanup.yml"})
    write("playbooks/test.yml", [dict(hosts="local", gather_facts=False, vars_files=["../vars/images.yml"],
                                       vars=settings, tasks=tasks)])
    run("test")
    assert (root/"count").read_text()=="1"
    rendered = (root/"rendered").read_text()
    assert "ramRoleName:" not in rendered and "PRIVATE_SENTINEL" not in rendered
    machine = next(x for x in yaml.safe_load_all(rendered) if x and x["kind"]=="AlibabaCloudMachineTemplate")
    write("alibabacloudmachinetemplate", machine)
    run("test")
    run("test", False, ram_role="unexpected")
    run("test", False, worker_instance_type="ecs.g7.8xlarge")
    run("test", False, p2_components=dict(capa=dict(profile, post_boot_metadata=False)))
    machine["spec"]["template"]["spec"]["ramRoleName"]="unexpected"
    write("alibabacloudmachinetemplate", machine)
    run("test", False)
    machine["spec"]["template"]["spec"]["ramRoleName"]="dedicated-node"
    write("alibabacloudmachinetemplate", machine)
    approved = dict(profile, worker_role="dedicated-node", worker_role_id="123")
    run("test", p2_components=dict(capa=approved))
    assert "ramRoleName: dedicated-node" in (root/"rendered").read_text()
    run("test", False, p2_components=dict(capa=dict(approved, worker_role_id="124")))
    write("GetCallerIdentity", dict(AccountId="9999999999999999"))
    run("test", False, p2_components=dict(capa=approved))
    dep["metadata"]["annotations"]={}
    pod["volumes"].pop()
    manager.pop("env")
    manager["envFrom"]=[dict(secretRef=dict(name="alibaba-creds"))]
    write("deployment",dep)
    run("test", False)
    del cfg["capa_worker_identity"]
    del cfg["p2_components"]
    run("test", mirror_node_ram_role="original")
    assert "ramRoleName: original" in (root/"rendered").read_text()
    helper = ROOT.parent/"scripts/apsara/suggest_instance_types.py"
    output = subprocess.check_output([sys.executable, str(helper), "--region", region, "--zone", "a",
                                      "--like", "ecs.g7.large", "--cloud-cli", str(root/"aliyun"),
                                      "--profile", "operator"], text=True)
    assert "PRIVATE_SENTINEL" not in output and "'--profile', 'operator'" in (root/"calls").read_text().splitlines()[-1]
    print("PASS Worker binding, smoke, retirement, rendering, scale and UID cleanup")
