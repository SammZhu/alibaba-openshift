"""Pure P2 policy rendering and readback checks. No I/O or arbitrary IAM inputs."""
import json
import re
import xml.etree.ElementTree as ET
from ansible.errors import AnsibleFilterError

UUID = r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
DNS = r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?"
CAPA = ("capa-system", "capa-controller-manager")


def require(condition, message):
    if not condition:
        raise AnsibleFilterError(message)


def valid(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value)


def allow(actions, resource, **conditions):
    result = dict(Effect="Allow", Action=actions, Resource=resource)
    if conditions:
        result["Condition"] = {"StringEquals": conditions}
    return result


CSI = {"csi-" + driver + "-" + service for driver in ("disk", "nas") for service in ("controller", "node")}


def csi_policy(component, spec, account, region):
    driver = component.split("-")[1]
    require(spec.get("profile") == driver + "-v1", "Unexpected CSI permission profile")
    if driver == "nas":
        fs = f"acs:nas:{region}:{account}:filesystem/*"
        rules = [allow(["nas:DescribeFileSystems"], fs)]
        if component.endswith("-controller"):
            vsw = spec.get("vswitch_id")
            require(valid(vsw, r"vsw-[a-z0-9]{5,32}"), "Review the dedicated NAS vSwitch")
            rules.extend([allow(["nas:DescribeMountTargets", "nas:CreateFileSystem", "nas:DeleteFileSystem", "nas:DeleteMountTarget",
                                 "nas:TagResources"], fs),
                          allow(["nas:CreateMountTarget"], [fs, f"acs:vpc:{region}:{account}:vswitch/{vsw}"])])
        return rules
    base = f"acs:ecs:{region}:{account}:"
    disk, instance, snapshot = (base + kind + "/*" for kind in ("disk", "instance", "snapshot"))
    rules = [allow(["ecs:DescribeDisks"], disk), allow(["ecs:DescribeInstances", "ecs:DescribeInstanceAttribute"], instance)]
    if component.endswith("-controller"):
        snapshots = spec.get("snapshots", False)
        require(isinstance(snapshots, bool), "Review disk snapshots")
        rules.extend([allow(["ecs:CreateDisk"], [disk, snapshot] if snapshots else disk),
                      allow(["ecs:DeleteDisk", "ecs:ResizeDisk"], disk),
                      allow(["ecs:AttachDisk", "ecs:DetachDisk"], [disk, instance]),
                      allow(["ecs:AddTags", "ecs:TagResources"], [disk, snapshot] if snapshots else disk),
                      allow(["ecs:DescribeInstanceHistoryEvents"], "*")])
        if snapshots:
            rules.extend([allow(["ecs:CreateSnapshot"], [disk, snapshot]),
                          allow(["ecs:DescribeSnapshots", "ecs:DeleteSnapshot"], snapshot)])
    return rules


CCM = ("alibaba-cloud-controller-manager", "cloud-controller-manager")


