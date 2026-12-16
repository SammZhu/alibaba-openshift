"""Exercise lifecycle gates with the actual Ansible tasks and a local oc double."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]

with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"],
               ANSIBLE_LOCAL_TEMP=tmp + "/local", ANSIBLE_REMOTE_TEMP=tmp + "/remote")
    oc = work / "oc"
    oc.write_text('''#!/usr/bin/env python3
import json, sys
from pathlib import Path
file = Path(__file__).with_name("cr.json")
args = sys.argv[3:]
if args[0] == "-n":
    assert args[1:3] == ["kube-system","get"] and "--ignore-not-found" in args
    if (file.parent / "held").exists():
        print("deployment.apps/csi-disk-controller")
elif args[0] == "get" and args[1].startswith("storageclasses"):
    print((file.parent / "classes").read_text())
elif args[0] == "get":
    if file.exists():
        print(file.read_text())
    else:
        assert "--ignore-not-found" in args
elif args[0] == "patch":
    data = json.load(sys.stdin)
    assert data["metadata"]["resourceVersion"] == "42"
    assert data["spec"] == json.loads(file.read_text())["spec"]
    assert args[-2:] == ["-o", "json"]
    print(file.read_text())
    if (file.parent / "replacement").exists():
        cr = json.loads(file.read_text())
        cr["metadata"]["uid"] = "new"
        file.write_text(json.dumps(cr))
elif args[0] == "delete":
    assert args[1] == "--raw=/apis/csi.alibabacloud.com/v1alpha1/alibabacloudcsidrivers/cluster"
    opts = json.load(sys.stdin)
    assert opts["preconditions"] == {"uid":"owner","resourceVersion":"42"}
    assert opts["propagationPolicy"] == "Background"
    file.unlink()
else:
    raise SystemExit(1)
''')
    oc.chmod(0o755)
    book = work / "test.yml"
    book.write_text("- hosts: localhost\n  gather_facts: false\n  tasks:\n    - include_tasks: " +
                    str(root / "ansible/tasks/csi_lifecycle.yml") + "\n")
    cr = {"metadata":{"uid":"owner","generation":5,"resourceVersion":"42"},
          "spec":{"disk":{"enabled":False},"nas":{"enabled":False}},
          "status":{"observedGeneration":5,"conditions":[{"type":"Degraded","status":"False"},
                    {"type":"Available","status":"True","reason":"Disabled"},{"type":"Progressing","status":"False"}]}}
    (work / "classes").write_text('{"items":[]}')
    def check(ok, **opts):
        path = work / "cr.json"
        path.write_text(json.dumps(cr))
        args = dict(kubeconfig_file="/unused", csi_action="uninstall",
                    csi_managed=False, csi_confirm_uid="owner", csi_lifecycle_retries=1, csi_lifecycle_delay=1)
        args.update(opts)
        result = subprocess.run(["ansible-playbook", "-i", "localhost,", "-c", "local", str(book),
                                 "-e", json.dumps(args)], cwd=work, env=env,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        assert (result.returncode == 0) == ok, result.stdout
        assert path.exists() != (ok and args["csi_action"] == "uninstall"), result.stdout
    check(False)
    cr["metadata"]["finalizers"]=["csi.alibabacloud.com/storage-protection"]
    check(True, csi_action="inspect")
    check(True, csi_action="configure", csi_managed=True, csi_disk_enabled=False, csi_nas_enabled=False)
    check(False, csi_managed=True)
    check(False, csi_confirm_uid="different")
    cr["spec"]["nas"]["enabled"]=True
    check(False)
    cr["spec"]["nas"]["enabled"]=False
    cr["status"]["observedGeneration"]=4
    check(False)
    cr["status"]["observedGeneration"]=5
    cr["status"]["conditions"][0]["status"]="True"
    check(False)
    cr["status"]["conditions"][0]["status"]="False"
    configure = dict(csi_action="configure", csi_managed=True, csi_disk_enabled=False, csi_nas_enabled=False)
    cr["spec"]["disk"]["enabled"] = True
    check(False, **dict(configure, csi_disk_enabled=True))
    cr["status"]["conditions"][1]["reason"] = "Enabled"
    check(True, **dict(configure, csi_disk_enabled=True))
    cr["spec"]["disk"]["enabled"] = False
    for reason in ("AsExpected", "Draining", "Enabled"):
        cr["status"]["conditions"][1]["reason"] = reason
        check(False)
        check(False, **configure)
    cr["status"]["conditions"][1]["reason"] = "Disabled"
    for i, status in [(1,"False"), (2,"True")]:
        cond = cr["status"]["conditions"][i]
        old, cond["status"] = cond["status"], status
        check(False)
        check(False, **configure)
        cond["status"] = old
    cr["status"]["conditions"][1]["status"]="False"
    check(False, **dict(configure, csi_lifecycle_retries=0))
    cr["status"]["conditions"][1]["status"]="True"
    for path in ("replacement","held"):
        (work / path).touch()
        check(False, **configure)
        if path == "held":
            check(False)
        (work / path).unlink()
    owner = {"uid":"owner"}
    item = {"kind":"VolumeSnapshotClass","metadata":{"name":"snapshot","ownerReferences":[owner]},
            "driver":"diskplugin.csi.alibabacloud.com"}
    (work / "classes").write_text(json.dumps({"items":[item]}))
    check(False)
    owner["uid"]="other"
    (work / "classes").write_text(json.dumps({"items":[item]}))
    check(True)
print("CSI lifecycle checks passed")
