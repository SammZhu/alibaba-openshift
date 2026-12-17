"""Run the actual Ansible tasks against temporary Git repos, without a cluster."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import yaml
from jinja2 import Template

root = Path(__file__).resolve().parents[1]


def run(*args, cwd, success=True):
    result = subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert (result.returncode == 0) == success, result.stdout
    return result.stdout.strip()


with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    install = base / "alibaba-openshift"
    for name in ["ansible/playbooks/filter_plugins/image_provenance.py", "ansible/playbooks/platform-versions.yml", "ansible/playbooks/propose-component.yml",
                 "ansible/tasks/platform_versions.yml", "ansible/tasks/platform_images.yml", "ansible/tasks/platform_digests.yml",
                 "ansible/tasks/check_disk_classes.yml", "ansible/vars/images.yml",
                 "scripts/lint-image-tags.py", "scripts/build-mirror-tarball.sh",
                 "custom_manifests/04-csi-driver-cr.yaml", "custom_manifests/04-csi-catalogsource.yaml"]:
        (install / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(root / name, install / name)
    os.environ.update(ANSIBLE_LOCAL_TEMP=str(base / "local"), ANSIBLE_REMOTE_TEMP=str(base / "remote"))
    lock = install / "ansible/vars/images.yml"
    pins = yaml.safe_load(lock.read_text())
    for key in ("capa", "csi"):
        for variant in ("release", "apsara"):
            assert re.fullmatch("[0-9a-f]{40}", pins[f"{key}_{variant}_sha"])
    # Exercise the actual OSS reuse probe with a local .buildinfo and a fake OSS client.
    mirror = yaml.safe_load((root / "ansible/playbooks/mirror-build.yml").read_text())[0]
    probe = next(t["ansible.builtin.shell"] for t in mirror["tasks"] if t.get("register") == "_mb_have")
    shell = Template(probe).render(oss_cli="mock_oss", oss_bucket="test", cluster_name="test",
                                   openshift_version="4.20.22")
    script = """mock_oss() { if [[ $1 == cp ]]; then cp buildinfo "$3"; fi; }
export OPENSHIFT_CAPI_IMAGE=quay.io/test/capa:v1 CSI_OPERATOR_VERSION=v2
""" + shell
    # Generate the metadata using the same helper as mirror-build, without a registry or OSS.
    builder = (root / "scripts/build-mirror-tarball.sh").read_text()
    pin = builder[builder.index("_pin_quay_public_image()"):builder.index("# CSI DRIVER + 6 sidecars")]
    writer = builder[builder.index('cat > "${TARBALL_PATH}.buildinfo"'):builder.index("TARBALL_SIZE=$(du")]
    fixture = """set -euo pipefail
skopeo() { echo fake-digest; }
jq() { cat; }
_ocm_minor() { echo 4.20; }
TAG_MAPPING=mapping
TARBALL_PATH=mirror
echo fake-sha > mirror.sha256
OPENSHIFT_PATCH_VERSION=4.20.22 OPENSHIFT_VERSION=4.20
OPENSHIFT_CAPI_IMAGE=quay.io/test/capa:v1 CSI_OPERATOR_VERSION=v2
unset ALIBABA_CSI_OPERATOR_IMAGE ALIBABA_CSI_BUNDLE_IMAGE ALIBABA_CSI_CATALOG_IMAGE
"""
    receipts = "".join(f"export {k.upper()}_RELEASE_DIGEST={pins[k+'_release_digest']}\n"
                       for k in ("capa", "csi", "csi_bundle", "csi_catalog", "ccm"))
    script = receipts + script
    fixture += receipts
    run("bash", "-c", fixture+pin+writer, cwd=base)
    assert pins["csi_release_digest"] in (base / "imageset-config.yaml").read_text()
    info = (base / "mirror.buildinfo").read_text()
    def cached(metadata):
        (base / "buildinfo").write_text(metadata)
        return run("bash", "-c", script, cwd=base)
    assert cached(info) == "HIT"
    assert cached(info.replace("4.20.22", "4.20.21")).startswith("MISS=version")
    assert cached(info.replace("oc_mirror_minor=4.20", "oc_mirror_minor=4.19")).startswith("MISS=oc-mirror")
    assert cached(info.split("capa_image=")[0]) == "MISS=capa_image"
    for line in info.splitlines():
        if not line.startswith(("capa_", "csi_", "ccm_")):
            continue
        assert cached(info.replace(line, line+"0")) == "MISS="+line.split("=")[0]
    run("bash", "-c", fixture+"ALIBABA_CSI_CATALOG_IMAGE=custom:v3\n"+pin+writer, cwd=base)
    assert cached((base / "mirror.buildinfo").read_text()) == "MISS=csi_catalog"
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
    (install / "ansible/playbooks/digests.yml").write_text("""
