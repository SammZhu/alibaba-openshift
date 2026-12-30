"""Read only the identity indicators. Never return untrusted workload content."""
from ansible.errors import AnsibleFilterError

CSI = ["csi-" + backend + "-" + part for backend in ("disk", "nas") for part in ("controller", "node")]
NAMES = ["capa", "ccm", "csi"] + CSI


def require(ok):
    if not ok:
        raise AnsibleFilterError("Incomplete lifecycle inventory")


def consumers(data, components, driver=None):
    require(isinstance(data.get("items"), list) and not data.get("metadata", {}).get("continue"))
    subjects = {"capa": ("capa-system", "capa-controller-manager"),
                "ccm": ("alibaba-cloud-controller-manager", "cloud-controller-manager")}
    subjects.update({key: ("kube-system", key) for key in CSI})
    for key, spec in components.items():
        require(key in NAMES)
        subjects[key] = (spec["namespace"], spec["service_account"])
    blocked = set()
    if driver and driver["spec"].get("auth", {}).get("oidc") is not None:
        blocked.update(CSI)
    for obj in data["items"]:
        meta = obj["metadata"]
        ns, name = meta["namespace"], meta["name"]
        kind = obj["kind"]
        require(kind in ("Deployment", "DaemonSet", "Pod"))
        pod = obj["spec"] if kind == "Pod" else obj["spec"]["template"]["spec"]
        sa = pod.get("serviceAccountName", "default")
        containers = pod["containers"] + pod.get("initContainers", []) + pod.get("ephemeralContainers", [])
        require(containers)
        env = [e for c in containers for e in c.get("env", [])]
        projected = any(src.get("serviceAccountToken", {}).get("audience") == "sts.aliyuncs.com"
                        for volume in pod.get("volumes", []) for src in volume.get("projected", {}).get("sources", []))
        oidc = projected or any(e["name"].startswith(("ALIBABA_CLOUD_OIDC_", "CCM_CREDENTIAL_MODE")) for e in env)
        for key, subject in subjects.items():
            named = ns == subject[0] and name == {"capa": "capa-controller-manager",
                                                  "ccm": "alibaba-cloud-controller-manager"}.get(key, key)
            if named and key + ".openshift.io/oidc-transition" in meta.get("annotations", {}):
                blocked.add(key)
            if (named or (ns, sa) == subject) and (oidc or key in CSI and sa == key):
                blocked.add(key)
            if any(e["name"] == "ALIBABA_CLOUD_ROLE_ARN" and e.get("value", "").endswith("-p2-" + key) for e in env):
                blocked.add(key)
    return sorted(blocked.intersection(components or NAMES))


class FilterModule:
    def filters(self):
        return dict(p2_consumers=consumers, p2_role_names=lambda prefix: [prefix + "-p2-" + k for k in NAMES])
