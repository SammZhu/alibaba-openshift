"""Pure reducers. Export only known booleans and counters, never object fields."""
from datetime import datetime, timezone
from collections import Counter


def ready(obj, daemon=False):
    if not obj or obj["metadata"].get("deletionTimestamp"):
        return False
    status = obj.get("status", {})
    if status.get("observedGeneration") != obj["metadata"]["generation"]:
        return False
    if daemon:
        count = status.get("desiredNumberScheduled")
        fields = ("currentNumberScheduled", "updatedNumberScheduled", "numberReady", "numberAvailable")
        if status.get("numberMisscheduled", 0):
            return False
    else:
        count = obj["spec"]["replicas"]
        fields = ("replicas", "updatedReplicas", "availableReplicas", "readyReplicas")
    return type(count) is int and count > 0 and all(status.get(k) == count for k in fields)


def image_ok(obj, pods, container, ref):
    if not obj:
        return False
    spec = obj["spec"]
    labels = spec["selector"]["matchLabels"]
    if not labels or [c["image"] for c in spec["template"]["spec"]["containers"] if c["name"] == container] != [ref]:
        return False
    live = [p for p in pods["items"] if not p["metadata"].get("deletionTimestamp") and
            labels.items() <= p["metadata"].get("labels", {}).items()]
    digest = ref.split("@")[1]
    for pod in live:
        matches = [c for c in pod.get("status", {}).get("containerStatuses", []) if c["name"] == container]
        if len(matches) != 1 or not matches[0].get("ready") or matches[0].get("imageID", "").split("@")[-1] != digest:
            return False
    return len(live) == spec["replicas"] > 0


def backend(driver, key, enabled, dep, ds, tag):
    if driver.get("spec", {}).get(key, {}).get("enabled") is not enabled:
        return False
    if not enabled:
        return not dep and not ds
    for obj in (dep, ds):
        if not ready(obj, obj is ds):
            return False
        refs = obj["metadata"].get("ownerReferences", [])
        if [r["uid"] for r in refs if r.get("controller")] != [driver["metadata"]["uid"]]:
            return False
        containers = obj["spec"]["template"]["spec"]["containers"]
        if [c["image"] for c in containers if c["name"] == "csi-plugin"] != [
                "registry.cn-hangzhou.aliyuncs.com/acs/csi-plugin:" + tag]:
            return False
    return True


def old(obj, threshold, field="creationTimestamp"):
    stamp = obj["metadata"].get(field)
    if not stamp:
        return field == "creationTimestamp"
    return (datetime.now(timezone.utc) - datetime.fromisoformat(stamp.replace("Z", "+00:00"))).total_seconds() >= threshold


def worker_counts(objects, nodes):
    _, _, pools, sets, machines, _ = objects
    desired = {d["metadata"]["uid"]: d["spec"]["replicas"] for d in pools["items"]}
    owners = {s["metadata"]["uid"]: next(r["uid"] for r in s["metadata"]["ownerReferences"] if r.get("controller"))
              for s in sets["items"]}
    counts = Counter()
    seen = set()
    for m in machines["items"]:
        parent = next(r["uid"] for r in m["metadata"]["ownerReferences"] if r.get("controller"))
        counts[owners[parent]] += 1
        ref = m.get("status", {}).get("nodeRef", {})
        match = [n for n in nodes if n.get("spec", {}).get("providerID") == m["spec"]["providerID"]]
        if len(match) != 1:
            return False
        n = match[0]
        meta = n["metadata"]
        if (meta.get("deletionTimestamp") or meta["name"] != ref.get("name") or meta["uid"] in seen
                or ref.get("uid", meta["uid"]) != meta["uid"]
                or [c["status"] for c in n.get("status", {}).get("conditions", []) if c["type"] == "Ready"] != ["True"]):
            return False
        seen.add(meta["uid"])
    return all(counts[k] == v for k, v in desired.items()) and all(
        d.get("status", {}).get("readyReplicas", 0) == d["spec"]["replicas"] for d in pools["items"])


def platform_health(rows, refs, config, inventory, verified):
    data = {r["item"]["key"]: r["stdout"] for r in rows}
    import json
    data = {k: json.loads(v) if v.strip() else {} for k, v in data.items()}
    result = {k: ready(data[k]) for k in ("core", "capa", "operator")}
    driver = data["driver"]
    status = driver.get("status", {})
    conditions = status.get("conditions", [])
    result["csi"] = (bool(driver) and not driver["metadata"].get("deletionTimestamp")
                     and status.get("observedGeneration") == driver["metadata"]["generation"]
                     and "csi.alibabacloud.com/storage-protection" in driver["metadata"].get("finalizers", [])
                     and all([c.get("status") for c in conditions if c["type"] == key] == [value]
                             for key, value in [("Available", "True"), ("Progressing", "False"), ("Degraded", "False")])
                     and [c.get("reason") for c in conditions if c["type"] == "Available"] == ["Enabled"])
    for key in ("disk", "nas"):
        result[key] = backend(driver, key, config[key], data[key], data[key+"_node"], config["tag"])
    result["ccm"] = ready(data["ccm"]) if config["ccm"] else not data["ccm"]
    for key, ref in refs.items():
        name = "cloud-controller-manager" if key == "ccm" else "manager"
        result[key+"_digest"] = image_ok(data[key], data[key+"_pods"], name, ref)
    nodes = data["nodes"]["items"]
    result["ecs_ownership"] = verified
    result["workers"] = bool(verified and inventory and worker_counts(inventory, nodes))
    threshold = int(config["seconds"])
    if threshold <= 0:
        raise ValueError("Invalid observation threshold")
    result["stuck_deletions"] = sum(old(m, threshold, "deletionTimestamp") for group in inventory[4:] for m in group["items"])
    result["pending_claims"] = sum(p.get("status", {}).get("phase") == "Pending" and old(p, threshold)
                                   for p in data["claims"]["items"])
    pvs = {p["metadata"]["name"] for p in data["volumes"]["items"]}
    names = {n["metadata"]["name"] for n in nodes}
    result["stale_attachments"] = sum(
        old(a, threshold, "deletionTimestamp") or
        (old(a, threshold) and (a["spec"]["nodeName"] not in names or
         a["spec"]["source"].get("persistentVolumeName") not in pvs or not a.get("status", {}).get("attached")))
        for a in data["attachments"]["items"] if a["spec"]["attacher"] in
        ("diskplugin.csi.alibabacloud.com", "nasplugin.csi.alibabacloud.com"))
    result["healthy"] = all(v if isinstance(v, bool) else v == 0 for v in result.values())
    return result


class FilterModule:
    def filters(self):
        return dict(platform_health=platform_health)
