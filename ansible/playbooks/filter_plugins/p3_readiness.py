"""Closed, offline P3 checks. Return no inventory, image metadata or credentials."""
from datetime import datetime, timedelta, timezone
import re


def window(settings, live):
    try:
        end = datetime.strptime(settings["expires_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        minutes = [settings[k] for k in ("exercise_minutes", "rollback_minutes", "session_drain_minutes")]
        if not all(type(n) is int and n > 0 for n in minutes) or type(settings["budget_cny"]) is not int:
            return False
        return not live or (settings["isolated"] is True and settings["legacy_verified"] is True
                            and settings["backup_verified"] is True and settings["budget_cny"] > 0
                            and isinstance(settings["exit_owner"], str) and bool(settings["exit_owner"].strip())
                            and datetime.now(timezone.utc) + timedelta(minutes=sum(minutes)) < end)
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def images(refs, live):
    repos = ["quay.io/samzhu/openshift-capi-alicloud", "quay.io/samzhu/alibaba-cloud-csi-operator",
             "registry.cn-hangzhou.aliyuncs.com/acs/csi-plugin", "quay.io/samzhu/cloud-provider-alibaba-cloud"]
    if len(refs) != 4 or len(set(refs)) != 4:
        return False
    for repo, ref in zip(repos, refs):
        if not re.fullmatch(re.escape(repo) + r"@sha256:[a-f0-9]{64}", ref):
            return False
        if live and len(set(ref[-64:])) == 1:
            return False
    return len({ref[-64:] for ref in refs}) == 4


def baseline(objects, releases):
    index = {}
    for obj in objects["items"]:
        if obj["kind"] == "Deployment":
            index[obj["metadata"]["namespace"], obj["metadata"]["name"]] = obj
    if objects.get("metadata", {}).get("continue"):
        return False
    for key, ref in zip([("capa-system", "capa-controller-manager"),
                         ("alibaba-cloud-csi-operator-system", "alibaba-cloud-csi-operator-controller-manager"),
                         ("alibaba-cloud-controller-manager", "alibaba-cloud-controller-manager")], releases):
        obj = index.get(key)
        if not obj or obj["metadata"].get("deletionTimestamp"):
            return False
        spec, status = obj["spec"], obj["status"]
        count = spec["replicas"]
        if (not count or spec.get("paused") or status["observedGeneration"] != obj["metadata"]["generation"]
                or any(status.get(k) != count for k in ("availableReplicas", "readyReplicas", "replicas", "updatedReplicas"))
                or [c["image"] for c in spec["template"]["spec"]["containers"]].count(ref) != 1):
            return False
    return True


class FilterModule:
    def filters(self):
        return dict(p3_window_valid=window, p3_images_valid=images, p3_baseline=baseline)