def ccm_policy(spec, account, region):
    """One controller process signs with one identity. Opt into each writer separately."""
    vpc = spec.get("vpc_id")
    require(valid(vpc, r"vpc-[a-z0-9]{5,32}"), "Review CCM VPC")
    choices = spec.get("load_balancers", [])
    require(choices in ([], ["clb"], ["nlb"], ["clb", "nlb"]), "Select CLB and NLB explicitly")
    tables = spec.get("route_table_ids", [])
    switches = spec.get("vswitch_ids", [])
    for ids, prefix in ((tables, "vtb"), (switches, "vsw")):
        require(isinstance(ids, list) and len(ids) <= 8 and
                all(valid(i, prefix + "-[a-z0-9]{5,32}") for i in ids) and len(set(ids)) == len(ids),
                "Review distinct CCM route tables and switches")
    require(bool(choices) == bool(switches), "Bind load balancing to the selected switches")
    def root(product):
        return f"acs:{product}:{region}:{account}:"
    instance = root("ecs") + "instance/*"
    rules = [allow(["ecs:DescribeInstances"], instance)]
    if tables:
        rules.append(allow(["vpc:DescribeRouteEntryList", "vpc:CreateRouteEntry", "vpc:DeleteRouteEntry",
                            "vpc:CreateRouteEntries", "vpc:DeleteRouteEntries"],
                           [root("vpc") + "routetable/" + table for table in tables]))
    network = root("vpc") + "vpc/" + vpc
    vsws = [root("vpc") + "vswitch/" + i for i in switches]
    eni = root("ecs") + "eni/*"
    if choices:
        rules.extend([allow(["vpc:DescribeVpcAttribute"], network),
                      allow(["vpc:DescribeVSwitchAttributes", "vpc:DescribeVSwitches"], vsws),
                      allow(["ecs:DescribeNetworkInterfaces"], eni)])
    if "clb" in choices:
        lb = root("slb") + "loadbalancer/*"
        actions = ["CreateLoadBalancer", "DeleteLoadBalancer", "DescribeLoadBalancers", "DescribeLoadBalancerAttribute",
                   "DescribeLoadBalancerListeners", "StartLoadBalancerListener", "StopLoadBalancerListener",
                   "DeleteLoadBalancerListener", "DescribeVServerGroups", "DescribeVServerGroupAttribute",
                   "SetVServerGroupAttribute", "DeleteVServerGroup", "ListTagResources", "TagResources", "UntagResources"]
        for protocol in ("TCP", "UDP", "HTTP"):
            actions.extend(["CreateLoadBalancer" + protocol + "Listener", "SetLoadBalancer" + protocol + "ListenerAttribute"])
        rules.extend([allow(["slb:" + a for a in actions], lb),
                      allow(["slb:CreateVServerGroup", "slb:AddVServerGroupBackendServers",
                             "slb:RemoveVServerGroupBackendServers", "slb:ModifyVServerGroupBackendServers"], [lb, instance]),
                      allow(["slb:DescribeAvailableResource", "slb:DescribeTags"], "*")])
    if "nlb" in choices:
        lb, group = (root("nlb") + t + "/*" for t in ("loadbalancer", "servergroup"))
        rules.extend([
            allow(["nlb:CreateLoadBalancer"], [lb, network] + vsws),
            allow(["nlb:ListLoadBalancers", "nlb:GetLoadBalancerAttribute", "nlb:DeleteLoadBalancer",
                   "nlb:StartListener", "nlb:StopListener", "nlb:DeleteListener", "nlb:UpdateListenerAttribute"], lb),
            allow(["nlb:ListListeners"], root("nlb") + "listener/*"),
            allow(["nlb:CreateListener", "nlb:TagResources", "nlb:UntagResources", "nlb:ListTagResources"], [lb, group]),
            allow(["nlb:CreateServerGroup"], [network, group]),
            allow(["nlb:DeleteServerGroup", "nlb:ListServerGroups", "nlb:UpdateServerGroupAttribute",
                   "nlb:RemoveServersFromServerGroup", "nlb:UpdateServerGroupServersAttribute"], group),
            allow(["nlb:ListServerGroupServers"], root("nlb") + "serverGroup/*"),
            allow(["nlb:AddServersToServerGroup"], [group, instance, eni]),
            allow(["nlb:ListAsynJobs", "nlb:GetJobStatus", "nlb:DescribeRegions", "nlb:DescribeZones"], "*")])
    require(len(json.dumps(dict(Version="1", Statement=rules))) <= 6144, "Reduce the reviewed CCM scope")
    return rules


