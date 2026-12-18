"""Pure, fail-closed parsers for read-only OpenShift inventory."""
import json
import re
from collections import Counter

WRITES = {"create", "update", "patch", "delete", "deletecollection", "*"}
CSI = "alibabacloudcsidrivers.csi.alibabacloud.com"
CAPA = {"alibabacloudcontrolplanes.controlplane.cluster.x-k8s.io"}
CAPA.update("alibabacloud" + k + ".infrastructure.cluster.x-k8s.io"
            for k in ("clusters", "machines", "clustertemplates", "machinetemplates"))
KEYS = {"csv", "sub", "plans", "og", "crd", "role", "cr", "rb", "crb"}


def fixed(version):
    match = re.fullmatch(r"4\.20\.([1-9][0-9]*)", str(version))
    return bool(match and int(match[1]) >= 50)


def completed(cv):
    status = cv["status"]
    version = status["desired"]["version"]
    history = status["history"][0]
    return history["state"] == "Completed" and history["version"] == version and fixed(version)


def items(doc):
    if (not isinstance(doc["items"], list) or doc.get("metadata", {}).get("continue")
            or doc.get("metadata", {}).get("remainingItemCount")):
        raise ValueError("incomplete inventory")
    return doc["items"]


def matches(rule, api, verbs):
    resource, group = api.split(".", 1)
    return (bool(set(rule.get("apiGroups", [])) & {"*", group})
            and bool(set(rule["resources"]) & {"*", resource}) and bool(set(rule["verbs"]) & verbs))


def sensitive(rule):
    return (any(matches(rule, key, WRITES) for key in CAPA)
            or matches(rule, "machines.cluster.x-k8s.io", WRITES)
            or matches(rule, "secrets.", WRITES | {"get", "list", "watch"})
            or matches(rule, "pods.", {"create", "*"})
            or matches(rule, "pods/exec.", {"create", "*"})
            or matches(rule, "rolebindings.rbac.authorization.k8s.io", WRITES)
            or any(matches(rule, k + ".apps", WRITES)
                   for k in ("deployments", "daemonsets", "replicasets", "statefulsets")))


def includes_client(subject, scope):
    kind, name = subject.get("kind"), subject.get("name")
    return ((kind == "ServiceAccount" and name == "caworkers-client"
             and subject.get("namespace", scope) == "capa-system") or
            (kind == "User" and name == "system:serviceaccount:capa-system:caworkers-client") or
            (kind == "Group" and name in {"system:serviceaccounts:capa-system",
                                          "system:authenticated", "system:serviceaccounts"}))


def client_risk(rule):
    if not rule.get("resources"):
        return False
    if sensitive(rule) or set(rule["verbs"]) & {"bind", "escalate", "impersonate", "approve", "*"}:
        return True
    return any(matches(rule, key, WRITES) for key in (
        "serviceaccounts/token.", "serviceaccounts.", "pods/attach.", "pods/ephemeralcontainers.",
        "nodes.", "nodes/proxy.", "pods.", "pods/eviction.", "jobs.batch", "cronjobs.batch",
        "clusterrolebindings.rbac.authorization.k8s.io", "roles.rbac.authorization.k8s.io",
        "clusterroles.rbac.authorization.k8s.io", "certificatesigningrequests.certificates.k8s.io",
        "certificatesigningrequests/approval.certificates.k8s.io", "machinedeployments.cluster.x-k8s.io",
        "clusters.cluster.x-k8s.io", "machinesets.cluster.x-k8s.io", CSI))


def writes_api(rule, api):
    # Include status, scale, finalizers and wildcard subresources.
    plural, group = api.split(".", 1)
    return (bool(set(rule.get("apiGroups", [])) & {"*", group})
            and bool(set(rule.get("verbs", [])) & WRITES)
            and any(r.split("/", 1)[0] in {plural, "*"} for r in rule.get("resources", [])))


