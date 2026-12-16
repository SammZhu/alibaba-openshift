"""Pure checks. Playbooks own all API calls, state and actions."""
import re

PREFIX = "k8s.io/cluster-api-"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def owner(obj, kind, controller=True):
    refs = [o for o in obj["metadata"]["ownerReferences"] if (o.get("controller") is True if controller else o["kind"] == kind)]
    require(len(refs) == 1 and refs[0]["kind"] == kind and refs[0]["uid"], "Invalid " + kind + " owner")
    return refs[0]["uid"]


def worker_inventory(objects, ns, region, vpc, endpoint):
    """Only accept the complete, stable Phase 12 chain in the selected namespace."""
    cluster, infra, pools, sets, machines, resources = objects
    uid = infra["metadata"]["uid"]
    ref = cluster["spec"]["infrastructureRef"]
    require(uid and infra["metadata"]["namespace"] == ns and
            infra["metadata"]["name"] == cluster["metadata"]["name"] == "caworkers" and
            ref["name"] == "caworkers" and ref["kind"] == "AlibabaCloudCluster" and
            owner(infra, "Cluster") == cluster["metadata"]["uid"], "Unbound infrastructure cluster")
    spec = infra["spec"]
    require(spec["region"] == region and spec.get("vpcID", vpc) == vpc and
            spec["controlPlaneEndpoint"]["host"] == endpoint, "Wrong worker region, VPC or endpoint")
    result = dict(uid=uid, namespace=ns, pools={}, workers={})
    pool_uids = set()
    for obj in pools["items"]:
        meta = obj["metadata"]
        name = meta["name"]
        require(re.fullmatch(r"caworkers-[abc]", name) and meta["uid"] and
                meta["namespace"] == ns and not meta.get("deletionTimestamp") and
                obj["spec"]["clusterName"] == "caworkers" and
                obj["spec"]["template"]["spec"]["infrastructureRef"]["name"] == "caworkers-worker" and
                owner(obj, "Cluster", controller=False) == cluster["metadata"]["uid"], "Unknown or terminating worker pool " + name)
        require(name not in result["pools"] and meta["uid"] not in pool_uids, "Duplicate pool identity")
        result["pools"][name] = meta["uid"]
        pool_uids.add(meta["uid"])
    by_set = {}
    for obj in sets["items"]:
        pool = owner(obj, "MachineDeployment")
        require(pool in pool_uids and obj["metadata"]["uid"] not in by_set, "Foreign MachineSet")
        by_set[obj["metadata"]["uid"]] = pool
    by_name = {r["metadata"]["name"]: r for r in resources["items"]}
    require(len(by_name) == len(resources["items"]), "Duplicate AlibabaCloudMachine")
    for machine in machines["items"]:
        ms = owner(machine, "MachineSet")
        require(ms in by_set and not machine["metadata"].get("deletionTimestamp"), "Foreign or terminating Machine")
        ref = machine["spec"]["infrastructureRef"]
        require(ref["kind"] == "AlibabaCloudMachine", "Unexpected infrastructure kind")
        acm = by_name.pop(ref["name"])
        meta = acm["metadata"]
        mid = meta["uid"]
        iid = acm["status"]["instanceID"]
        require(mid and meta["namespace"] == ns and not meta.get("deletionTimestamp") and
                owner(acm, "Machine") == machine["metadata"]["uid"] and
                acm["spec"]["regionID"] == region and re.fullmatch("i-[a-zA-Z0-9-]+", iid) and
                acm["spec"]["providerID"] in ("alicloud://" + region + "." + iid, "alicloud://" + region + "/" + iid)
                and machine["spec"]["providerID"] == acm["spec"]["providerID"], "Conflicting worker handles")
        require(mid not in result["workers"] and iid not in result["workers"].values(), "Duplicate worker identity")
        result["workers"][mid] = iid
    require(not by_name, "Unaccounted infrastructure machines")
    return result


def verify_ecs(instance, binding, mid, region, vpc):
    tags = instance["Tags"]["Tag"]
    values = {t["TagKey"]: t["TagValue"] for t in tags}
    require(len(tags) == len(values) and mid and binding["uid"] and binding["namespace"] and
            values[PREFIX + "machine-uid"] == mid and values[PREFIX + "cluster-uid"] == binding["uid"] and
            values[PREFIX + "namespace"] == binding["namespace"] and instance["RegionId"] == region and
            instance["VpcAttributes"]["VpcId"] == vpc and vpc and
            instance["InstanceId"] == binding["workers"][mid] and
            re.fullmatch("i-[a-zA-Z0-9-]+", instance["InstanceId"]), "ECS ownership conflict")
    return True


def verify_pages(pages, binding, region, vpc):
    seen = set()
    total = pages[0]["TotalCount"]
    require(isinstance(total, int) and not isinstance(total, bool) and 0 <= total <= len(binding["workers"]), "Unexpected worker count")
    for number, page in enumerate(pages, 1):
        rows = page["Instances"]["Instance"]
        require(isinstance(rows, list) and page["TotalCount"] == total and
                not page.get("NextToken") and page.get("PageNumber", number) == number, "Inconsistent ECS pagination")
        for row in rows:
            mid, = [t["TagValue"] for t in row["Tags"]["Tag"] if t["TagKey"] == PREFIX + "machine-uid"]
            require(mid not in seen, "Duplicate ECS identity")
            verify_ecs(row, binding, mid, region, vpc)
            seen.add(mid)
    require(len(seen) == total, "Truncated ECS inventory")
    return sorted(seen)


class FilterModule:
    def filters(self):
        return dict(worker_inventory=worker_inventory, verify_ecs=verify_ecs, verify_pages=verify_pages)
