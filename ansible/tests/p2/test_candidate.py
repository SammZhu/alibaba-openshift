"""Synthetic OCI files for isolated verification tests. No registry access."""
from datetime import datetime, timezone, timedelta
import gzip
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "files"))
from verify_capa_oci import OCI, REPO, SOURCE, sha, verify


def fixture(root):
    image = root / "image"
    blobs = image / "blobs/sha256"
    blobs.mkdir(parents=True)
    (image / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}')
    now = datetime.now(timezone.utc).isoformat()
    revision = "b"*40
    doc = dict(source=SOURCE, revision=revision, repository=REPO, schema="capa-oidc/v1", platform="linux/amd64",
               ca_input="sha256:"+"f"*64, scan=dict(policy="trivy-go-high-critical-unknown-secrets-v1",
               updated=now, checked=now, report="1"*64, database="2"*64, scanner="3"*64))

    def blob(key, kind, data):
        doc[key] = "sha256:" + sha(data)
        (blobs / sha(data)).write_bytes(data)
        return dict(digest=doc[key], size=len(data), mediaType=OCI+kind)

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as archive:
        for key, name, mode in (("manager", "manager", 0o555), ("ca", "etc/ssl/certs/ca-certificates.crt", 0o444)):
            info = tarfile.TarInfo(name)
            info.mode, info.size = mode, 1
            archive.addfile(info, io.BytesIO(b"x"))
            doc[key] = "sha256:" + sha(b"x")
    raw = buf.getvalue()
    layer = blob("layer", "layer.v1.tar+gzip", gzip.compress(raw))
    config = dict(architecture="amd64", os="linux", rootfs=dict(type="layers", diff_ids=["sha256:"+sha(raw)]),
                  config=dict(User="65532:65532", Entrypoint=["/manager"], WorkingDir="/", Labels={
                      "org.opencontainers.image.source": SOURCE, "org.opencontainers.image.revision": revision,
                      "io.openshift.capa.manager": doc["manager"], "io.openshift.capa.ca": doc["ca"]}))
    ref = blob("config", "config.v1+json", json.dumps(config).encode())
    manifest = dict(schemaVersion=2, mediaType=OCI+"manifest.v1+json", config=ref, layers=[layer])
    descriptor = blob("digest", "manifest.v1+json", json.dumps(manifest).encode())
    (image / "index.json").write_text(json.dumps(dict(schemaVersion=2, manifests=[descriptor])))
    data = json.dumps(doc).encode()
    (root / "candidate.json").write_bytes(data)
    return dict(capa_candidate_dir=str(root), capa_candidate_source=revision,
                capa_oidc_digest=doc["digest"], capa_candidate_sha256=sha(data))


class Candidate(unittest.TestCase):
    def test_lock_and_blobs(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            cfg = fixture(root)
            args = [cfg[k] for k in ("capa_candidate_source", "capa_oidc_digest", "capa_candidate_sha256")]
            verify(root, *args)
            for i in range(3):
                with self.assertRaises(ValueError):
                    verify(root, *args[:i], "0"*64, *args[i+1:])
            for blob in (root / "image/blobs/sha256").iterdir():
                old = blob.read_bytes()
                blob.write_bytes(old + b"changed")
                with self.assertRaises(ValueError):
                    verify(root, *args)
                blob.write_bytes(old)
            record = root / "candidate.json"
            doc = json.loads(record.read_bytes())
            for change in ({"source": "foreign"}, {"platform": "linux/arm64"}, {"scan": dict(doc["scan"], policy="skip")},
                           {"scan": dict(doc["scan"], updated=(datetime.now(timezone.utc)-timedelta(days=4)).isoformat())}):
                data = json.dumps({**doc, **change}).encode()
                record.write_bytes(data)
                with self.assertRaises(ValueError):
                    verify(root, *args[:2], sha(data))


if __name__ == "__main__":
    unittest.main()