def audit(cv, config, results, ns):
    data = {r["item"]["key"]: items(json.loads(r["stdout"])) for r in results}
    if set(data) != KEYS or len(results) != len(KEYS):
        raise ValueError("missing inventory")
    issues = Counter()
    stats = Counter({key: len(value) for key, value in data.items()})
    if not completed(cv):
        issues["version_pending_or_unreviewed"] += 1
    aggregation = config.get("spec", {}).get("features", {}).get("roleAggregation", {})
    if config.get("metadata", {}).get("name") != "cluster" or aggregation.get("disable") is not True:
        issues["aggregation_not_explicitly_disabled"] += 1
    if aggregation.get("enableAPIs"):
        issues["aggregation_exceptions"] += len(aggregation["enableAPIs"])
    scopes = {obj["metadata"]["name"]: obj["spec"]["scope"] for obj in data["crd"]}
    for key, scope in {**dict.fromkeys(CAPA, "Namespaced"), CSI: "Cluster"}.items():
        if key in scopes and scopes[key] != scope:
            issues["unexpected_platform_scope"] += 1
    owned = {}
    for csv in data["csv"]:
        if "olm.copiedFrom" in csv["metadata"].get("labels", {}) or csv.get("status", {}).get("reason") == "Copied":
            continue
        for crd in csv["spec"].get("customresourcedefinitions", {}).get("owned", []):
            name = crd["name"]
            if scopes.get(name) not in ("Namespaced", "Cluster"):
                issues["unknown_owned_scope"] += 1
            if name in CAPA:
                issues["capa_draft_installed"] += 1
            if name == CSI:
                stats["csi_olm_owners"] += 1
            owned[name] = scopes.get(name)
    for plan in data["plans"]:
        phase = plan.get("status", {}).get("phase")
        if phase == "RequiresApproval":
            stats["pending_approval"] += 1
        elif phase == "Failed":
            stats["failed_install_plans"] += 1
    for sub in data["sub"]:
        package = sub["spec"]["name"]
        if package == "alibaba-cloud-csi-operator":
            stats["csi_olm_subscriptions"] += 1
        if package == "cluster-api-provider-alibabacloud":
            issues["capa_draft_subscription"] += 1
        if sub["spec"].get("installPlanApproval") != "Manual":
            if package in {"redhat-oadp-operator", "alibaba-cloud-csi-operator"}:
                stats["automatic_platform_subscriptions"] += 1
            stats["automatic_subscriptions"] += 1
    stats["all_namespace_groups"] = sum(not g["spec"].get("targetNamespaces") and
                                        not g["spec"].get("selector") for g in data["og"])
    stats["owned_apis"] = len(owned)
    targets = {**owned, **dict.fromkeys(CAPA, "Namespaced"), CSI: "Cluster"}
    roles = {}
    for kind in ("cr", "role"):
        for role in data[kind]:
            meta = role["metadata"]
            name = meta["name"]
            rules = role.get("rules") or []
            roles[(meta["namespace"] if kind == "role" else "", name)] = rules
            if kind != "cr":
                continue
            aggregated = name in ("admin", "edit", "view") or any(
                "aggregate-to-" in k and v == "true" for k, v in meta.get("labels", {}).items())
            if aggregated and any(writes_api(rule, api) for api in targets for rule in rules):
                issues["aggregated_or_effective_writes"] += 1
    for kind in ("rb", "crb"):
        for binding in data[kind]:
            ref = binding["roleRef"]
            scope = binding["metadata"]["namespace"] if kind == "rb" else ""
            rules = roles.get((scope if ref["kind"] == "Role" else "", ref["name"]))
            if not binding.get("subjects"):
                continue
            client = any(includes_client(subject, scope) for subject in binding["subjects"])
            dedicated = (not scope and ref["kind"] == "ClusterRole" and
                         ref["name"] == "alibaba-openshift-worker-client" and
                         binding["metadata"]["name"] == "alibaba-openshift-worker-client")
            if client and (rules is None or (not dedicated and any(client_risk(r) for r in rules))):
                issues["worker_client_extra_grants"] += 1
            if rules is None:
                stats["unresolved_bindings"] += 1
                if scope in ("", ns):
                    issues["unresolved_protected_binding"] += 1
                continue
            if scope in ("", ns) and any(sensitive(r) for r in rules):
                stats["worker_sensitive_bindings"] += 1
                if scope == ns:
                    issues["worker_local_grants"] += 1
                elif ref["name"] in ("edit", "admin") or any(s.get("name") in ("system:authenticated", "system:unauthenticated",
                                             "system:serviceaccounts", "system:anonymous")
                         for s in binding["subjects"]):
                    issues["broad_worker_grants"] += 1
            for api, level in targets.items():
                if level == "Cluster" and scope:
                    continue
                if any(writes_api(rule, api) for rule in rules):
                    stats["csi_write_grants" if api == CSI else
                          "capa_write_grants" if api in CAPA else "other_owned_write_grants"] += 1
                    if ref["name"] in ("edit", "admin", "view"):
                        issues["bound_user_role_writes"] += 1
                    if any(s.get("name") in ("system:authenticated", "system:unauthenticated",
                                             "system:serviceaccounts", "system:anonymous")
                           for s in binding["subjects"]):
                        issues["broad_write_grants"] += 1
    return {"passed": not issues, "findings": dict(issues), "counts": dict(stats)}


class FilterModule:
    def filters(self):
        return dict(olm_fixed=fixed, olm_completed=completed, platform_security=audit)
