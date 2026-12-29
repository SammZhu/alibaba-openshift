"""Build operator-side argv only. Remote instance roles keep their own identity."""
from os.path import basename

from ansible.errors import AnsibleFilterError


def operator_profile(prefix, platform, profile):
    if not isinstance(prefix, list) or not prefix:
        raise AnsibleFilterError("Expected OSS command and argument lists")
    if platform != "public" or basename(prefix[0]) != "aliyun" or prefix[1:] != ["oss"]:
        return []
    if not isinstance(profile, str) or not profile.strip() or profile.startswith("-"):
        raise AnsibleFilterError("Set a non-empty aliyun_profile for operator OSS")
    return ["--profile", profile]


def operator_oss(prefix, args, platform, profile):
    return prefix + args + operator_profile(prefix, platform, profile)


class FilterModule:
    def filters(self):
        return {"operator_oss": operator_oss, "operator_profile": operator_profile}
