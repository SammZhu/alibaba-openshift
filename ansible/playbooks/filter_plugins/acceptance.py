"""Allowlist evidence from a complete live regression, never from a recovery."""
import base64
import hashlib
import json
import re
from datetime import datetime


CHECKS = ("worker_scaling", "ecs_ownership", "disk_snapshot_restore", "csi_lifecycle")


def fingerprint(lock, platform, state, conversions):
    pins = {k: v for k, v in lock.items() if k.endswith(("_sha", "_tag", "_digest", "_repo"))
            or k in ("platform_ocp_baseline", "csi_mirror_sidecars")}
    identity = {k: state.get(k) for k in ("cluster_stack_id", "mirror_stack_id", "mirror_private_ip",
                                          "mirror_vpc_id", "api_lb_endpoint")}
    identity["stack"] = state.get("ownership", {}).get("stack")
    identity["cluster"] = state.get("ownership", {}).get("cluster_id")
    if platform == "apsara":
        identity.update({k: v for k, v in state.items() if "_image_built_" in k or k == "ccm_image_digest"})
    value = [platform, pins, identity, conversions]
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def summarize(raw, run, lock, platform, state, conversions, revision):
    pending = dict(platform=platform, status="pending", checks=dict.fromkeys(CHECKS, "pending"))
    if not raw:
        return pending
    try:
        raw = base64.b64decode(raw)
        report = json.loads(raw)
        binding = fingerprint(lock, platform, state, conversions)
        worker = report["checks"]["worker"]
        storage = report["checks"]["storage"]
        images = {}
        for key in ("capa", "csi"):
            tag = lock[("csi_operator" if key == "csi" else key) + "_image_tag"]
            sha = lock[key + ("_apsara_sha" if platform == "apsara" else "_release_sha")]
            published = lock[key + "_release_digest"]
            digest = (state[key + "_image_built_digest"] if platform == "apsara"
                      else conversions.get(key, {}).get("target_digest", published))
            if not re.fullmatch("sha256:[0-9a-f]{64}", digest):
                return pending
            images[key] = dict(tag=tag, sha=sha, published=published, digest=digest)
        datetime.strptime(report["utc"], "%Y-%m-%dT%H:%M:%SZ")
        if not all((
            report["mode"] == "live", report["passed"] is True, report["failed_task"] == "",
            report["run"] == run, report["platform"] == platform, report["fingerprint"] == binding,
            report["cluster"] == state["ownership"]["cluster_id"], state["ownership"]["stack"]["platform"] == platform,
            re.fullmatch(r"4\.20\.([5-9][0-9]|[1-9][0-9]{2,})", report["ocp"]), report["installer"] == revision,
            report["images"] == images, worker["scale"] == "0-1-0", worker["source_unchanged"] is True,
            report["worker_pool_uid"], worker["node"], worker["ecs"], worker["infra_uid"],
            worker["ecs"] == report["worker_ecs"], worker["infra_uid"] == report["worker_machine_uid"],
            worker["reserved_tag_rejected"] is True, worker["ecs_removed"] is True,
            isinstance(storage["volumes"], list), len(set(storage["volumes"])) == len(storage["volumes"]) == 2,
            all(storage["volumes"]), storage["snapshot_content"], storage["driver_uid"],
            all(storage[k] is True for k in ("point_in_time", "disable_blocked", "uninstall_guard_rejected", "recovered")),
        )):
            return pending
        return dict(platform=platform, status="passed", checks=dict.fromkeys(CHECKS, "passed"),
                    installer=revision, ocp=report["ocp"], utc=report["utc"], images=images,
                    fingerprint=binding, report_sha256=hashlib.sha256(raw).hexdigest())
    except (ValueError, KeyError, TypeError, AttributeError):
        return pending


class FilterModule:
    def filters(self):
        return {"acceptance_fingerprint": fingerprint, "acceptance_summary": summarize}
