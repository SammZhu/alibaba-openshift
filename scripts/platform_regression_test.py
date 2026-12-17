"""Run the actual regression playbook against disposable repositories and fake clients."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import yaml

root = Path(__file__).resolve().parents[1]


def run(case):
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        install = work / "installer"
        ansible = install / "ansible"
        for sub in ("tasks", "playbooks", "vars"):
            shutil.copytree(root / "ansible" / sub, ansible / sub)
        shutil.copy(root / "ansible/inventory.yml", ansible)
        lock = ansible / "vars/images.yml"
        pins = yaml.safe_load(lock.read_text())
        for key, name in (("capa", "openshift-capi-alicloud"), ("csi", "alibaba-cloud-csi-operator"), ("", "installer")):
            repo = work / name
            repo.mkdir(exist_ok=True)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "-c", "user.name=CI", "-c", "user.email=ci@example.org", "commit",
                            "-qm", name, "--allow-empty"], cwd=repo, check=True)
            if key:
                sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
                for variant in ("release", "apsara"):
                    pins[f"{key}_{variant}_sha"] = sha
        for key in ("capa", "csi"):
            pins[key+"_release_digest"] = "sha256:" + "a"*64
        lock.write_text(yaml.safe_dump(pins))
        platform = "public" if case in ("public", "wrong", "inspect", "tag", "mirror-drift") else "apsara"
        state = dict(mirror_private_ip="192.0.2.1", mirror_vpc_id="vpc-test",
                     jump_host_ip="192.0.2.2" if platform == "public" else "")
        stack = dict(stack="cluster", mirror="mirror", region="test", platform=platform, vpc="vpc-test", endpoint="api", name="demo")
        state.update(cluster_stack_id="cluster", mirror_stack_id="mirror", api_lb_endpoint="api",
                     ownership=dict(cluster_id="target", stack=stack))
        for key in ("capa", "csi"):
            state[key+"_image_built_sha"] = pins[key+"_apsara_sha"]
            state[key+"_image_built_digest"] = "sha256:" + "a"*64
            state[key+"_image_built_base_tag"] = pins["capa_image_tag" if key == "capa" else "csi_operator_image_tag"]
            repo = pins["capa_image_repo" if key == "capa" else "csi_operator_image_repo"]
            tag = state[key+"_image_built_base_tag"]
            state[key+"_image_built_tag"] = tag+"-apsara"
            state[key+"_image_built_source"] = dict(
                source_repo=repo, source_tag=tag, source_digest=pins[key+"_release_digest"],
                target_repo="192.0.2.1:8443/"+repo.split("/", 1)[1], platform="linux/amd64",
                target_digest=pins[key+"_release_digest"])
        if case == "stale":
            state["csi_image_built_sha"] = "stale"
        (ansible / "state.yml").write_text(yaml.safe_dump(state))
        for cli in ("oc", "aliyun", "cloudcli"):
            path = work / cli
            path.write_text("#!" + sys.executable + "\n" + (root / "scripts/fixtures/regression_client.py").read_text())
            path.chmod(0o700)
        opts = dict(openshift_version="4.20.50", regression_worker_namespace="default", cloud_platform=platform, cloud_cli="cloudcli" if platform == "apsara" else "aliyun",
                    cloud_env={"CLOUD_PLATFORM": platform, "ENDPOINT_ECS": "example.invalid"},
                    region="test", cluster_name="demo", aliyun_profile="test", ssh_priv_key_file="/unused",
                    ansible_connection="local", regression_delay=0, regression_retries=1,
                    regression_confirm_cluster="other" if case == "wrong" else "target",
                    regression_confirm_platform=platform, regression_isolated=True,
                    regression_test_image="test.invalid/tools@sha256:"+"a"*64)
        if case != "inspect":
            opts["regression_mode"] = "live"
        env = dict(os.environ, PATH=str(work)+os.pathsep+os.environ["PATH"], CASE=case,
                   ANSIBLE_LOCAL_TEMP=td+"/local", ANSIBLE_REMOTE_TEMP=td+"/remote",
                   ANSIBLE_CONFIG=str(work / "ansible.cfg"))
        (work / "ansible.cfg").write_text("[defaults]\nretry_files_enabled=False\n")
        if case.startswith(("recover-", "restore-")):
            first = subprocess.run(["ansible-playbook","-i","inventory.yml","playbooks/platform-regression.yml",
                                    "-e",json.dumps(opts)],cwd=ansible,env=dict(env,FIRST="1"),
                                   stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
            assert first.returncode != 0
            path, = ansible.glob("ali-recovery-*.json")
            assert path.stat().st_mode & 0o777 == 0o600
            saved = json.loads(path.read_text())
            assert saved["stage"] == ("worker" if case.startswith("recover-") else "disk"), first.stdout[-1200:]
            before = (work/"events").read_text().splitlines()
            if case=="restore-changed":
                saved["driver"]="wrong"
                path.write_text(json.dumps(saved))
            opts.update(regression_mode="recover",regression_recover_run=saved["run"])
            result = subprocess.run(["ansible-playbook","-i","inventory.yml","playbooks/platform-regression.yml",
                                     "-e",json.dumps(opts)],cwd=ansible,env=env,
                                    stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
            allowed = {"recover-worker":["scale-0","delete-md"],"restore-disk":["restore"]}.get(case,[])
            assert (result.returncode==0)==bool(allowed), result.stdout[-2000:]
            assert (work/"events").read_text().splitlines()==before+allowed
            assert len(list(ansible.glob("ali-reg-*.json")))==2
            assert (json.loads(path.read_text())["stage"]=="recovered")==bool(allowed)
            print(case,"OK",flush=True)
            return
        result = subprocess.run(["ansible-playbook", "-i", "inventory.yml", "playbooks/platform-regression.yml",
                                 "-e", json.dumps(opts)], cwd=ansible, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        expected = case in ("public", "apsara", "inspect", "nas")
        reports = list(ansible.glob("ali-reg-*.json"))
        assert len(reports) == 1 and (result.returncode == 0) == expected, result.stdout[-3800:]
        report = json.loads(reports[0].read_text())
        assert reports[0].stat().st_mode & 0o777 == 0o600
        assert report["passed"] == expected and report["platform"] == platform, report
        failure = {"mirror-drift": "public mirror provenance", "new-cr": "Preserve the last consumer",
                   "replace-node": "Reject original worker replacement",
                   **{k: "Verify unambiguous ECS" for k in ("partial", "next-page", "api-timeout")},
                   "wrong": "isolated cluster", "stale": "build provenance", "tag": "Match the ECS",
                   "shared": "shared disk", "corrupt": "Compare the bytes", "unrelated": "new generation",
                   "wrong-reason": "new generation", "old-status": "protected healthy disk backend",
                   "conflict": "Preserve the last consumer", "occupied": "isolated disk backend"}
        if not expected:
            assert failure[case] in report["failed_task"], (report, result.stdout[-2000:])
        events = (work / "events").read_text().splitlines()
        assert "unsafe" not in events, events
        if case in ("inspect", "public", "apsara"):
            def review(promote=False):
                params = dict(opts)
                if promote:
                    params.update(acceptance_run=report["run"], acceptance_cleanup_verified=True)
                return subprocess.run(["ansible-playbook", "-i", "inventory.yml", "playbooks/platform-acceptance.yml",
                                       "-e", json.dumps(params)], cwd=ansible, env=env, text=True, capture_output=True, timeout=90)

            candidate = review(True)
            if case == "inspect":
                assert candidate.returncode and "Refuse incomplete" in candidate.stdout, candidate.stdout[-1600:]
            else:
                assert not candidate.returncode, candidate.stdout[-2000:]
                summary = ansible / ("acceptance-" + platform + ".json")
                assert summary.stat().st_mode & 0o777 == 0o600
                valid = json.loads(summary.read_text())
                assert valid["report_sha256"] == hashlib.sha256(reports[0].read_bytes()).hexdigest()
                assert len(valid["checks"]) == 4 and valid["status"] == "passed" and "target" not in summary.read_text()
                current = review()
                assert not current.returncode and "disk_snapshot_restore" in current.stdout and valid["report_sha256"] in current.stdout, current.stdout[-1500:]
                pins["ccm_apsara_sha"] = "f"*40
                lock.write_text(yaml.safe_dump(pins))
                stale = review()
                assert not stale.returncode and valid["report_sha256"] not in stale.stdout and "pending" in stale.stdout, stale.stdout[-1500:]
        if case in ("wrong", "stale", "inspect", "occupied", "old-status", "mirror-drift"):
            assert not events and not report["checks"], report
        elif case == "replace-node":
            assert events == ["create-md", "scale-1", "scale-0"], events
        elif case in ("tag", "partial", "api-timeout", "next-page"):
            assert events == ["create-md", "scale-1"], events
        else:
            assert events[:4] == ["create-md", "scale-1", "scale-0", "delete-md"], events
            if case == "new-cr":
                assert events[-2:] == ["create-ns", "disable"], events
                print(case, "OK", flush=True)
                return
            if case == "conflict":
                assert events[-3:] == ["create-ns", "disable", "conflict"], events
                assert "delete-ns" not in events
                print(case, "OK", flush=True)
                return
            assert "create-ns" in events and "delete-ns" in events, events
            if case in ("shared", "corrupt"):
                assert "disable" not in events
            else:
                assert events[-3:] == ["disable", "restore", "delete-ns"], events
            if expected:
                assert report["checks"]["worker"]["source_unchanged"]
                assert report["checks"]["worker"]["ecs_removed"]
                assert report["checks"]["storage"]["uninstall_guard_rejected"]
        print(case, "OK", flush=True)


for scenario in sys.argv[1:] or ["public", "apsara", "inspect", "wrong", "stale", "tag", "corrupt", "shared", "unrelated", "conflict", "occupied", "old-status", "wrong-reason",
                                  "replace-node", "next-page", "api-timeout", "partial", "mirror-drift", "nas", "new-cr",
                                  "recover-worker", "recover-swapped", "restore-disk", "restore-changed"]:
    run(scenario)
