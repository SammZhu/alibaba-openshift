"""Pure validation for the managed Worker state boundary. No filesystem or API access."""
import hashlib
import json
import re
from datetime import datetime, timezone

FIELDS = {"tenant", "account", "platform", "region", "name", "cluster_id", "stack", "mirror",
          "vpc", "endpoint", "namespace", "infra_uid", "secret_uid", "kubeconfig_sha256", "generation"}


def require(condition):
    if not condition:
        raise ValueError("unverified managed installation")


def scope(target):
    require(set(target) == FIELDS)
    for value in target.values():
        require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,254}", value))
    require(target["platform"] in ("public", "apsara"))
    require(re.fullmatch(r"[0-9a-f]{64}", target["kubeconfig_sha256"]))
    return hashlib.sha256(json.dumps(target, sort_keys=True).encode()).hexdigest()


def snapshot(state, target):
    binding = scope(target)
    require(not state.get("pending_ros_delete"))
    owner = state["ownership"]
    require(owner["cluster_id"] == target["cluster_id"])
    stack = {key: target[key] for key in ("platform", "region", "name", "stack", "mirror", "vpc", "endpoint")}
    require(owner["stack"] == stack)
    capa = dict(namespace=target["namespace"], uid=target["infra_uid"])
    require(all(owner["capa"][k] == v for k, v in capa.items()))
    routing = dict(cluster_stack_id=stack["stack"], mirror_stack_id=stack["mirror"],
                   mirror_vpc_id=stack["vpc"], api_lb_endpoint=stack["endpoint"])
    require(all(state[k] == v for k, v in routing.items()))
    return dict(schema=1, scope=binding, state=dict(**routing, ownership=dict(
        cluster_id=target["cluster_id"], stack=stack, capa=capa)))


def restore(envelope, target):
    expected = snapshot(envelope["state"], target)
    require(envelope == expected)
    return expected["state"]


def fresh(report, binding):
    try:
        now = datetime.now(timezone.utc)
        age = (now - datetime.strptime(report["utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds()
        expiry = datetime.strptime(report["expires_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return (report["scope"] == binding and report["state"] == "healthy"
                and report["action"] in ("inspect", "renew") and 0 <= age <= 300 and expiry > now)
    except (KeyError, ValueError, TypeError):
        return False


class FilterModule:
    def filters(self):
        return dict(managed_scope=scope, managed_snapshot=snapshot, managed_state=restore, managed_fresh=fresh)
