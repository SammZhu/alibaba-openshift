"""Validate the OADP objects returned on the registered API route."""
import json
import re

NS = "openshift-adp"
PACKAGE = "redhat-oadp-operator"
GROUP = "openshift-adp-operatorgroup"
DPA = "dataprotectionapplications.oadp.openshift.io"


def one_or_none(response):
    doc = json.loads(response["stdout"])
    meta = doc.get("metadata", {})
    if meta.get("continue") or meta.get("remainingItemCount") or not isinstance(doc["items"], list):
        raise ValueError("incomplete inventory")
    if not doc["items"]:
        return None
    obj, = doc["items"]
    identity = obj["metadata"]
    if identity["namespace"] != NS or identity.get("deletionTimestamp") or not identity["uid"]:
        raise ValueError("unverified OADP object")
    return obj


def oadp_state(results, channel):
    group, sub = map(one_or_none, results)
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,62}", channel):
        raise ValueError("unexpected channel")
    if group:
        spec = group["spec"]
        if (group["metadata"]["name"] != GROUP or spec["targetNamespaces"] != [NS] or
                spec.get("selector") or spec.get("serviceAccountName")):
            raise ValueError("unreviewed OperatorGroup")
    if not sub:
        return dict(stage="missing", group=bool(group))
    s = sub["spec"]
    if (not group or sub["metadata"]["name"] != PACKAGE or s["name"] != PACKAGE or
            s["sourceNamespace"] != "openshift-marketplace" or s["source"] != "redhat-operators" or
            s["channel"] != channel or s.get("installPlanApproval") != "Manual" or s.get("config")):
        raise ValueError("unreviewed Subscription")
    status = sub.get("status", {})
    ref = status.get("installPlanRef") or {}
    if not ref:
        return dict(stage="resolving")
    if (ref["namespace"] != NS or not ref["uid"] or ref["kind"] != "InstallPlan" or
            not re.fullmatch(r"[a-z0-9][-a-z0-9.]*", ref["name"])):
        raise ValueError("unverified plan reference")
    current = status.get("currentCSV", "")
    if not current.startswith((PACKAGE + ".v", "oadp-operator.v")) or not re.fullmatch(r"[a-z0-9][-a-z0-9.]*", current):
        raise ValueError("unverified CSV name")
    return dict(stage="resolved", plan=ref["name"], uid=ref["uid"], csv=current,
                sub_uid=sub["metadata"]["uid"], installed=status.get("installedCSV") == current
                and status.get("state") == "AtLatestKnown")


def oadp_plan(plan, ref):
    meta, spec = plan["metadata"], plan["spec"]
    if (meta["name"] != ref["plan"] or meta["namespace"] != NS or meta["uid"] != ref["uid"]
            or meta.get("deletionTimestamp") or spec["approval"] != "Manual"
            or ref["csv"] not in spec["clusterServiceVersionNames"]
            or not any(o["kind"] == "Subscription" and o["name"] == PACKAGE and o["uid"] == ref["sub_uid"]
                       for o in meta["ownerReferences"])):
        raise ValueError("unverified InstallPlan")
    return spec.get("approved") is True and plan.get("status", {}).get("phase") == "Complete"


def oadp_csv(csv, ref):
    meta = csv["metadata"]
    return (meta["namespace"] == NS and meta["name"] == ref["csv"] and bool(meta["uid"])
            and not meta.get("deletionTimestamp") and "olm.copiedFrom" not in meta.get("labels", {})
            and csv["status"]["phase"] == "Succeeded" and
            any(c["name"] == DPA and c["kind"] == "DataProtectionApplication" and c["version"] == "v1alpha1"
                for c in csv["spec"]["customresourcedefinitions"]["owned"]))


class FilterModule:
    def filters(self):
        return dict(oadp_state=oadp_state, oadp_plan=oadp_plan, oadp_csv=oadp_csv)
