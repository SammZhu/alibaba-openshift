"""Run the actual Ansible tasks against temporary Git repos, without a cluster."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import yaml

root = Path(__file__).resolve().parents[1]


def run(*args, cwd, success=True):
    result = subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert (result.returncode == 0) == success, result.stdout
    return result.stdout.strip()


with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    install = base / "alibaba-openshift"
    for name in ["ansible/playbooks/platform-versions.yml", "ansible/playbooks/propose-component.yml",
                 "ansible/tasks/platform_versions.yml", "ansible/tasks/platform_images.yml",
                 "ansible/tasks/check_disk_classes.yml", "ansible/vars/images.yml",
                 "scripts/lint-image-tags.py", "scripts/build-mirror-tarball.sh",
                 "custom_manifests/04-csi-driver-cr.yaml"]:
        (install / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(root / name, install / name)
    os.environ.update(ANSIBLE_LOCAL_TEMP=str(base / "local"), ANSIBLE_REMOTE_TEMP=str(base / "remote"))
    lock = install / "ansible/vars/images.yml"
    pins = yaml.safe_load(lock.read_text())
    for key, repo in [("capa", "openshift-capi-alicloud"), ("csi", "alibaba-cloud-csi-operator"), ("", install.name)]:
        path = base / repo
        path.mkdir(exist_ok=True)
        run("git", "init", "-q", cwd=path)
        run("git", "-c", "user.email=ci@example.org", "-c", "user.name=CI", "commit",
            "--allow-empty", "-qm", repo, cwd=path)
        if key:
            sha = run("git", "rev-parse", "HEAD", cwd=path)
            for variant in ("release", "apsara"):
                lock.write_text(lock.read_text().replace(pins[key+"_"+variant+"_sha"], sha))
    def play(name, success=True, **variables):
        return run("ansible-playbook", "-i", "local,", "-c", "local", "ansible/playbooks/"+name+".yml",
                   "-e", json.dumps(variables), cwd=install, success=success)
    play("platform-versions")
    play("platform-versions", cloud_platform="apsara")
    dirty = base / "openshift-capi-alicloud/dirty"
    dirty.touch()
    assert "Expected a clean" in play("platform-versions", False)
    dirty.unlink()
    (install / "ansible/playbooks/check.yml").write_text("""
- hosts: local
  gather_facts: false
  vars_files: [../vars/images.yml]
  tasks:
    - include_vars: {file: ../vars/images.yml, name: _ssot}
    - include_tasks: ../tasks/platform_images.yml
    - set_fact:
        _cr: "{{ lookup('template', playbook_dir + '/../../custom_manifests/04-csi-driver-cr.yaml') | from_yaml }}"
    - assert:
        that:
          - _cr.spec.disk.storageClasses[0].name == 'alicloud-disk-essd-v2'
          - _cr.metadata.namespace is undefined
    - include_tasks: ../tasks/check_disk_classes.yml
""")
    declared = [{"name":"a","type":"one"},{"name":"b","type":"two"}]
    live = [{"metadata":{"name":d["name"]},"provisioner":"diskplugin.csi.alibabacloud.com",
             "parameters":{"type":d["type"]}} for d in declared]
    args = dict(csi_disk_class_suffix="-v2", csi_cr_readback={"stdout":json.dumps({"spec":{"disk":{"storageClasses":declared}}})},
                _sc_readback={"stdout":json.dumps({"items":live})})
    play("check", **args)
    assert "Unexpected image combination" in play("check", False, capa_image_tag="v9.9.9", **args)
    selected = yaml.safe_load(lock.read_text())
    private = dict(cloud_platform="apsara", cloud_env={"ENDPOINT_ECS":"ecs.example"}, region="test",
                   capa_image_tag=selected["capa_image_tag"]+"-apsara",
                   csi_operator_image_tag=selected["csi_operator_image_tag"]+"-apsara",
                   _built={"capa_image_built_sha":selected["capa_apsara_sha"],
                           "csi_image_built_sha":selected["csi_apsara_sha"]})
    play("check", **private, **args)
    private["_built"]["csi_image_built_sha"]="stale"
    assert "Unexpected image combination" in play("check", False, **private, **args)
    live[0]["parameters"]["type"]="two"
    args["_sc_readback"]={"stdout":json.dumps({"items":live})}
    assert "Missing or incompatible" in play("check", False, **args)
    for key in ("capa","csi"):
        candidate=dict(component=key,release_tag="v99.0.0",release_sha="a"*40)
        play("propose-component", **candidate)
        assert "changed=0" in play("propose-component", **candidate)
        updated = yaml.safe_load(lock.read_text())
        assert updated[key+"_release_sha"] == updated[key+"_apsara_sha"] == "a"*40
        candidate["release_sha"]="b"*40
        play("propose-component", False, **candidate)
        candidate["release_tag"]="v0.0.1"
        play("propose-component", False, **candidate)
    assert "Expected a clean" in play("platform-versions", False)
print("Platform lock, proposal, class drift and template checks passed")
