"""Verify local, independently pinned evidence. Never unpack image files to disk."""
from datetime import datetime, timezone, timedelta
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import tarfile

OCI = "application/vnd.oci.image."
SOURCE = "https://github.com/SammZhu/openshift-capi-alicloud"
REPO = "quay.io/samzhu/openshift-capi-alicloud"


def require(test):
    if not test:
        raise ValueError("invalid candidate")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path, limit):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= limit)
    return path.read_bytes()


def verify(root, revision, digest, pin):
    require(root.is_absolute() and not root.is_symlink() and re.fullmatch("[a-f0-9]{40}", revision))
    record = read(root / "candidate.json", 16384)
    require(sha(record) == pin)
    doc = json.loads(record)
    require(doc["schema"] == "capa-oidc/v1" and doc["repository"] == REPO and doc["source"] == SOURCE
            and doc["platform"] == "linux/amd64" and doc["revision"] == revision and doc["digest"] == digest)
    for key in ("digest", "config", "layer", "manager", "ca", "ca_input"):
        require(re.fullmatch("sha256:[0-9a-f]{64}", doc[key]))
    scan = doc["scan"]
    require(scan["policy"] == "trivy-go-high-critical-unknown-secrets-v1")
    for key in ("report", "scanner", "database"):
        require(re.fullmatch("[a-f0-9]{64}", scan[key]))
    now = datetime.now(timezone.utc)
    updated, checked = [datetime.fromisoformat(scan[k].replace("Z", "+00:00")) for k in ("updated", "checked")]
    require(now - timedelta(hours=72) <= updated <= checked <= now)
    image = root / "image"
    for path in (image, image / "blobs", image / "blobs/sha256"):
        require(path.is_dir() and not path.is_symlink())
    require(json.loads(read(image / "oci-layout", 1024)) == {"imageLayoutVersion": "1.0.0"})
    index = json.loads(read(image / "index.json", 16384))
    require(index["schemaVersion"] == 2)
    manifest_ref, = index["manifests"]

    def blob(ref, kind, key):
        require(ref["digest"] == doc[key] and ref["mediaType"] == OCI + kind and "urls" not in ref)
        raw = read(image / "blobs/sha256" / doc[key][7:], 150 << 20 if key == "layer" else 16384)
        require(len(raw) == ref["size"] and "sha256:" + sha(raw) == doc[key])
        return raw

    manifest = json.loads(blob(manifest_ref, "manifest.v1+json", "digest"))
    require(manifest["schemaVersion"] == 2 and manifest["mediaType"] == manifest_ref["mediaType"])
    cfg = json.loads(blob(manifest["config"], "config.v1+json", "config"))
    require(cfg["os"] == "linux" and cfg["architecture"] == "amd64")
    require(cfg["config"] == dict(User="65532:65532", Entrypoint=["/manager"], WorkingDir="/", Labels={
        "org.opencontainers.image.source": SOURCE, "org.opencontainers.image.revision": revision,
        "io.openshift.capa.manager": doc["manager"], "io.openshift.capa.ca": doc["ca"]}))
    layer, = manifest["layers"]
    packed = blob(layer, "layer.v1.tar+gzip", "layer")
    with gzip.GzipFile(fileobj=io.BytesIO(packed)) as stream:
        raw = stream.read((256 << 20) + 1)
    require(len(raw) <= 256 << 20 and cfg["rootfs"] == dict(type="layers", diff_ids=["sha256:" + sha(raw)]))
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        manager, ca = archive.getmembers()
        for member, name, key, mode in ((manager, "manager", "manager", 0o555),
                                        (ca, "etc/ssl/certs/ca-certificates.crt", "ca", 0o444)):
            require(member.isfile() and member.name == name and member.mode == mode)
            require("sha256:" + sha(archive.extractfile(member).read()) == doc[key])


if __name__ == "__main__":
    try:
        verify(Path(sys.argv[1]), *sys.argv[2:])
    except Exception:
        sys.exit("CAPA evidence or OCI verification failed")
