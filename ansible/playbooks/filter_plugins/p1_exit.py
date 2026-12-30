"""Validate the complete P1 removal set before issuing any Kubernetes deletes."""
import json
import re

from ansible.errors import AnsibleFilterError


def require(ok, message):
    if not ok:
        raise AnsibleFilterError(message)


def missing(result, code):
    """Require an explicit CLI error code, never a substring of a diagnostic."""
    text = result.get("stderr", "") + "\n" + result.get("stdout", "")
    text = re.sub(r"\x1b\[[0-9;]*m", "", text).strip()
    if result.get("rc", 0) == 0:
        return False
    if text == code:
        return True
    codes = re.findall(r"(?im)^\s*(?:ErrorCode|Error Code|Code)\s*:\s*([\w.-]+)\s*$", text)
    # ossutil 2 terminates the structured Error Code line with a period.
    return codes == [code] or (code in ("NoSuchBucket", "NoSuchBucketPolicy", "NoSuchKey", "NoSuchLifecycleConfiguration") and codes == [code + "."])


def removal_set(results, pods, namespace, cluster, issuer, image):
    label = "oidc-p1-cluster"
    app = "p1-issuer"
    controller = {"Deployment": "apps/v1", "Route": "route.openshift.io/v1"}
    resources = {"Pod": "pods", "Route": "routes", "Service": "services",
                 "ConfigMap": "configmaps", "Deployment": "deployments",
                 "ServiceAccount": "serviceaccounts"}
    selected = []
    for pod in pods:
        name = pod["metadata"]["name"]
        sa = pod["spec"].get("serviceAccountName")
        if sa not in ("probe", "denied") and not name.startswith("oidc-p1-"):
            continue
        require(sa in ("probe", "denied") and
                re.fullmatch("oidc-p1-" + sa + "-[a-z0-9]+", name) and
                [c["name"] for c in pod["spec"]["containers"]] == ["probe"],
                "Unknown Pod uses a reserved identity or name")
        selected.append(("Pod", name, pod))
    for record in results:
        if record["stdout"]:
            selected.append((record["item"]["kind"], record["item"]["name"],
                             json.loads(record["stdout"])))
    plan = []
    for kind, name, obj in selected:
        meta = obj["metadata"]
        version = controller.get(kind, "v1")
        require(obj["kind"] == kind and obj["apiVersion"] == version and
                meta["name"] == name and meta["namespace"] == namespace and
                meta.get("labels", {}).get(label) == cluster and
                not meta.get("ownerReferences") and not meta.get("deletionTimestamp"),
                "Refuse foreign or terminating " + kind + "/" + name)
        require(all(isinstance(meta.get(k), str) and meta[k] for k in ("uid", "resourceVersion")),
                "Missing Kubernetes delete preconditions")
        spec = obj.get("spec", {})
        if kind == "Route":
            require(spec["host"] == issuer.split("/")[2] and spec["to"]["name"] == app and
                    not spec.get("alternateBackends"), "Route target changed")
        if kind == "Service":
            require(spec["type"] == "ClusterIP" and spec["selector"] == {label: cluster, "app": app},
                    "Service selector changed")
        if kind == "Deployment":
            containers = spec["template"]["spec"]["containers"]
            require(spec["selector"]["matchLabels"] == {label: cluster, "app": app} and
                    [(c["name"], c["image"]) for c in containers] == [("publisher", image)],
                    "Deployment identity changed")
        if kind == "ConfigMap":
            require(obj.get("immutable") and
                    json.loads(obj["data"]["discovery.json"])["issuer"] == issuer,
                    "ConfigMap issuer changed")
        prefix = "/apis/" + version if kind in controller else "/api/v1"
        plan.append(dict(kind=kind, name=name,
                         uri=f"{prefix}/namespaces/{namespace}/{resources[kind]}/{name}",
                         uid=meta["uid"], resourceVersion=meta["resourceVersion"]))
    return plan


class FilterModule:
    def filters(self):
        return {"p1_removal_set": removal_set, "p1_missing": missing}
