"""Parse only the dedicated client format. JWT times never authorize a write."""
import base64
import json
import re
import time
from datetime import datetime, timezone

ACCOUNT = "system:serviceaccount:capa-system:caworkers-client"


def require(ok):
    if not ok:
        raise ValueError("unverified Worker credential or installation")


def claims(token, uid):
    require(isinstance(token, str) and 0 < len(token) < 16384 and
            re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token))
    encoded = token.split(".")[1]
    payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    sa = payload["kubernetes.io"]["serviceaccount"]
    require(payload["sub"] == ACCOUNT and payload["kubernetes.io"]["namespace"] == "capa-system"
            and sa["name"] == "caworkers-client" and uid and sa["uid"] == uid)
    require(type(payload["exp"]) is int and type(payload["iat"]) is int
            and 0 < payload["exp"] - payload["iat"] <= 86460 and payload["iat"] <= time.time() + 60)
    return payload["exp"]


def lifetime(token, uid, warn, renew, now=None):
    require(300 <= renew < warn <= 43200)
    exp = claims(token, uid)
    seconds = exp - int(time.time() if now is None else now)
    state = ("expired" if seconds <= 0 else "due" if seconds <= renew else
             "warning" if seconds <= warn else "healthy")
    return dict(state=state, remaining_seconds=seconds,
                expires_utc=datetime.fromtimestamp(exp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))


def issued(result, uid, warn, renew):
    status = result["status"]
    token = status["token"]
    expiry = datetime.fromisoformat(status["expirationTimestamp"].replace("Z", "+00:00"))
    require(expiry.tzinfo is not None and int(expiry.timestamp()) == claims(token, uid))
    require(lifetime(token, uid, warn, renew)["remaining_seconds"] > max(warn, renew + 120))
    return token


def config(token, api):
    require(re.fullmatch(r"https://[^/?#@\s]+/?", api["server"])
            and api["certificate-authority-data"] and not api.get("insecure-skip-tls-verify"))
    cluster = {"server": api["server"], "certificate-authority-data": api["certificate-authority-data"]}
    return {"apiVersion": "v1", "kind": "Config", "current-context": "worker",
            "clusters": [dict(name="worker", cluster=cluster)],
            "contexts": [dict(name="worker", context=dict(cluster="worker", user="worker"))],
            "users": [dict(name="worker", user=dict(token=token))]}


def current(secret, ns, cluster, api):
    meta = secret["metadata"]
    require(meta["name"] == "caworkers-kubeconfig" and meta["namespace"] == ns and
            meta["uid"] and meta["resourceVersion"] and not meta.get("deletionTimestamp") and
            not secret.get("immutable") and secret["type"] == "Opaque" and
            meta["annotations"]["alibaba-openshift.io/cluster-id"] == cluster and
            meta["labels"]["cluster.x-k8s.io/cluster-name"] == "caworkers" and
            set(secret["data"]) == {"value"})
    obj = json.loads(base64.b64decode(secret["data"]["value"], validate=True))
    token = obj["users"][0]["user"]["token"]
    require(obj == config(token, api))
    return token


def permissions(ns):
    # Check real authorization, including grants from other bindings and groups.
    worker = ["-n", ns]
    system = ["-n", "capa-system"]
    allow = [["list", "nodes"], ["patch", "nodes"], ["delete", "nodes"],
             ["delete", "pods"] + worker, ["list", "pods", "-A"], ["create", "pods", "--subresource=eviction"] + worker,
             ["list", "volumeattachments.storage.k8s.io"]]
    deny = [["get", "secrets"] + worker, ["list", "secrets", "-A"], ["get", "secrets/caworkers-kubeconfig"] + worker,
            ["get", "secrets/caworkers-bootstrap"] + worker, ["get", "secrets/alibaba-creds"] + system,
            ["create", "pods"] + worker, ["create", "pods"] + system,
            ["create", "pods", "--subresource=exec"] + worker,
            ["create", "serviceaccounts/caworkers-client", "--subresource=token"] + system,
            ["patch", "machinedeployments.cluster.x-k8s.io"] + worker,
            ["patch", "alibabacloudmachines.infrastructure.cluster.x-k8s.io"] + worker,
            ["create", "rolebindings.rbac.authorization.k8s.io"] + worker,
            ["create", "clusterrolebindings.rbac.authorization.k8s.io"],
            ["impersonate", "users"], ["impersonate", "groups"], ["approve", "signers.certificates.k8s.io"],
            ["patch", "alibabacloudcsidrivers.csi.alibabacloud.com"]]
    return [dict(args=["whoami"], expected=ACCOUNT)] + [
        dict(args=["auth", "can-i"] + args, expected=answer)
        for probes, answer in ((allow, "yes"), (deny, "no")) for args in probes]


class FilterModule:
    def filters(self):
        return dict(worker_lifetime=lifetime, worker_issued=issued, worker_config=config,
                    worker_current=current, worker_permissions=permissions)
