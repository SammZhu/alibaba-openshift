"""Exercise real Ansible builds and consumers without network, credentials or a cluster."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import yaml


root = Path(__file__).resolve().parents[1]
pushed = 'sha256:' + 'a'*64
converted = 'sha256:' + 'b'*64
fake = r"""
import json, os, sys
from pathlib import Path
tool = Path(sys.argv[0]).name
args = sys.argv[1:]
mode = os.environ["TEST_MODE"]
digest = "sha256:" + "a"*64
if tool in ("go", "make"):
    assert os.environ['GOFLAGS'] == '-mod=readonly'
    assert not Path('ignored.go').exists()
    path = Path('bin/manager-linux-amd64' if tool == 'make' else args[args.index('-o')+1])
    path.parent.mkdir(exist_ok=True)
    path.write_text('fixture')
elif tool == "file":
    assert Path(args[0]).read_text() == "fixture"
    print("ELF x86-64 statically linked")
elif tool == "podman":
    if args[0] == "login":
        assert "--password-stdin" in args and sys.stdin.read().strip() == "fixture"
    elif args[0] == "build":
        assert "--platform=linux/amd64" in args
        dockerfile = Path("context/Dockerfile").read_text()
        assert dockerfile.splitlines()[0] == "FROM " + os.environ["TEST_BASE"], dockerfile
        Path(args[args.index("--iidfile")+1]).write_text("f"*64)
    else:
        assert args[0] == "push" and args[-2:] == ["f"*64, "docker://"+os.environ["TEST_TARGET"]]
        Path(args[args.index("--digestfile")+1]).write_text("bad" if mode == "bad-push" else digest)
elif tool == "skopeo":
    assert args[-1] in ("docker://" + os.environ["TEST_BASE"].split("@")[0] + "@" + digest,
                        "docker://" + os.environ["TEST_TARGET"])
    if mode == "moved":
        digest = "sha256:"+"0"*64
    print(json.dumps(dict(Digest=digest, Os="linux", Architecture="arm64" if mode=="arm" else "amd64")))
