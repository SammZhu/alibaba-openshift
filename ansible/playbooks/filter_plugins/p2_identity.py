"""Pure P2 policy rendering and readback checks. No I/O or arbitrary IAM inputs."""
import json
import re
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


def render(components, account, cluster, host, region, sts_endpoint):
    require(valid(account, r"[0-9]{16}") and valid(cluster, UUID) and cluster != "00000000-0000-0000-0000-000000000000"
            and valid(host, DNS + r"(?:\." + DNS + ")+") and valid(region, r"cn-[a-z0-9-]+"),
            "Invalid public cloud P2 target")
    require(isinstance(components, dict) and components and set(components) <= {"capa", "ccm", "csi"},
            "Select one or more supported components")
    prefix = "ocp-" + cluster
    issuer = "https://" + host + "/" + prefix
    ram = "acs:ram::" + account + ":"
    provider = ram + "oidc-provider/" + prefix
    ecs = "acs:ecs:" + region + ":" + account + ":"
    result, subjects = [], set()
    for component, spec in sorted(components.items()):
        require(isinstance(spec, dict), "Invalid component settings")
        worker = component == "capa" and spec.get("profile") == "worker"
        allowed = {"namespace", "service_account", "profile"}
        if worker:
            allowed.update({"cluster_uid", "vpc_id", "worker_role"})
        require(set(spec) <= allowed and (worker or spec.get("profile") == "observe"),
                "Unknown option or permission profile")
        ns, sa = spec.get("namespace"), spec.get("service_account")
        require(valid(ns, DNS) and valid(sa, DNS) and sa != "default" and ns != "ocp-oidc-p1"
                and ((ns, sa) == CAPA) == (component == "capa"), "Invalid or reserved workload identity")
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
        if worker:
            uid, vpc = spec.get("cluster_uid"), spec.get("vpc_id")
            require(valid(uid, UUID) and uid != cluster and uid.strip("0-") and valid(vpc, r"vpc-[a-z0-9]{5,32}"),
                    "Supply the AlibabaCloudCluster UID (not the OpenShift UUID) and dedicated VPC")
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
    return result


def document(value):
    return json.loads(value) if isinstance(value, str) else value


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
        return {"p2_render": render, "p2_inspect": inspect_identity}
