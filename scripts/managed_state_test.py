"""Two installations, shared persistent storage, no cloud credentials or network."""
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ansible/playbooks/filter_plugins"))
import managed_state as ms
import worker_client as wc


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def install(parent, tenant, platform, cid):
    work = parent / tenant / "ansible"
    work.mkdir(parents=True)
    for name in ("playbooks", "tasks"):
        shutil.copytree(ROOT / "ansible" / name, work / name)
    manifest = ROOT / "custom_manifests/worker-client-rbac.yaml"
    (work.parent / "custom_manifests").mkdir()
    shutil.copy(manifest, work.parent / "custom_manifests")
    for obj in yaml.safe_load_all(manifest.read_text()):
        obj["metadata"]["uid"] = "sa"
        (work / obj["kind"]).write_text(json.dumps(obj))
    (work / "inventory.yml").write_text("all:\n  hosts:\n    local:\n      ansible_connection: local\n")
    (work / "ansible.cfg").write_text("[defaults]\nretry_files_enabled=False\n")
    cli = work / "oc"
    cli.write_text("#!" + sys.executable + "\n" + (ROOT / "scripts/fixtures/security_client.py").read_text())
    cli.chmod(0o700)
    kc = work.parent / "credential"
    kc.write_text("SENSITIVE-" + tenant)
    kc.chmod(0o600)
    stack = dict(stack="s", mirror="m", region="test", name="demo", endpoint="api", vpc="b", platform=platform)
    owner = dict(cluster_id=cid, stack=stack, capa=dict(namespace="capa-workers", uid="infra"))
    state = dict(ownership=owner, cluster_stack_id="s", mirror_stack_id="m",
                 api_lb_endpoint="api", mirror_vpc_id="b", unexpected="SENSITIVE")
    (work / "state.yml").write_text(yaml.safe_dump(state))
    target = dict(stack, tenant=tenant, account="account-"+tenant, cluster_id=cid,
                  namespace="capa-workers", infra_uid="infra", secret_uid="id",
                  generation="job-1", kubeconfig_sha256=digest(kc.read_text()))
    opts = dict(managed_root=str(parent / "store"), managed_target=target,
                worker_confirm_cluster=cid, worker_confirm_secret="id",
                managed_kubeconfig=str(kc), cloud_platform=platform,
                cluster_name="demo", region="test", openshift_version="4.20.50")
    assert "SENSITIVE" not in str(ms.snapshot(state, target))
    return work, opts


def run(job, action, success=True, case="ok", book="platform-managed", **extra):
    work, opts = job
    events = work / "events"
    events.write_text("")
    env = dict(os.environ, PATH=str(work)+os.pathsep+os.environ["PATH"],
               SCENARIO=case, OFFLINE_KC=opts["managed_kubeconfig"],
               AO_VAULT_SECRET="SENSITIVE-" + digest(work.parent.name),
               ANSIBLE_CONFIG=str(work / "ansible.cfg"),
               ANSIBLE_LOCAL_TEMP=str(work / "tmp"), ANSIBLE_REMOTE_TEMP=str(work / "remote"))
    args = opts | dict(managed_action=action) | extra if book == "platform-managed" else extra
    command = ["ansible-playbook", "-i", "inventory.yml", "playbooks/"+book+".yml", "-e", json.dumps(args)]
    if case == "interrupt":
        # A second real play must not steal the first job's lock or contact oc.
        with tempfile.TemporaryFile(mode="w+") as output:
            with subprocess.Popen(command, cwd=work, env=env, start_new_session=True, stdout=output, stderr=subprocess.STDOUT) as child:
                try:
                    for _ in range(600):
                        if (work / "paused").exists():
                            break
                        assert child.poll() is None
                        time.sleep(0.1)
                    assert (work / "paused").exists()
                    assert not run(job, "renew", False)
                    assert child.poll() is None
                finally:
                    if child.poll() is None:
                        os.killpg(child.pid, signal.SIGKILL)
                    child.wait()
            output.seek(0)
            assert "SENSITIVE" not in output.read()
        return
    result = subprocess.run(command, cwd=work, env=env, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=240)
    log = events.read_text()
    assert "SENSITIVE" not in result.stdout + log
    assert (result.returncode == 0) == success, (action, result.stdout[-1900:])
    print(work.parent.name, action, case, "OK", flush=True)
    return log