"""
with tempfile.TemporaryDirectory() as td:
    work = Path(td)
    installer = work / "installer"
    ans = installer / "ansible"
    for sub in ("playbooks", "vars", "tasks"):
        shutil.copytree(root / "ansible" / sub, ans / sub)
    shutil.copy(root / "ansible/inventory.yml", ans)
    shutil.copytree(root / "custom_manifests", installer / "custom_manifests")
    for cli in ["go", "make", "file", "podman", "skopeo"]:
        tool = work / cli
        tool.write_text("#!" + sys.executable + "\n" + fake)
        tool.chmod(0o700)
    lock = ans / "vars/images.yml"
    pins = yaml.safe_load(lock.read_text())
    state = ans / "state.yml"
    mirror = "192.0.2.10"
    state.write_text(yaml.safe_dump(dict(mirror_stack_id="mirror", mirror_private_ip=mirror, mirror_init_password="fixture")))
    opts = dict(region="test", cloud_platform="apsara", platform_build_offline=True, cluster_name="demo",
                base_domain="example.invalid", ccm_output=str(work / "ccm.yml"))
    env = dict(os.environ, PATH=str(work)+os.pathsep+os.environ['PATH'])

    def play(name, mode="", **extra):
        before = state.read_bytes()
        env["TEST_MODE"] = mode
        result = subprocess.run(["ansible-playbook", "-i", "inventory.yml", "playbooks/"+name+".yml",
                                 "-e", json.dumps(dict(opts, **extra))], cwd=ans, env=env,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        assert (result.returncode != 0) == bool(mode), result.stdout
        if mode:
            assert before == state.read_bytes()
            assert {"bad-push":"Require a complete push digest", "arm":"Require the pushed linux",
                    "lost":"simulated state failure", "moved":"Require unchanged tag",
                    "prior":"Match push journal", "dirty":"Reject local changes", "pin":"Check source commit",
                    "stale":"stale private build record"}[mode] in result.stdout, result.stdout

    play("render-ccm", cloud_platform="public")
    assert pins["ccm_image_repo"]+"@"+pins["ccm_release_digest"] in (work/"ccm.yml").read_text()
    for key, repo, phase in [("capa", "openshift-capi-alicloud", "08b-build-capa-image"),
                             ("csi", "alibaba-cloud-csi-operator", "08c-build-csi-operator-image"),
                             ("ccm", "cloud-provider-alibaba-cloud", "08d-build-ccm-image")]:
        checkout = work / repo
        checkout.mkdir()
        (checkout/".gitignore").write_text("ignored.go\n")
        (checkout/"ignored.go").touch()
        for cmd in [["init", "-q"], ["add", ".gitignore"], ["-c", "user.name=CI", "-c",
                    "user.email=test@example.org", "commit", "-qm", "fixture"]]:
            subprocess.run(["git", *cmd], cwd=checkout, check=True)
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip()
        pins[key+"_apsara_sha"] = sha
        lock.write_text(yaml.safe_dump(pins))
        prefix = "csi_operator" if key == "csi" else key
        src = pins[prefix+"_image_repo"]
        tag = pins[prefix+"_image_tag"]
        dest = mirror+":8443/"+src.split("/", 1)[1]
        digest = pins[key+"_release_digest"]
        if key == "csi":
            opts["platform_mirror_digests"] = dict(csi=dict(source_repo=src, source_tag=tag,
                source_digest=digest, target_repo=dest, target_digest=converted, platform="linux/amd64"))
            digest = converted
        env.update(TEST_BASE=dest+"@"+digest, TEST_TARGET=dest+":"+tag+"-apsara")
        if key == "ccm":
            save = ans/"tasks/save_state.yml"
            original = save.read_bytes()
            save.write_text('- fail: {msg: simulated state failure}\n')
            play(phase, "lost")
            save.write_bytes(original)
            journal = ans/"ali-push-ccm.json"
            assert journal.stat().st_mode & 0o777 == 0o600
            args = dict(recover_component=key, recover_digest=pushed)
            play("recover-image", "moved", **args)
            before = state.read_bytes()
            state.write_text(yaml.safe_dump(dict(yaml.safe_load(before), ccm_image_built_digest=converted)))
            play("recover-image", "prior", **args)
            state.write_bytes(before)
            play("recover-image", **args)
            assert not journal.exists()
        else:
            play(phase)
        record = yaml.safe_load(state.read_text())
        assert record[key+"_image_built_sha"] == sha and record[key+"_image_built_digest"] == pushed
        assert record[key+"_image_built_source"]["target_digest"] == digest

    assert record["ccm_image_digest"] == pushed
    play(phase, "pin", ccm_build_ref="master")
    (checkout/"dirty").touch()
    play(phase, "dirty")
    (checkout/"dirty").unlink()
    play(phase, "arm")
    play(phase, "bad-push")
    (ans / "playbooks/verify.yml").write_text("""
- hosts: local
  gather_facts: false
  vars_files: [../vars/images.yml]
  tasks:
    - include_tasks: ../tasks/load_state.yml
    - include_tasks: ../tasks/ccm_provenance.yml
    - include_vars: {file: ../vars/images.yml, name: _ssot}
    - include_tasks: ../tasks/platform_digests.yml
      vars:
        _built: "{{ pipeline_state }}"
""")
    opts.update(capi_provider_img=pins["capa_image_repo"]+"@"+pushed,
                csi_operator_img=pins["csi_operator_image_repo"]+"@"+pushed)
    play("verify")
    for field, value in [("ccm_apsara_sha", "0"*40), ("capa_release_digest", converted)]:
        lock.write_text(yaml.safe_dump(dict(pins, **{field:value})))
        play("verify", "stale")
    print("Verified all private builds, push failures, public CCM rendering and stale record rejection")
