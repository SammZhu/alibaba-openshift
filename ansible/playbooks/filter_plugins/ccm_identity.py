"""Narrow CCM migration for the installed public-cloud Deployment."""
from copy import deepcopy
import hashlib
import ipaddress
import json
import re

from ansible.errors import AnsibleFilterError

NS = "alibaba-cloud-controller-manager"
SA = "cloud-controller-manager"
MARK = "ccm.openshift.io/oidc-transition"
MOUNT = dict(name="ccm-oidc", mountPath="/var/run/oidc", readOnly=True)
VOLUME = dict(name="ccm-oidc", projected=dict(defaultMode=420, sources=[
    dict(serviceAccountToken=dict(path="token", audience="sts.aliyuncs.com", expirationSeconds=3600))]))


def check(ok):
    if not ok:
        raise AnsibleFilterError("CCM identity, image, network, ownership or rollout mismatch")


def legacy_safe(obj):
    if not obj:
        return True
    pod = obj["spec"]["template"]["spec"]
    return (MARK not in obj["metadata"].get("annotations", {}) and
            all(v["name"] != "ccm-oidc" for v in pod.get("volumes", [])) and
            not any(e["name"].startswith(("CCM_CREDENTIAL_MODE", "ALIBABA_CLOUD_OIDC_"))
                    for c in pod["containers"] for e in c.get("env", [])))


def cloud_config(cm, spec, region, cluster):
    raw = cm["data"]["cloud.conf"]
    config = json.loads(raw)
    g = config["Global"]
    check(set(config) == {"Global"} and set(g) <= {"region", "clusterID", "vpcid", "zoneid", "vswitchid", "routeTableIDs"}
          and g["region"] == region and g["clusterID"] == cluster and g["vpcid"] == spec["vpc_id"]
          and g["zoneid"] and g["vswitchid"] and not cm["metadata"].get("deletionTimestamp")
          and g.get("routeTableIDs", "") == ",".join(spec.get("route_table_ids", [])))
    if spec.get("vswitch_ids"):
        check(g["vswitchid"] in spec["vswitch_ids"])
    return g["vswitchid"]


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def transition(obj, cm, sa, target, spec, previous, candidate, region, cluster, domain, network, action):
    check(action in ("preflight", "stage", "activate", "rollback"))
    cloud_config(cm, spec, region, cluster)
    meta, deploy = obj["metadata"], obj["spec"]
    check(meta["name"] == NS and meta["namespace"] == NS and not meta.get("deletionTimestamp")
          and not meta.get("ownerReferences") and not deploy.get("paused") and deploy["strategy"]["type"] == "Recreate"
          and sa["metadata"]["name"] == SA and not sa["metadata"].get("deletionTimestamp"))
    template = deepcopy(deploy["template"])
    pod = template["spec"]
    check(pod["serviceAccountName"] == SA and len(pod["containers"]) == 1 and not pod.get("initContainers")
          and pod.get("automountServiceAccountToken", True))
    c = pod["containers"][0]
    check(c["name"] == SA and not c.get("args") and not c.get("envFrom"))
    route = bool(spec.get("route_table_ids"))
    command = ["/cloud-controller-manager", "--cloud-config=/etc/kubernetes/cloud-config/cloud.conf",
               "--configure-cloud-routes=" + str(route).lower(), "--leader-elect=true",
               "--leader-elect-resource-namespace=" + NS, "--health-probe-bind-addr=:10258", "-v=2"]
    controllers = ["node"]
    if route:
        check(network["networkType"] not in ("OVNKubernetes", "OpenShiftSDN") and network["networkType"]
              and len(network["clusterNetwork"]) == 1)
        cidr = ipaddress.IPv4Network(network["clusterNetwork"][0]["cidr"])
        check(cidr.prefixlen > 0)
        command.append("--cluster-cidr=" + str(cidr))
        controllers.append("route")
    controllers += [{"clb": "service", "nlb": "nlb"}[x] for x in spec.get("load_balancers", [])]
    extra = ["--controllers=" + ",".join(controllers), "--skip-disable-source-dest-check=true"]
    env = [dict(name="KUBERNETES_SERVICE_HOST", value=f"api-int.{cluster}.{domain}"),
           dict(name="KUBERNETES_SERVICE_PORT", value="6443")]
    projected = [dict(name=k, value=v) for k, v in sorted(dict(
        target["env"], CCM_CREDENTIAL_MODE="oidc", ALIBABA_CLOUD_STS_ENDPOINT=target["sts_endpoint"],
        ALIBABA_CLOUD_STS_REGION=target["sts_endpoint"].split(".")[1]).items())]
    mark = meta.get("annotations", {}).get(MARK)
    replicas = deploy["replicas"]
    if mark is not None:
        check(re.fullmatch("[12]-[a-f0-9]{64}", mark) and replicas in (0, int(mark[0])))
        check(c["image"] == candidate and c["command"] == command + extra and c["env"] == env + projected
              and pod["volumes"][-1] == VOLUME and c["volumeMounts"][-1] == MOUNT)
        c.update(image=previous, command=command, env=env)
        c["volumeMounts"].pop()
        pod["volumes"].pop()
        original = int(mark[0])
    else:
        check(legacy_safe(obj) and replicas in (1, 2))
        original = replicas
    check(c["image"] == previous and c["command"] == command and c["env"] == env
          and [v["name"] for v in pod["volumes"]] == ["host-etc-kube", "cloud-config"]
          and pod["volumes"][1]["configMap"]["name"] == "alibaba-cloud-config"
          and pod["volumes"][0]["hostPath"]["path"] == "/etc/kubernetes"
          and [(m["name"], m["mountPath"], m.get("readOnly")) for m in c["volumeMounts"]] ==
          [("host-etc-kube", "/etc/kubernetes", True), ("cloud-config", "/etc/kubernetes/cloud-config", True)])
    stamp = str(original) + "-" + fingerprint([meta["uid"], cm["metadata"]["uid"], cm["data"], sa["metadata"]["uid"],
                                              template, candidate, target, spec])
    check(mark is None or mark == stamp)
    state = "legacy" if mark is None else ("active" if replicas else "staged")
    desired = state
    if action == "stage":
        check(state != "active")
        desired = "staged"
    if action == "activate":
        check(state != "legacy")
        desired = "active"
    if action == "rollback":
        desired = "legacy"
    patch = []
    if desired != state:
        patch = [dict(op="test", path="/metadata/" + k, value=meta[k]) for k in ("uid", "resourceVersion")]
        path = "/metadata/annotations/" + MARK.replace("/", "~1")
        if desired == "staged":
            if "annotations" not in meta:
                patch.append(dict(op="add", path="/metadata/annotations", value={}))
            patch.append(dict(op="add", path=path, value=stamp))
            c.update(image=candidate, command=command + extra, env=env + projected)
            c["volumeMounts"].append(MOUNT)
            pod["volumes"].append(VOLUME)
        elif desired == "legacy":
            patch.append(dict(op="remove", path=path))
        if desired != "active":
            patch.append(dict(op="replace", path="/spec/template", value=template))
        patch.append(dict(op="replace", path="/spec/replicas", value=0 if desired == "staged" else original))
    return dict(state=state, desired=desired, stamp=stamp, patch=patch)


