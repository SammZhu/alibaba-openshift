"""Run Phase 08 credential includes and the real 13/14/15 manifests against a private fake oc."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
BOOKS = ROOT / "ansible/playbooks"
TASKS = ROOT / "ansible/tasks"
INCLUDE = "ansible.builtin.include_tasks"
phase = (BOOKS / "08-deploy-post-install.yml").read_text()
assert phase.index("platform_credentials.yml") < phase.index("Manage CSI unless") < phase.index("04-csi-driver-cr.yaml") < phase.index("csi_wait.yml")
with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    shutil.copyfile(ROOT / "scripts/fixtures/p1_oc.py", work / "oc")
    (work / "oc").chmod(0o700)
    env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"],
               ANSIBLE_LOCAL_TEMP=tmp + "/local", ANSIBLE_REMOTE_TEMP=tmp + "/remote")
    state = work / "state.json"

    def run(plays, mode="ok", failure=None):
        state.write_text(json.dumps(dict(mode=mode, version=0, count=0, secrets=[], deletes=[])))
        book = work / "test.yml"
        book.write_text(yaml.safe_dump(plays, sort_keys=False, allow_unicode=True))
        result = subprocess.run(["ansible-playbook", "-i", "localhost,", "-c", "local", str(book)],
                                cwd=work, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        assert (result.returncode == 0) == (failure is None), result.stdout[-3000:]
        if failure:
            assert failure in result.stdout, result.stdout[-3000:]
        return json.loads(state.read_text())

    def play(tasks, **values):
        return dict(hosts="localhost", gather_facts=False, tasks=tasks,
                    vars=dict(kubeconfig_file="/unused", **values))

    cases = []
    template = str(ROOT / "custom_manifests/04-csi-driver-cr.yaml")
    for platform, managed, static, key, revision in [
            ("public", True, True, "a", None), ("apsara", False, True, "a", None),
            ("apsara", True, True, "a", 1), ("apsara", True, True, "a", 1),
            ("apsara", True, True, "b", 2), ("apsara", True, "false", "b", None)]:
        tasks = [{INCLUDE: str(TASKS / "platform_credentials.yml")}]
        if managed:
            tasks.append({"ansible.builtin.set_fact": {"cr": "{{ lookup('template', '" + template + "') | from_yaml }}"}})
            conditions = ["refs == ['custom-csi', 'custom-csi']", f"versions == ['uid:{revision}']"] if revision else [
                "refs == []", "versions == []"]
            tasks.append({"ansible.builtin.assert": {"that": conditions}, "vars": {
                "refs": "{{ cr.spec.extraEnv | default([]) | selectattr('secretKeyRef','defined') | map(attribute='secretKeyRef.name') | list }}",
                "versions": "{{ cr.spec.extraEnv | default([]) | selectattr('name','equalto','CSI_CREDENTIALS_REVISION') | map(attribute='value') | list }}"}})
        cases.append(play(tasks, cloud_platform=platform, cloud_env={"ENDPOINT_ECS": "ecs.example"},
                          ccm_enabled=not managed, csi_managed=managed, csi_static_credentials=static,
                          csi_credentials_secret="custom-csi", capa_ak="fake", capa_sk=key))
    data = run(cases)
    assert data["secrets"] == ["alibaba-ccm-creds"] + ["custom-csi"] * 3 and data["restart"]
    print("Credential gates, rotation, repeat apply and rollback passed", flush=True)

    cases = []
    for phase_id in (13, 14, 15):
        source = next(BOOKS.glob(f"{phase_id}-*.yml")).read_text()
        assert "finalizers\":" not in source and "delete, ns" not in source and "delete, namespace" not in source
        spec = yaml.safe_load(source)[1]
        tasks = spec["tasks"][0]["block"] if phase_id == 13 else spec["tasks"]
        selected = []
        for task in tasks:
            if "smoke_" in task.get(INCLUDE, ""):
                task[INCLUDE] = str((BOOKS / task[INCLUDE]).resolve())
                selected.append(task)
        assert len(selected) == (7 if phase_id == 13 else 3)
        values = dict(spec["vars"])
        del values["kubeconfig_file"]
        cases.append(play(selected, **values, _use_img="example.test/tools", _snap_wait={"rc": 0},
                          _dp_pass=True, _lb_pass=True, smoke_cleanup_retries=1))
    data = run(cases)
    assert data["deletes"] == ["csi-smoke-1", "ccm-smoke-2", "ccm-dataplane-3"]
    for mode, task in [("replaced", "Verify every original child"), ("foreign", "Refuse cleanup if unrelated")]:
        assert not run([cases[1]], mode, task)["deletes"]
    assert run([cases[1]], "timeout", "Wait for normal finalization")["deletes"] == ["ccm-smoke-1"]
    cases[1]["vars"]["_lb_pass"] = False
    cases[2]["vars"]["ccm_keep"] = True
    assert not run(cases[1:])["deletes"]
    print("Smoke manifests, UID cleanup, replacement, foreign resources and retention passed")
