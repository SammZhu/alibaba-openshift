"""Pure Phase 08 Deployment checks and narrowly scoped JSON Patch generation."""
from copy import deepcopy
import hashlib
import json
import re

from ansible.errors import AnsibleFilterError

MARK = "capa.openshift.io/oidc-transition"
MANAGER = "capa-controller-manager"
SECRET = "alibaba-creds"
ROOT = "/spec/template/spec"
CONTAINER = ROOT + "/containers/0"
MOUNT = dict(name="capa-oidc", mountPath="/var/run/oidc", readOnly=True)
VOLUME = dict(name="capa-oidc", projected=dict(defaultMode=420, sources=[
    dict(serviceAccountToken=dict(path="token", audience="sts.aliyuncs.com", expirationSeconds=3600))]))


def check(condition):
    if not condition:
        raise AnsibleFilterError("Unexpected CAPA ownership, image, credential source or template drift")


def legacy_safe(deployment):
    if not deployment:
        return True
    meta = deployment["metadata"]
    pod = deployment["spec"]["template"]["spec"]
    return (MARK not in meta.get("annotations", {}) and
            not any(v["name"] == MOUNT["name"] for v in pod.get("volumes", [])) and
            not any(e["name"].startswith("ALIBABA_CLOUD_OIDC_")
                    for c in pod["containers"] for e in c.get("env", [])))


def worker_ready(deployment, target, candidate, namespace):
    """Validate the live contract without fetching the rollback Secret."""
    meta, spec, status = (deployment[k] for k in ("metadata", "spec", "status"))
    pod = spec["template"]["spec"]
    c = pod["containers"][0]
    args = c.get("args", [])
    flags = [arg for arg in args if arg.lstrip("-").startswith("worker-namespace")]
    check((not flags and namespace == "capa-workers") or flags == ["--worker-namespace=" + namespace])
    n = spec["replicas"]
    env = [dict(name=k, value=v) for k, v in sorted(
        dict(target["env"], ALIBABA_CLOUD_STS_ENDPOINT=target["sts_endpoint"]).items())]
    check(meta["name"] == MANAGER and meta["namespace"] == "capa-system"
          and re.fullmatch(r"(explicit|implicit)-[a-f0-9]{64}", meta.get("annotations", {}).get(MARK, ""))
          and not meta.get("deletionTimestamp") and not spec.get("paused")
          and status["observedGeneration"] == meta["generation"] and n > 0
          and all(status.get(k) == n for k in ("updatedReplicas", "replicas", "readyReplicas", "availableReplicas"))
          and pod["serviceAccountName"] == MANAGER and len(pod["containers"]) == 1
          and not pod.get("initContainers") and pod.get("automountServiceAccountToken", True)
          and c["name"] == "manager" and c["command"] == ["/manager"]
          and c["image"] == candidate and c.get("env") == env and not c.get("envFrom")
          and len(pod["volumes"]) == len(c["volumeMounts"]) == 2
          and pod["volumes"][0]["secret"]["secretName"] == "capa-webhook-server-cert"
          and c["volumeMounts"][0]["name"] == pod["volumes"][0]["name"] == "cert"
          and pod["volumes"][1] == VOLUME and c["volumeMounts"][1] == MOUNT)
    return True


def transition(deployment, target, previous, candidate, secret_revision, action):
    """Reconstruct the old template in memory. Store no template or secret in annotations."""
    meta = deployment["metadata"]
    spec = deployment["spec"]
    check(meta["name"] == MANAGER and meta["namespace"] == "capa-system"
          and not meta.get("ownerReferences") and not meta.get("deletionTimestamp")
          and not any(k.startswith("olm.") or k.startswith("operators.coreos.com/")
                      for k in meta.get("labels", {}))
          and not spec.get("paused") and spec["replicas"] > 0 and secret_revision)
    annotations = meta.get("annotations", {})
    active = MARK in annotations
    template = deepcopy(spec["template"])
    pod = template["spec"]
    check(pod["serviceAccountName"] == MANAGER and len(pod["containers"]) == 1
          and not pod.get("initContainers") and pod.get("automountServiceAccountToken", True))
    c = pod["containers"][0]
    check(c["name"] == "manager" and c["command"] == ["/manager"])
    env = [dict(name=k, value=v) for k, v in sorted(
        dict(target["env"], ALIBABA_CLOUD_STS_ENDPOINT=target["sts_endpoint"]).items())]
    if active:
        check(c["image"] == candidate and c.get("env") == env and not c.get("envFrom")
              and pod["volumes"][-1] == VOLUME and c["volumeMounts"][-1] == MOUNT)
        c["image"] = previous
        del c["env"]
        pod["volumes"].pop()
        c["volumeMounts"].pop()
        ref = dict(name=SECRET)
        if annotations[MARK].startswith("explicit-"):
            ref["optional"] = False
        c["envFrom"] = [dict(secretRef=ref)]
    check(c["image"] == previous and not c.get("env")
          and c.get("envFrom") in ([dict(secretRef=dict(name=SECRET))],
                                   [dict(secretRef=dict(name=SECRET, optional=False))])
          and [v["name"] for v in pod["volumes"]] == ["cert"]
          and pod["volumes"][0]["secret"]["secretName"] == "capa-webhook-server-cert"
          and [v["name"] for v in c["volumeMounts"]] == ["cert"])
    binding = [meta["uid"], secret_revision, template, candidate, env, target["issuer"]]
    fingerprint = hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest()
    marker = ("explicit-" if "optional" in c["envFrom"][0]["secretRef"] else "implicit-") + fingerprint
    check(not active or annotations[MARK] == marker)
    desired = action == "apply"
    patch = []
    if action in ("apply", "rollback") and desired != active:
        patch = [dict(op="test", path="/metadata/" + key, value=meta[key]) for key in ("uid", "resourceVersion")]
        path = "/metadata/annotations/" + MARK.replace("/", "~1")
        if desired:
            if "annotations" not in meta:
                patch.append(dict(op="add", path="/metadata/annotations", value={}))
            patch.extend([dict(op="add", path=path, value=marker),
                          dict(op="replace", path=CONTAINER + "/image", value=candidate),
                          dict(op="remove", path=CONTAINER + "/envFrom"),
                          dict(op="add", path=CONTAINER + "/env", value=env),
                          dict(op="add", path=CONTAINER + "/volumeMounts/-", value=MOUNT),
                          dict(op="add", path=ROOT + "/volumes/-", value=VOLUME)])
        else:
            patch.extend([dict(op="remove", path=path),
                          dict(op="replace", path=CONTAINER + "/image", value=previous),
                          dict(op="remove", path=CONTAINER + "/env"),
                          dict(op="add", path=CONTAINER + "/envFrom", value=c["envFrom"]),
                          dict(op="remove", path=CONTAINER + "/volumeMounts/1"),
                          dict(op="remove", path=ROOT + "/volumes/1")])
    return dict(active=active, patch=patch, fingerprint=fingerprint)


class FilterModule:
    def filters(self):
        return {"capa_worker_ready": worker_ready, "capa_transition": transition, "capa_legacy_safe": legacy_safe}