def render(components, account, cluster, host, region, sts_endpoint):
    require(valid(account, r"[0-9]{16}") and valid(cluster, UUID) and cluster != "00000000-0000-0000-0000-000000000000"
            and valid(host, DNS + r"(?:\." + DNS + ")+") and valid(region, r"cn-[a-z0-9-]+"),
            "Invalid public cloud P2 target")
    require(isinstance(components, dict) and components and set(components) <= ({"capa", "ccm", "csi"} | CSI),
            "Select one or more supported components")
    prefix = "ocp-" + cluster
    issuer = "https://" + host + "/" + prefix
    ram = "acs:ram::" + account + ":"
    provider = ram + "oidc-provider/" + prefix
    ecs = "acs:ecs:" + region + ":" + account + ":"
    result, subjects = [], set()
    for component, spec in sorted(components.items()):
        require(isinstance(spec, dict), "Invalid component settings")
        worker = component == "capa" and spec.get("profile") in ("worker", "worker-v2")
        strict = worker and spec["profile"] == "worker-v2"
        allowed = {"namespace", "service_account", "profile"}
        ccm = component == "ccm" and spec.get("profile") == "ccm-v1"
        if ccm:
            allowed.update({"vpc_id", "load_balancers", "vswitch_ids", "route_table_ids"})
        if component == "csi-disk-controller":
            allowed.add("snapshots")
        if component == "csi-nas-controller":
            allowed.add("vswitch_id")
        if worker:
            allowed.update({"cluster_uid", "vpc_id", "worker_role"})
        if strict:
            allowed.update({"machine_namespace", "instance_types",
                            "post_boot_metadata", "worker_role_id", "ignition_oss"})
        require(set(spec) <= allowed and (component in CSI or ccm or worker or spec.get("profile") == "observe"),
                "Unknown option or permission profile")
        ns, sa = spec.get("namespace"), spec.get("service_account")
        require(valid(ns, DNS) and valid(sa, DNS) and sa != "default" and ns != "ocp-oidc-p1"
                and ((ns, sa) == CAPA) == (component == "capa"), "Invalid or reserved workload identity")
        if component in CSI or (ns == "kube-system" and sa in CSI):
            require(component in CSI and (ns, sa) == ("kube-system", component), "Reserved CSI identity")
        if ccm or (ns, sa) == CCM:
            require(component == "ccm" and (ns, sa) == CCM, "Invalid CCM subject")
        sub = f"system:serviceaccount:{ns}:{sa}"
        require(sub not in subjects, "Each role needs its own service account")
        subjects.add(sub)
        name = prefix + "-p2-" + component
        role = ram + "role/" + name
        trust = {"Version": "1", "Statement": [{
            "Effect": "Allow", "Principal": {"Federated": [provider]}, "Action": "sts:AssumeRole",
            "Condition": {"StringEquals": {"oidc:iss": issuer, "oidc:aud": "sts.aliyuncs.com", "oidc:sub": sub}}
        }]}
        statements = [allow(["ecs:DescribeDisks"], ecs + "disk/*") if component == "csi"
                      else allow(["ecs:DescribeInstances"], ecs + "instance/*")]
        if component in CSI:
            statements = csi_policy(component, spec, account, region)
        if ccm:
            statements = ccm_policy(spec, account, region)
        offload = None
        if worker:
            uid, vpc = spec.get("cluster_uid"), spec.get("vpc_id")
            require(valid(uid, UUID) and uid != cluster and uid.strip("0-") and valid(vpc, r"vpc-[a-z0-9]{5,32}"),
                    "Supply the AlibabaCloudCluster UID (not the OpenShift UUID) and dedicated VPC")
            if strict:
                machine_ns = spec.get("machine_namespace")
                types = spec.get("instance_types")
                harden = spec.get("post_boot_metadata", False)
                require(valid(machine_ns, DNS) and isinstance(harden, bool), "Review machine namespace and IMDS setting")
                require(isinstance(types, list) and 1 <= len(types) <= 16
                        and all(valid(t, r"ecs[.][a-z0-9-]+[.][a-z0-9]+") for t in types)
                        and len(set(types)) == len(types), "Supply 1-16 distinct exact ECS instance types")
                # CAPA toSDKTags uses the infrastructure UID and Machine namespace, not the SA namespace.
                tags = {"k8s.io/cluster-api-cluster-uid": uid, "k8s.io/cluster-api-namespace": machine_ns}
                create = {"vpc:VPC": f"acs:vpc:{region}:{account}:vpc/{vpc}",
                          "ecs:InstanceType": sorted(types), "ecs:InstanceChargeType": "PostPaid"}
                create.update({"acs:RequestTag/" + k: v for k, v in tags.items()})
                existing = {"acs:ResourceTag/" + k: v for k, v in tags.items()}
                updates = ["ecs:StopInstance", "ecs:DeleteInstance"]
                if harden:
                    updates.append("ecs:ModifyInstanceMetadataOptions")
                statements.extend([
                    allow(["ecs:DescribeInstanceTypes"], "*"),
                    allow(["ecs:RunInstances"], "*", **create),
                    allow(updates, ecs + "instance/*", **existing),
                ])
                if "ignition_oss" in spec:
                    cfg = spec["ignition_oss"]
                    require(isinstance(cfg, dict) and set(cfg) == {"cluster_name", "bucket"}
                            and valid(cfg["cluster_name"], DNS)
                            and cfg["bucket"] == "ocp-ignition-" + uid, "Invalid dedicated Ignition binding")
                    path = f"capi-ignition/{cfg['cluster_name']}/{machine_ns}/"
                    bucket = cfg["bucket"]
                    statements.append(allow(["oss:PutObject", "oss:GetObject", "oss:DeleteObject"],
                                            f"acs:oss:*:{account}:{bucket}/{path}*.ign"))
                    offload = dict(bucket=bucket, region=region, prefix=path,
                                   rule=dict(ID="capa-" + uid, Prefix=path, Status="Enabled", Expiration={"Days": 1}))
                if "worker_role" in spec or "worker_role_id" in spec:
                    target = spec.get("worker_role")
                    require(valid(target, r"[a-z0-9-]{1,64}") and not target.startswith(("ocp-", "aliyunservicerole"))
                            and valid(spec.get("worker_role_id"), r"[1-9][0-9]{0,31}"),
                            "PassRole needs an independently reviewed ECS role name and RoleId")
                    statements.append(allow(["ram:PassRole"], ram + "role/" + target,
                                            **{"acs:Service": "ecs.aliyuncs.com"}))
            else:
                # Freeze v1 so existing policy readback and revoke remain exact.
                tag = "k8s.io/cluster-api-cluster-uid"
                statements.extend([
                    allow(["ecs:DescribeInstanceTypes"], "*"),
                    allow(["ecs:RunInstances"], "*", **{"acs:Region": region, "vpc:VPC": vpc,
                                                         "acs:RequestTag/" + tag: uid}),
                    allow(["ecs:StopInstance", "ecs:DeleteInstance", "ecs:ModifyInstanceMetadataOptions"],
                          ecs + "instance/*", **{"acs:ResourceTag/" + tag: uid}),
                ])
                if "worker_role" in spec:
                    target = spec["worker_role"]
                    require(valid(target, r"[a-z0-9-]{1,64}") and not target.startswith("ocp-"),
                            "PassRole needs a separate reviewed node role")
                    statements.append(allow(["ram:PassRole"], ram + "role/" + target,
                                            **{"acs:Service": "ecs.aliyuncs.com"}))
        result.append(dict(component=component, name=name, arn=role, policy_name=name + "-access",
                           marker="P2-" + name, trust=trust, policy={"Version": "1", "Statement": statements},
                           namespace=ns, service_account=sa, issuer=issuer, provider=provider,
                           env={"ALIBABA_CLOUD_ROLE_ARN": role, "ALIBABA_CLOUD_OIDC_PROVIDER_ARN": provider,
                                "ALIBABA_CLOUD_OIDC_TOKEN_FILE": "/var/run/oidc/token"},
                           sts_endpoint=sts_endpoint, audience="sts.aliyuncs.com"))
        if offload:
            result[-1]["ignition"] = offload
            result[-1]["env"].update(CAPA_IGNITION_BUCKET=offload["bucket"], CAPA_IGNITION_REGION=region,
                                     CAPA_IGNITION_PREFIX=offload["prefix"])
    return result