def due(work):
    annotations = {"alibaba-openshift.io/cluster-id": "id"}
    ns = dict(metadata=dict(annotations=annotations), status=dict(phase="Active"))
    (work / "capa-workers").write_text(json.dumps(ns))
    exp = int(time.time()) + 700
    payload = {"iat": exp-3600, "exp": exp, "sub": wc.ACCOUNT, "kubernetes.io": {
        "namespace": "capa-system", "serviceaccount": {"name": "caworkers-client", "uid": "sa"}}}
    token = "offline." + base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=") + ".SENSITIVE"
    config = wc.config(token, {"server": "https://api:6443", "certificate-authority-data": "Y2E="})
    meta = dict(annotations=annotations, uid="id", name="caworkers-kubeconfig", namespace="capa-workers",
                resourceVersion="1", labels={"cluster.x-k8s.io/cluster-name": "caworkers"})
    secret = dict(kind="Secret", metadata=meta, type="Opaque",
                  data=dict(value=base64.b64encode(json.dumps(config).encode()).decode()))
    (work / meta["name"]).write_text(json.dumps(secret))


with tempfile.TemporaryDirectory() as tmp:
    parent = Path(tmp).resolve()
    store = parent / "store"
    store.mkdir(mode=0o700)
    a = install(parent, "alice", "public", "id")
    b = install(parent, "bob", "apsara", "other")
    work, opts = a
    slot = store / digest("id")
    vault = slot / "state.vault"
    ack = dict(managed_scheduler_drained=True)
    assert not run(a, "handoff", False)
    for job in (a, b):
        assert not run(job, "handoff", **ack)
        assert not run(job, "verify")
        assert not run(job, "local", False, book="platform-worker-client", worker_client_action="renew")
    assert vault.read_text().startswith("$ANSIBLE_VAULT;") and "SENSITIVE" not in vault.read_text()
    assert vault.stat().st_mode & 0o777 == 0o600
    assert "get clusterversion" in run(a, "audit")
    assert (slot / "security-audit.json").is_file()
    assert not (work / "security-audit.json").exists()
    original = vault.read_bytes()
    other = store / digest("other") / vault.name
    vault.write_bytes(other.read_bytes())
    assert not run(a, "renew", False)
    vault.write_bytes(b'{"state":{}}')
    assert not run(a, "verify", False)
    vault.write_bytes(original)
    assert not run(a, "renew", False, managed_target=dict(opts["managed_target"], tenant="bob"))
    assert not run(a, "renew", False, managed_kubeconfig=b[1]["managed_kubeconfig"])
    lock = slot / "operation.lock"
    run(a, "inspect", case="interrupt")
    assert lock.is_dir()
    assert not run(a, "renew", False) and lock.is_dir()
    assert not run(b, "verify")
    lock.rmdir()
    assert not run(a, "verify")
    assert not run(a, "status", False)
    assert not run(a, "verify", False, managed_target=dict(opts["managed_target"], account="wrong-account"))
    wrong = run(a, "renew", False, "wrong")
    assert "get clusterversion" in wrong and "create token" not in wrong and "replace" not in wrong
    assert not lock.exists()
    assert not run(a, "status", False)
    due(work)
    log = run(a, "renew")
    assert log.count("create token") == log.count("replace -f") == 1
    assert "create token" not in run(a, "renew")
    assert not run(a, "status")
    report = slot / "worker-client-status.json"
    evidence = json.loads(report.read_text())
    assert not ms.fresh(dict(evidence, scope="wrong"), ms.scope(opts["managed_target"]))
    assert "SENSITIVE" not in report.read_text() and not (work / report.name).exists()
    report.write_text(json.dumps(dict(evidence, utc="2000-01-01T00:00:00Z")))
    assert not run(a, "status", False)
    assert not run(a, "return", False)
    assert not run(a, "return", **ack)
    assert not vault.exists() and not (work / ".worker-managed").exists()
    assert not run(a, "renew", False)
    assert not run(a, "handoff", False, **ack)
    new_target = dict(opts["managed_target"], generation="job-2")
    assert not run(a, "handoff", managed_target=new_target, **ack)
    assert not run(a, "renew", False)
    assert not run(a, "verify", managed_target=new_target)
    assert not run(b, "verify")
