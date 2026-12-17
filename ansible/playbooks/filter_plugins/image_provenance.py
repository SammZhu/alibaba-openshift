"""Validate mirror conversion and private build records against the reviewed lock."""
import re
from collections.abc import Mapping

from ansible.errors import AnsibleFilterError


PREFIX = {"capa": "capa", "csi": "csi_operator", "ccm": "ccm"}


def valid_digest(value):
    return isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value)


def image_source(lock, component, mirror, receipts):
    if not isinstance(receipts, Mapping) or set(receipts) - PREFIX.keys() or (receipts and not mirror):
        raise AnsibleFilterError("Expected per-component conversion records for the selected mirror")
    sources = {}
    for key, prefix in PREFIX.items():
        repo = lock[prefix + "_image_repo"]
        target = mirror + ":8443/" + repo.split("/", 1)[1] if mirror else repo
        digest = lock[key + "_release_digest"]
        record = receipts.get(key, {})
        if not isinstance(record, Mapping):
            raise AnsibleFilterError(f"{key}: replace bare digest with reviewed conversion record")
        expected = dict(source_repo=repo, source_tag=lock[prefix + "_image_tag"],
                        source_digest=digest, target_repo=target, platform="linux/amd64",
                        target_digest=record.get("target_digest") if key in receipts else digest)
        if (not valid_digest(digest) or not valid_digest(expected["target_digest"])
                or (key in receipts and record != expected)):
            raise AnsibleFilterError(f"{key}: incomplete or stale mirror conversion record")
        sources[key] = expected
    return sources[component]


def deployment_digest(lock, component, mirror, receipts, platform, state):
    source = image_source(lock, component, mirror, receipts)
    if platform == "public":
        return source["target_digest"]
    if platform != "apsara" or not mirror:
        raise AnsibleFilterError("Apsara requires a mirror and private build records")
    prefix = component + "_image_built_"
    digest = state.get(prefix + "digest")
    expected = dict(source=source, sha=lock[component + "_apsara_sha"],
                    base_tag=source["source_tag"], tag=source["source_tag"] + "-apsara")
    if (not valid_digest(digest) or not re.fullmatch("[0-9a-f]{40}", expected["sha"])
            or any(state.get(prefix + k) != v for k, v in expected.items())):
        raise AnsibleFilterError(f"{component}: missing or stale private build record, rerun 08b/08c/08d")
    return digest


class FilterModule:
    def filters(self):
        return {"image_source": image_source, "deployment_digest": deployment_digest}
