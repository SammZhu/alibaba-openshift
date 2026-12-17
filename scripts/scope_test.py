"""Run production plays against disposable state. Never stage a real kubeconfig."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import yaml

root = Path(__file__).resolve().parents[1]
books = root / "ansible/playbooks"
for book in books.glob("*.yml"):
    text = book.read_text()
    if "hosts: jumphost" in text and "deploy_host.yml" in text:
        assert "ownership/writer.yml" in text and "any_errors_fatal: true" in text, book
for name, forbidden in {
    "99-teardown.yml": ["DeletePrivateZone", "DeleteFileSystem", "DeleteMountTarget", "DeleteAccess", "--SnapshotName", "--recursive", "delete pods --all"],
    "01-prepare-iso.yml": ["DeleteImage", "DeleteSnapshot"],
    "07-install-cluster.yml": ["DeleteImage", "DeleteSnapshot"],
    "05-verify-mirror.yml": ["_old_snap_ids", "_old_snaps_query"],
}.items():
    assert all(s not in (books / name).read_text() for s in forbidden)
assert "length=24" in (root / "ansible/tasks/ship_via_oss.yml").read_text()


def run(case):
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        for sub in ("playbooks", "tasks", "vars"):
            shutil.copytree(root / "ansible" / sub, work / sub)
        shutil.copy(root / "ansible/inventory.yml", work)
        for exe in ("oc", "aliyun"):
            cli = work / exe
            cli.write_text("#!" + sys.executable + "\n" + (root / "scripts/fixtures/scope_client.py").read_text())
            cli.chmod(0o700)
        stack = dict(stack="cluster", mirror="mirror", region="test", platform="public",
                     vpc="vpc", endpoint="api", name="demo")
        state = dict(cluster_stack_id="cluster", mirror_stack_id="mirror", mirror_vpc_id="vpc", api_lb_endpoint="api",
                     mirror_private_ip="192.0.2.1", ownership=dict(cluster_id="target", stack=stack, capa={}))
        opts = dict(output_dir=folder, region="test", cluster_name="demo", aliyun_profile="test", ansible_connection="local",
                    ssh_priv_key_file="/unused", teardown_confirmed=True, teardown_target="cluster")
        book = "99-teardown.yml"
        expected = []
        if case in ("wrong", "missing", "configure", "swapped", "override"):
            book = "csi-lifecycle.yml"
            if case != "missing":
                state.update(jump_host_ip="192.0.2.2")
            opts.update(csi_action="configure", csi_disk_enabled=False, csi_nas_enabled=False, csi_lifecycle_retries=1)
            if case == "configure":
                expected = ["patch"]
            if case == "override":
                state["ownership"]["stack"]["region"] = "other"
        elif case in ("upload", "reuse", "worker"):
            opts.update(cloud_platform="apsara", cloud_env=dict(AK="dummy", SK="dummy"), oss_bucket="stage",
                        apsara_oss_endpoint="example.invalid", mirror_enabled=False, oss_cli_argv=["aliyun", "oss"])
            state["ownership"]["stack"]["platform"] = "apsara"
            book = "02-import-image.yml"
            (work / "discovery-demo.iso").write_text("test")
            receipt = dict(id="m-test", name="openshift-demo-iso", profile="test", region="test", platform="apsara", cluster="demo")
            if case == "upload":
                expected = ["cp", "ImportImage", "rm"]
            elif case == "reuse":
                state.update(ecs_image_id="m-test", boot_import=receipt)
            else:
                book = "10-prepare-worker-bootimage.yml"
                receipt.update(name="rhcos-worker-aliyun")
                state.update(jump_host_ip="192.0.2.2", worker_boot_image_id="m-test", worker_import=receipt)
        elif case in ("retain", "snapshot", "drift", "cluster", "interrupted", "zone"):
            if case == "zone":
                state.update(forward_zone_id="shared")
                state["ownership"]["stack"]["platform"] = "apsara"
                opts.update(cloud_platform="apsara")
            if case in ("cluster", "interrupted", "zone"):
                expected = ["services", "persistentvolumeclaims", "pods", "DeleteStack"]
        else:
            state.update(cluster_stack_id="", ownership={}, mirror_snapshot_data_id="s-mine",
                         mirror_snapshot_receipt=dict(id="s-mine", disk="d-mine", mirror="mirror", vpc="vpc",
                                                      profile="test", platform="public", region="test", cluster="demo"))
            opts.update(teardown_target="mirror", delete_mirror_snapshots=True)
            if case in ("network", "snat", "preview"):
                state["worker_networks"] = [dict(id="vsw-test", table="table", entry="entry", ip="192.0.2.1",
                    region="test", zone="zone", cidr="10.0.1.0/24", mirror="mirror", vpc="vpc", profile="test", platform="public")]
            if case in ("image", "remap", "legacy", "imports", "collision", "fresh"):
                state.update(ecs_image_id="m-test")
                if case not in ("legacy", "collision"):
                    state.update(boot_import=dict(id="m-test", name="demo-iso", profile="test", region="test",
                                                  platform="public", cluster="demo"))
            if case in ("imports", "fresh", "collision"):
                book = "imports.yml"
                opts.update(_boot_name="demo-iso", oss_bucket="test", _import_file="agent.iso")
                def include(task):
                    return {"ansible.builtin.include_tasks": "../tasks/"+task+".yml"}

                tasks = [include("load_state"), include("ownership/bootstrap_image")]
                if case == "fresh":
                    tasks += [{"ansible.builtin.assert": {"that": "ecs_image_id == ''"}},
                              include("ownership/import_key"), {"ansible.builtin.set_fact": {"prior": "{{ _import_key }}"}},
                              include("ownership/import_key"), {"ansible.builtin.assert": {"that": [
                                  "_import_key != prior", "_import_key.startswith('transit/')", "_import_key.endswith('/agent.iso')"]}}]
                if case == "imports":
                    tasks += [include("ownership/retire_import"), include("ensure_vswitch")]
                (work / "playbooks" / book).write_text(yaml.safe_dump([dict(hosts="local", gather_facts=False, tasks=tasks)]))
            if case == "imports":
                opts.update(_tz="zone", _zone_vsw={}, _used_octets=[0], _allocated_octets=[], _cidr_base="10.0",
                            _nat_snat_table_id="table", _nat_snat_ip="192.0.2.1")
                expected = ["DeleteImage", "DeleteSnapshot", "CreateVSwitch", "CreateSnatEntry"]
            if case == "preview":
                opts["teardown_plan_only"] = True
            if case == "network":
                expected = ["DeleteSnatEntry", "DeleteVSwitch", "DeleteStack", "DeleteSnapshot"]
            if case == "image":
                expected = ["DeleteImage", "DeleteSnapshot", "DeleteStack", "DeleteSnapshot"]
            if case == "error":
                expected = ["DeleteStack", "DeleteSnapshot"]
            if case == "preserve":
                opts["delete_mirror_snapshots"] = False
                expected = ["DeleteStack"]
        (work / "state.yml").write_text(yaml.safe_dump(state))
        cfg = work / "ansible.cfg"
        cfg.write_text("[defaults]\nretry_files_enabled=False\n")
        env = dict(os.environ, SCOPE_CASE=case, PATH=folder+os.pathsep+os.environ["PATH"], ANSIBLE_CONFIG=str(cfg),
                   ANSIBLE_LOCAL_TEMP=folder+"/local", ANSIBLE_REMOTE_TEMP=folder+"/remote")
        result = subprocess.run(["ansible-playbook", "-i", "inventory.yml", "playbooks/"+book, "-e", json.dumps(opts)],
                                cwd=work, env=env, text=True, capture_output=True, timeout=160)
        success = case in ("upload", "reuse", "worker", "fresh", "imports", "zone", "cluster", "network", "preview", "configure", "preserve", "image")
        log = work / "events"
        events = log.read_text().splitlines() if log.exists() else []
        assert (result.returncode == 0) == success and events == expected, (case, events, result.stdout[-2300:], result.stderr[-650:])
        if not success:
            reason = dict(interrupted="lost ROS response", collision="Refuse ambiguous or unrecorded", wrong="Match the installed cluster", override="Match the installed cluster",
                          missing="Refuse fallback", swapped="Require the same registered", retain="Require the confirmed",
                          snapshot="Require the confirmed", drift="Require the confirmed", partial="Require an exact snapshot",
                          disk="Require an exact snapshot", snat="Reject partial results", error="Forbidden",
                          legacy="Validate the specific image", remap="Require the confirmed inventory")
            assert reason[case] in result.stdout, result.stdout[-1500:]
        if case in ("upload", "reuse"):
            assert yaml.safe_load((work / "state.yml").read_text())["boot_import"] == receipt
        if case == "zone":
            assert yaml.safe_load((work / "state.yml").read_text())["retained_private_zones"] == ["shared"]
        if case == "imports":
            saved = yaml.safe_load((work / "state.yml").read_text())
            assert saved["ecs_image_id"] == "" and saved["boot_import"] == {}
            network, = saved["worker_networks"]
            assert network["id"] == "vsw-test" and network["entry"] == "entry" and network["mirror"] == "mirror"
        if case == "cluster":
            record, = work.glob("teardown-*.json")
            assert record.stat().st_mode & 0o777 == 0o600
            assert json.loads(record.read_text())["inventory"]["pv"][0]["handle"] == "d-mine"
        if case in ("interrupted", "error"):
            saved = yaml.safe_load((work / "state.yml").read_text())
            pending = saved.pop("pending_ros_delete")
            assert saved == state and pending["id"] == pending["kind"] == opts["teardown_target"]
            for target in (opts["teardown_target"], "both"):
                retry = subprocess.run([*result.args[:-1], json.dumps(dict(opts, teardown_target=target))],
                                       cwd=work, env=env, text=True, capture_output=True, timeout=60)
                assert retry.returncode and "Review pending_ros_delete" in retry.stdout, retry.stdout[-1200:]
                assert log.read_text().splitlines() == expected
        elif case == "preview" or not success:
            assert yaml.safe_load((work / "state.yml").read_text()) == state
        print(case, "OK", flush=True)


# Keep the documented no-argument run and CI shards in sync.
groups = yaml.safe_load((root / ".github/workflows/lint.yml").read_text())["jobs"]["maintenance-scope"]["strategy"]["matrix"]["cases"]
cases = [case for group in groups for case in group.split()]
assert len(cases) == len(set(cases)) and cases
for scenario in sys.argv[1:] or cases:
    assert scenario in cases, scenario
    run(scenario)