def lifecycle_matches(xml, rule):
    """Reject extra rules, filters, transitions or unrecognized fields."""
    root = ET.fromstring(xml)
    for element in root.iter():
        element.tag = element.tag.split("}")[-1]
    expected = ET.Element("LifecycleConfiguration")
    entry = ET.SubElement(expected, "Rule")
    for key in ("ID", "Prefix", "Status"):
        ET.SubElement(entry, key).text = rule[key]
    ET.SubElement(ET.SubElement(entry, "Expiration"), "Days").text = str(rule["Expiration"]["Days"])

    def normalized(node):
        return (node.tag, sorted(node.attrib.items()), (node.text or "").strip(),
                sorted(normalized(child) for child in node))

    return normalized(root) == normalized(expected)


def document(value):
    return json.loads(value) if isinstance(value, str) else value


def check_node_role(role, account, capa):
    """Check the reviewed target, without granting the controller RAM inspection privileges."""
    trust = document(role["AssumeRolePolicyDocument"])
    require(role["Arn"].lower() == f"acs:ram::{account}:role/{capa['worker_role']}"
            and role["RoleId"] == capa["worker_role_id"], "Unexpected or recreated ECS role")
    statements = trust["Statement"]
    require(trust["Version"] == "1" and isinstance(statements, list) and len(statements) == 1,
            "Expected one ECS trust statement")
    stmt = statements[0]
    require(set(stmt) <= {"Effect", "Action", "Principal", "Condition", "Sid"}
            and stmt["Effect"] == "Allow" and stmt["Action"] in ("sts:AssumeRole", ["sts:AssumeRole"])
            and stmt["Principal"] in ({"Service": ["ecs.aliyuncs.com"]}, {"Service": "ecs.aliyuncs.com"}),
            "Worker role must trust only ECS")
    return True


def inspect_identity(target, role, policy, version, listing):
    attached = False
    if role is not False:
        require(role["Arn"].lower() == target["arn"] and role["Description"] == target["marker"]
                and document(role["AssumeRolePolicyDocument"]) == target["trust"], "Foreign role or trust drift")
        items = listing["Policies"]["Policy"]
        require(listing.get("IsTruncated", False) in (False, "false") and isinstance(items, list)
                and len(items) <= 1, "Incomplete or excess policies")
        if items:
            attached = True
            require(policy is not False and items[0]["PolicyType"] == "Custom"
                    and items[0]["PolicyName"] == target["policy_name"], "Unexpected attached policy")
    if policy is not False:
        require(policy["PolicyName"] == target["policy_name"] and policy["PolicyType"] == "Custom"
                and policy["Description"] == target["marker"] and policy["AttachmentCount"] == int(attached)
                and policy["DefaultVersion"] == version["VersionId"] == "v1"
                and document(version["PolicyDocument"]) == target["policy"], "Shared, foreign or modified policy")
    return dict(role=role is not False, policy=policy is not False, attached=attached)


class FilterModule:
    def filters(self):
        return {"p2_lifecycle_matches": lifecycle_matches, "p2_render": render, "p2_inspect": inspect_identity, "p2_node_role": check_node_role}