- hosts: local
  gather_facts: false
  vars_files: [../vars/images.yml]
  tasks:
    - include_vars: {file: ../vars/images.yml, name: _ssot}
    - include_tasks: ../tasks/platform_digests.yml
""")
    refs = dict(capi_provider_img=pins["capa_image_repo"]+"@"+pins["capa_release_digest"],
                csi_operator_img=pins["csi_operator_image_repo"]+"@"+pins["csi_release_digest"])
    play("digests", **refs)
    other = "sha256:"+"1"*64
    refs.update(mirror_private_ip="192.0.2.1", capi_provider_img=pins["capa_image_repo"]+"@"+other)
    play("digests", False, **refs)
    receipt = dict(source_repo=pins["capa_image_repo"], source_tag=pins["capa_image_tag"],
                   source_digest=pins["capa_release_digest"], target_digest=other,
                   target_repo="192.0.2.1:8443/samzhu/openshift-capi-alicloud", platform="linux/amd64")
    play("digests", **refs, platform_mirror_digests={"capa":receipt})
    original = lock.read_text()
    for field, changed in [("capa_image_tag", "v9.9.9"), ("capa_release_digest", "sha256:"+"2"*64)]:
        lock.write_text(yaml.safe_dump(dict(yaml.safe_load(original), **{field:changed})))
        assert "stale mirror conversion record" in play("digests", False, **refs, platform_mirror_digests={"capa":receipt})
    lock.write_text(original)
    play("digests", False, **refs, platform_mirror_digests={"unknown":receipt})
    for wrong in [other, {}, dict(receipt, platform="linux/arm64"), dict(receipt, target_repo="elsewhere"),
                  dict(receipt, source_tag="v0.0.0"), dict(receipt, source_digest=other)]:
        play("digests", False, **refs, platform_mirror_digests={"capa":wrong})
    play("digests", False, cloud_platform="apsara", **refs,
         _built=dict(capa_image_built_digest=other, csi_image_built_digest=pins["csi_release_digest"]))
    play("check", **args)
    assert "Unexpected image combination" in play("check", False, capa_image_tag="v9.9.9", **args)
    selected = yaml.safe_load(lock.read_text())
    private = dict(cloud_platform="apsara", _csi_revision={"stdout":"test:42"}, cloud_env={"ENDPOINT_ECS":"ecs.example"}, region="test",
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
        play("propose-component", False, **candidate)
        candidate.update(release_digest="sha256:"+"c"*64)
        if key == "csi":
            play("propose-component", False, **candidate)
            candidate.update(bundle_digest="sha256:"+"d"*64, catalog_digest="sha256:"+"e"*64)
        play("propose-component", **candidate)
        assert yaml.safe_load(lock.read_text())[key+"_release_digest"] == candidate["release_digest"]
        play("propose-component", False, **dict(candidate, release_digest="sha256:"+"b"*64))
        assert "changed=0" in play("propose-component", **candidate)
        updated = yaml.safe_load(lock.read_text())
        assert updated[key+"_release_sha"] == updated[key+"_apsara_sha"] == "a"*40
        candidate["release_sha"]="b"*40
        play("propose-component", False, **candidate)
        candidate["release_tag"]="v0.0.1"
        play("propose-component", False, **candidate)
    assert "Expected a clean" in play("platform-versions", False)
print("Platform lock, proposal, mirror metadata, class drift and template checks passed")