def ready(obj):
    n = obj["spec"]["replicas"]
    status = obj.get("status", {})
    return (status.get("observedGeneration") == obj["metadata"]["generation"] and
            all(status.get(k, 0) == n for k in ("replicas", "readyReplicas", "updatedReplicas", "availableReplicas")))


def nodes(items, region):
    result = {}
    for node in items:
        provider = node["spec"]["providerID"]
        match = re.fullmatch(r"(?:alicloud://)?" + re.escape(region) + r"\.(i-[a-z0-9]+)", provider)
        check(match and not node["metadata"].get("deletionTimestamp")
              and [c["status"] for c in node["status"]["conditions"] if c["type"] == "Ready"] == ["True"])
        result[match[1]] = node["metadata"]["uid"]
    check(0 < len(items) == len(result) <= 100)
    return result


def services(items, selected):
    for obj in items:
        spec = obj["spec"]
        if spec.get("type") != "LoadBalancer":
            continue
        cls = spec.get("loadBalancerClass")
        annotations = obj["metadata"].get("annotations", {})
        check(not obj["metadata"].get("deletionTimestamp")
              and not annotations.get("service.beta.kubernetes.io/alibaba-cloud-loadbalancer-type")
              and not annotations.get("service.beta.kubernetes.io/class"))
        check((cls is None and "clb" in selected) or (cls == "alibabacloud.com/nlb" and "nlb" in selected))
    return True


class FilterModule:
    def filters(self):
        return dict(ccm_services=services, ccm_transition=transition, ccm_legacy_safe=legacy_safe, ccm_ready=ready,
                    ccm_nodes=nodes, ccm_cloud_config=cloud_config, ccm_fingerprint=fingerprint)
