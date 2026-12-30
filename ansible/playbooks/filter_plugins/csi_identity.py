"""Pure CSI migration contract. Return only allowlisted fields or fixed diagnostics."""
from ansible.errors import AnsibleFilterError


def require(ok):
    if not ok:
        raise AnsibleFilterError("CSI owner, approved scope, image or credential binding mismatch")


def transition(cr, components, identity, action):
    meta, spec = cr["metadata"], cr["spec"]
    require(meta["name"] == "cluster" and meta["uid"] and not meta.get("deletionTimestamp")
            and "csi.alibabacloud.com/storage-protection" in meta.get("finalizers", [])
            and not spec.get("extraEnv") and spec.get("imageTag", "v1.35.3") == "v1.35.3"
            and not spec.get("oss", {}).get("enabled"))
    enabled = {"csi-" + driver + "-" + service for driver in ("disk", "nas")
               if spec.get(driver, {}).get("enabled") for service in ("controller", "node")}
    require(enabled and enabled == set(components))
    if "csi-disk-controller" in enabled:
        require(components["csi-disk-controller"].get("snapshots", False)
                == spec["disk"].get("snapshot", {}).get("enabled", False))
    old = spec["auth"].get("oidc")
    prepared, active = dict(identity, phase="Prepare"), dict(identity, phase="Active")
    require(old in (None, prepared, active))
    if action == "prepare":
        require(old != active)
        desired = prepared
    elif action in ("preflight", "apply"):
        require(old in (prepared, active))
        desired = active if action == "apply" else old
    else:
        require(action == "rollback")
        desired = None
    patch = []
    if desired != old:
        patch = [dict(op="test", path="/metadata/"+k, value=meta[k]) for k in ("uid", "resourceVersion")]
        path = "/spec/auth/oidc"
        patch.append(dict(op="add", path=path, value=desired) if desired else dict(op="remove", path=path))
    return dict(patch=patch, desired=desired, uid=meta["uid"], generation=meta["generation"])


def ready(cr, change):
    meta, status = cr["metadata"], cr.get("status", {})
    conditions = {c["type"]: c["status"] for c in status.get("conditions", [])}
    return (meta["uid"] == change["uid"] and not meta.get("deletionTimestamp")
            and meta["generation"] == change["generation"] + int(bool(change["patch"]))
            and cr["spec"]["auth"].get("oidc") == change["desired"]
            and status.get("observedGeneration") == meta["generation"]
            and conditions.get("Available") == "True" and conditions.get("Degraded") == "False"
            and conditions.get("Progressing") == "False")


def operator_ready(deployment, image):
    meta, spec, status = (deployment[k] for k in ("metadata", "spec", "status"))
    return (not meta.get("deletionTimestamp") and not meta.get("ownerReferences")
            and not any(k.startswith("olm.") for k in meta.get("labels", {}))
            and status["observedGeneration"] == meta["generation"] and spec["replicas"] > 0
            and all(status.get(k) == spec["replicas"] for k in ("readyReplicas", "updatedReplicas", "replicas"))
            and [c["image"] for c in spec["template"]["spec"]["containers"] if c["name"] == "manager"] == [image])


def workload(obj, target, change):
    meta = obj["metadata"]
    name = target["component"]
    require(meta["name"] == name and meta["namespace"] == "kube-system" and not meta.get("deletionTimestamp")
            and [r["uid"] for r in meta["ownerReferences"] if r.get("controller")] == [change["uid"]])
    pod = obj["spec"]["template"]["spec"]
    plugin, = [c for c in pod["containers"] if c["name"] == "csi-plugin"]
    env = {e["name"]: e.get("value") for e in plugin["env"]}
    identity = change["desired"]
    sources = [v for v in pod["volumes"] if v["name"] == "csi-oidc"]
    if not identity or identity["phase"] != "Active":
        require(pod["serviceAccountName"] == "alibaba-cloud-csi-sa" and not sources
                and not any(k.startswith("ALIBABA_CLOUD_OIDC_") for k in env))
        return True
    require(pod["serviceAccountName"] == name and len(sources) == 1 and not plugin.get("envFrom")
            and plugin["image"] == "registry.cn-hangzhou.aliyuncs.com/acs/csi-plugin@" + identity["pluginDigest"])
    require(sources[0]["projected"]["sources"] == [dict(serviceAccountToken=dict(
        audience=target["audience"], expirationSeconds=3600, path="token"))])
    mounts = [(c["name"], m["mountPath"], m.get("readOnly")) for c in pod["containers"]
              for m in c.get("volumeMounts", []) if m["name"] == "csi-oidc"]
    require(mounts == [("csi-plugin", "/var/run/oidc", True)])
    expected = dict(target["env"], ALIBABA_CLOUD_STS_REGION=identity["stsRegion"],
                    ALIBABA_CLOUD_VPC_ENDPOINT_ENABLED=str(identity["vpc"]).lower(),
                    ALIBABA_CLOUD_ECS_METADATA_DISABLED="true", ALIBABA_CLOUD_CLI_PROFILE_DISABLED="true",
                    ALIBABA_CLOUD_CREDENTIALS_FILE="/var/run/oidc/no-profile",
                    ALIBABA_CLOUD_ACK_ADDON_TOKEN_PATH="/var/run/oidc/no-addon")
    require(len(env) == len(plugin["env"]) and {k: v for k, v in env.items() if k.startswith("ALIBABA_CLOUD_")} == expected
            and not {"ACCESS_KEY_ID", "ACCESS_KEY_SECRET", "RAM_ROLE_TOKEN"}.intersection(env)
            and ("-disk-" not in name or env.get("DISK_AD_CONTROLLER") == "true"))
    return True


class FilterModule:
    def filters(self):
        return dict(csi_transition=transition, csi_identity_ready=ready, csi_workload=workload,
                    csi_operator_ready=operator_ready)
