#!/usr/bin/env bash
# build-mirror-tarball.sh
#
# Run on a host with FAST quay.io connectivity (e.g. your US/EU server, or
# RHEL 8 with stable transpacific link).  Generates a self-contained OpenShift
# mirror tarball and uploads it to Aliyun OSS for the cn-wulanchabu cluster
# to consume.
#
# Prerequisites on the build host:
#   - Red Hat pull-secret at ~/.docker/config.json (or path passed as $PULL_SECRET)
#   - aliyun CLI configured with credentials that can write to the OSS bucket
#   - 60 GB free disk (30 GB tarball + working space)
#   - 5-10 GB free /tmp
#
# Outputs (in OSS):
#   oss://<bucket>/mirror-tarballs/<cluster>-<patch-version>.tar
#   oss://<bucket>/mirror-tarballs/<cluster>-<patch-version>.tar.sha256
#   oss://<bucket>/mirror-tarballs/<cluster>-<patch-version>.tar.imageset-config.yaml
#   oss://<bucket>/mirror-tarballs/<cluster>-<patch-version>.tar.tag-mapping.tsv
#
# <patch-version> is always X.Y.Z (e.g. 4.20.22), even when invoked with
# OPENSHIFT_VERSION=4.20 (channel form) — the script resolves the channel
# to its latest patch via Cincinnati and uses THAT in the OSS object name.
# Matches ansible's mirror_oss_object template (group_vars/all.yml pins
# openshift_version to X.Y.Z to prevent Cincinnati drift).
#
# Usage (recommended — auto-discovers all AI component images):
#   OSS_BUCKET=openshift-iso-samzhu-test \
#   REGION=cn-wulanchabu \
#   CLUSTER_NAME=aliocp1 \
#   OPENSHIFT_VERSION=4.20 \
#   OFFLINE_TOKEN_FILE=/full/path/to/offline-token \
#       ./build-mirror-tarball.sh
#
# OFFLINE_TOKEN_FILE has no default — pass your actual token path explicitly.
# Get a token at https://console.redhat.com/openshift/token
#
# Usage (manual — pin specific images):
#   OSS_BUCKET=... CLUSTER_NAME=... OPENSHIFT_VERSION=4.20 \
#   AI_AGENT_IMAGE=registry.redhat.io/rhai/assisted-installer-agent-rhel9:008935... \
#   AI_INSTALLER_IMAGE=registry.redhat.io/rhai/assisted-installer-rhel9:a9bfccc... \
#   AI_CONTROLLER_IMAGE=registry.redhat.io/rhai/assisted-installer-controller-rhel9:a9bfccc... \
#       ./build-mirror-tarball.sh
#
# What gets mirrored:
#   - OpenShift release (platform.channels → ~25 GB of release images)
#   - discovery-agent (boots from ISO, first image masters pull)
#   - assisted-installer + assisted-installer-controller (run during install)
#
# Why all three AI images?  The discovery agent is just the first hurdle —
# the install phase pulls assisted-installer + controller too.  Missing any
# of them stalls the install.
#
# Discover digests manually:
#   TOKEN=$(curl -s --data-urlencode 'grant_type=refresh_token' \
#     --data-urlencode 'client_id=cloud-services' \
#     --data-urlencode "refresh_token=$(cat ~/.openshift/offline-token)" \
#     https://sso.redhat.com/auth/realms/redhat-external/protocol/openid-connect/token \
#     | jq -r .access_token)
#   curl -sH "Authorization: Bearer $TOKEN" \
#     https://api.openshift.com/api/assisted-install/v2/component-versions \
#     | jq '.versions'

set -euo pipefail

# ── Config ────────────────────────────────────────────────────────────────────
OSS_BUCKET="${OSS_BUCKET:?OSS_BUCKET is required}"
REGION="${REGION:-cn-wulanchabu}"
CLUSTER_NAME="${CLUSTER_NAME:?CLUSTER_NAME is required}"
OPENSHIFT_VERSION="${OPENSHIFT_VERSION:-4.20}"
OFFLINE_TOKEN_FILE="${OFFLINE_TOKEN_FILE:-}"   # no default — must be passed explicitly

# Auto-discover AI component images if OFFLINE_TOKEN_FILE exists and AI_* not set.
if [[ -z "${AI_AGENT_IMAGE:-}" && -n "$OFFLINE_TOKEN_FILE" ]]; then
  [[ -r "$OFFLINE_TOKEN_FILE" ]] || {
    echo "ERROR: OFFLINE_TOKEN_FILE='$OFFLINE_TOKEN_FILE' not readable"; exit 1
  }
  echo "[0/6] Auto-discovering AI component images from openshift.com (token: $OFFLINE_TOKEN_FILE)..."
  _TOKEN=$(curl -s --data-urlencode 'grant_type=refresh_token' \
    --data-urlencode 'client_id=cloud-services' \
    --data-urlencode "refresh_token=$(cat "$OFFLINE_TOKEN_FILE")" \
    https://sso.redhat.com/auth/realms/redhat-external/protocol/openid-connect/token \
    | jq -r .access_token)
  if [[ -z "$_TOKEN" || "$_TOKEN" == "null" ]]; then
    echo "ERROR: failed to get access token from $OFFLINE_TOKEN_FILE"; exit 1
  fi
  _VERSIONS=$(curl -sH "Authorization: Bearer $_TOKEN" \
    https://api.openshift.com/api/assisted-install/v2/component-versions)
  AI_AGENT_IMAGE="${AI_AGENT_IMAGE:-$(echo "$_VERSIONS" | jq -r '.versions["discovery-agent"]')}"
  AI_INSTALLER_IMAGE="${AI_INSTALLER_IMAGE:-$(echo "$_VERSIONS" | jq -r '.versions["assisted-installer"]')}"
  AI_CONTROLLER_IMAGE="${AI_CONTROLLER_IMAGE:-$(echo "$_VERSIONS" | jq -r '.versions["assisted-installer-controller"]')}"
  echo "    discovery-agent              : $AI_AGENT_IMAGE"
  echo "    assisted-installer           : $AI_INSTALLER_IMAGE"
  echo "    assisted-installer-controller: $AI_CONTROLLER_IMAGE"
fi

# Validate we have all three AI images (either auto-discovered or env-provided)
for v in AI_AGENT_IMAGE AI_INSTALLER_IMAGE AI_CONTROLLER_IMAGE; do
  [[ -n "${!v:-}" && "${!v}" != "null" ]] || {
    echo "ERROR: $v is unset. Provide OFFLINE_TOKEN_FILE for auto-discovery, or set AI_AGENT_IMAGE / AI_INSTALLER_IMAGE / AI_CONTROLLER_IMAGE explicitly."
    exit 1
  }
done
PULL_SECRET="${PULL_SECRET:-$HOME/.docker/config.json}"
WORK_DIR="${WORK_DIR:-$(pwd)/mirror-build}"

# Auto-discover the latest patch version in the stable channel if not pinned.
# Setting min=max to a SPECIFIC version makes oc-mirror download just that one
# release (~25 GB) instead of every release in the upgrade path (250+ GB).
OPENSHIFT_PATCH_VERSION="${OPENSHIFT_PATCH_VERSION:-}"
if [[ -z "$OPENSHIFT_PATCH_VERSION" ]]; then
  echo "[?] Looking up latest stable-${OPENSHIFT_VERSION} release from Cincinnati..."
  OPENSHIFT_PATCH_VERSION=$(curl -fsSL \
    "https://api.openshift.com/api/upgrades_info/v1/graph?channel=stable-${OPENSHIFT_VERSION}" \
    -H 'Accept: application/json' \
    | jq -r '.nodes[].version' | sort -V | tail -1)
  [[ -n "$OPENSHIFT_PATCH_VERSION" && "$OPENSHIFT_PATCH_VERSION" != "null" ]] || {
    echo "ERROR: stable-${OPENSHIFT_VERSION} channel returned no releases. Try OPENSHIFT_VERSION=4.19 or pin OPENSHIFT_PATCH_VERSION=X.Y.Z explicitly."
    exit 1
  }
  echo "    → will mirror $OPENSHIFT_PATCH_VERSION"
fi

# Tarball name MUST use X.Y.Z (patch version), NOT X.Y (channel form).
# The ansible side resolves mirror_oss_object via group_vars/all.yml's
# openshift_version which is asserted to be X.Y.Z form (channel form
# would let Cincinnati silently drift to a newer patch than the mirror).
# Historical bug (2026-05): build used X.Y, ansible expected X.Y.Z →
# 04 silently skipped download (OSS stat returned 404 swallowed by
# 2>/dev/null) → tar xf crashed with "Cannot open: No such file".
TARBALL_NAME="${CLUSTER_NAME}-${OPENSHIFT_PATCH_VERSION}.tar"

# OSS client + endpoint.
#
# Public cloud (default): `aliyun oss` + an auto-detected endpoint (internal when
# on an aliyun ECS — free + bypasses NAT — public otherwise; saves ~¥150-200/mo,
# see docs/COST.md).
#
# Apsara Stack: the aliyun CLI can't talk to Apsara OSS and the metadata
# auto-detect returns a wrong endpoint, so set these explicitly:
#   OSS_CLI=/root/alibaba-openshift/scripts/apsara/apsara-oss/apsara-oss \
#   OSS_ENDPOINT=https://oss-<region>-<zone>.cloud.ste3.com \
#   APSARA_PROXY=http://<squid>:3128 \      # apsara-oss reads it for the OSS transfer
#   AK=... SK=...                            # apsara-oss can't read ~/.aliyun/config.json
# Keep http_proxy/https_proxy UNSET so oc-mirror/skopeo pull DIRECT (much faster
# than via the Squid proxy); apsara-oss uses its own APSARA_PROXY for OSS only.
OSS_CLI="${OSS_CLI:-aliyun oss}"
_detect_oss_endpoint() {
  local region="$1"
  if curl -sfo /dev/null --max-time 1 \
       http://100.100.100.200/latest/meta-data/region-id 2>/dev/null; then
    echo "oss-${region}-internal.aliyuncs.com"
  else
    echo "oss-${region}.aliyuncs.com"
  fi
}
# Honor a pre-set OSS_ENDPOINT (required on Apsara); else auto-detect (public).
OSS_ENDPOINT="${OSS_ENDPOINT:-$(_detect_oss_endpoint "$REGION")}"
echo "OSS client: $OSS_CLI    OSS endpoint: $OSS_ENDPOINT"
OSS_PREFIX="mirror-tarballs"
OSS_OBJECT="${OSS_PREFIX}/${TARBALL_NAME}"

# ── Sanity ────────────────────────────────────────────────────────────────────
[[ -f "$PULL_SECRET" ]] || { echo "ERROR: pull secret not found at $PULL_SECRET"; exit 1; }
# The pull-secret must carry BOTH quay.io (OpenShift release content) and
# registry.redhat.io (AI images).  A partial secret pulls the release fine at
# manifest time but fails "unauthorized" copying ocp-v4.0-art-dev.
for _reg in quay.io registry.redhat.io; do
  jq -e --arg r "$_reg" '.auths[$r].auth // .auths[$r].password' "$PULL_SECRET" >/dev/null 2>&1 \
    || { echo "ERROR: pull secret $PULL_SECRET has no '$_reg' auth. Use the full pull secret from console.redhat.com/openshift/install/pull-secret"; exit 1; }
done
# Fail fast on missing tools (skopeo/jq are used in [2/6] to resolve digests;
# tar/curl throughout).  oc-mirror is installed below if absent.
for _t in skopeo jq tar curl; do
  command -v "$_t" >/dev/null || { echo "ERROR: '$_t' not found — install it (e.g. dnf install -y $_t)"; exit 1; }
done
# Only require the aliyun CLI when OSS actually goes through it (public cloud).
case "$OSS_CLI" in
  aliyun*) command -v aliyun >/dev/null || { echo "ERROR: aliyun CLI missing"; exit 1; } ;;
  *)       command -v "${OSS_CLI%% *}" >/dev/null || { echo "ERROR: OSS client '${OSS_CLI%% *}' not found"; exit 1; } ;;
esac

mkdir -p "$WORK_DIR"
cd "$WORK_DIR"

# ── Install oc + oc-mirror unless the installed ones MATCH THIS RELEASE ───────
# It used to be `if ! command -v oc-mirror`, i.e. "is one present?".  Presence is
# not the question — the version is.  A binary left over from an earlier release
# silently stays, and mirrors the new payload with the old tool's feature set.
#
# 2026-09-16, ste2: an oc-mirror from Apr 25 (4.20.0-...el9) built the mirror for
# 4.22.12.  The build "succeeded".  What it did NOT do is copy the **sigstore
# signature attachments** — its own log mentions signature/sigstore zero times.
# 4.22's MCO then writes /etc/containers/registries.d/sigstore-registries.yaml
# with `use-sigstore-attachments: true` FOR THE MIRROR ITSELF, so every node
# verifies release images against signatures that were never mirrored:
#
#   machine-config-daemon-pull.service:
#     Error: Source image rejected: A signature was required, but no signature exists
#
# That service is `while ! podman pull; do sleep 1; done`, so it never gives up:
# 22 systemd jobs queue behind it including kubelet-dependencies.target, kubelet
# never starts, no CSR is ever issued, no node joins, the MCO never gets a node
# to run on — and the MachineConfig that would have relaxed the policy can never
# be rendered.  The install deadlocks with every master up and sshable.
#
# Belt AND braces: the flag is also passed EXPLICITLY at the oc-mirror
# invocation below rather than left to the version's default.  We need the
# signatures copied; a default is upstream's opinion, and upstream just changed
# theirs — in the direction that broke us, and it could change back.  If a future
# release drops the flag the build fails loudly with "unknown flag", which is the
# good outcome; the silent one is a mirror without signatures.
#
# WHY the old binary broke it, precisely — it is one flipped default:
#
#   4.20:  --remove-signatures   Do not copy image signature (default true)
#   4.22:  --remove-signatures   Do not copy image signature
#
# cobra only prints "(default X)" for a non-zero default, and both binaries do
# print it for other bool flags (--dest-tls-verify, --src-tls-verify), so the
# absence in 4.22 means the default became false.  In other words 4.20
# **strips signatures by default** and 4.22 keeps them.  Same sigstore code in
# both (2783 vs 2784 matching strings) — only the default moved.
#
# Version-matching is checked on the MINOR.  Comparing the full x.y.z would
# reinstall on every z-stream bump for no benefit; comparing nothing at all is
# what produced the deadlock above.
# stdout 只有 `Client Version: version.Info{... GitVersion:"4.20.0-..." ...}`;
# 三行弃用警告走的是 stderr,所以必须 2>/dev/null,否则会从时间戳里抓出数字。
# 锚在 GitVersion 上,而不是「输出里第一对数字」—— 后者今天碰巧对。
_ocm_minor() {
  "$1" version 2>/dev/null \
    | grep -oE 'GitVersion:"[0-9]+\.[0-9]+' | grep -oE '[0-9]+\.[0-9]+' | head -1
}
_want_minor="${OPENSHIFT_VERSION}"
_have_minor="$(command -v oc-mirror >/dev/null && _ocm_minor oc-mirror || true)"
if [ "$_have_minor" != "$_want_minor" ]; then
  if [ -n "$_have_minor" ]; then
    echo "[1/6] oc-mirror is $_have_minor but this build is $_want_minor — replacing it."
  elif command -v oc-mirror >/dev/null; then
    echo "[1/6] oc-mirror is installed but its version could not be parsed — replacing it."
  else
    echo "[1/6] Installing oc + oc-mirror (versioned URLs — /latest/ is now 404)..."
  fi
  curl -sL "https://mirror.openshift.com/pub/openshift-v4/clients/ocp/$OPENSHIFT_PATCH_VERSION/openshift-client-linux.tar.gz" | tar -xz oc
  curl -sLO "https://mirror.openshift.com/pub/openshift-v4/clients/ocp/$OPENSHIFT_PATCH_VERSION/oc-mirror.tar.gz"
  tar -xzf oc-mirror.tar.gz
  chmod +x oc oc-mirror
  sudo mv oc oc-mirror /usr/local/bin/
  _have_minor="$(_ocm_minor oc-mirror)"
  # 刚从带版本号的 URL 装下来的,版本由 URL 保证。解析不出来只说明输出格式变了 ——
  # 那是该提醒的事,不是该让整条构建停下来的事;解析出来却不匹配才是真出问题。
  if [ -z "$_have_minor" ]; then
    echo "      WARNING: could not parse the freshly installed oc-mirror's version (output format changed?)"
  elif [ "$_have_minor" != "$_want_minor" ]; then
    echo "ERROR: installed oc-mirror reports $_have_minor, expected $_want_minor" >&2; exit 1
  fi
fi
echo "      oc-mirror : minor ${_have_minor:-unknown} (build $OPENSHIFT_PATCH_VERSION)"

# Make pull-secret discoverable by oc-mirror.  oc-mirror reads
# $DOCKER_CONFIG/config.json, so stage the pull-secret under that exact name — the
# source file may be named anything (e.g. pull-secret.json, not config.json, which
# otherwise leaves oc-mirror with NO auth -> "unauthorized" on the quay release).
_AUTH_DIR="$WORK_DIR/.docker"
mkdir -p "$_AUTH_DIR"
cp -f "$PULL_SECRET" "$_AUTH_DIR/config.json"
chmod 600 "$_AUTH_DIR/config.json"
export DOCKER_CONFIG="$_AUTH_DIR"

# ── Generate ImageSetConfiguration (oc-mirror v2 schema) ─────────────────────
# v2 is mandatory from oc-mirror 4.21 onwards; v1 generates state files
# (publish/.metadata.json) that make every re-push a silent noop unless
# you pass --skip-metadata-check, and even then it's prone to incomplete
# pushes.  v2 has clean state semantics + emits IDMS natively (with
# mirrorSourcePolicy: NeverContactSource) so the cluster enforces
# mirror-only at the kube-level.
echo "[2/6] Writing ImageSetConfiguration (v2)..."
cat > imageset-config.yaml <<EOF
apiVersion: mirror.openshift.io/v2alpha1
kind: ImageSetConfiguration
mirror:
  platform:
    architectures:
      - amd64
    channels:
      - name: stable-${OPENSHIFT_VERSION}
        type: ocp
        minVersion: ${OPENSHIFT_PATCH_VERSION}
        maxVersion: ${OPENSHIFT_PATCH_VERSION}
EOF

# Pin additionalImages to digest form.
#
# oc-mirror v2 has a known foot-gun where tag-form additionalImages
# (e.g. registry.redhat.io/rhai/foo:abc123) get silently skipped for
# some images in the same imageset — we observed only 1 of 3 rhai
# images actually being mirrored, with no error in the log.  Resolving
# the tags to digests up-front sidesteps the whole class.
#
# skopeo inspect needs the registry-redhat-io creds; pull-secret JSON
# has them base64-encoded under .auths["registry.redhat.io"].auth.
_REDHAT_CREDS=$(jq -r '.auths["registry.redhat.io"].auth' "$PULL_SECRET" | base64 -d)
echo "  additionalImages:" >> imageset-config.yaml
# Also write tag → digest mapping as TSV.  Why: oc-mirror v2 with @sha256:
# isc loses the original tag — only the digest gets into the mirror.  But
# the AI discovery agent's agent.service references the image by its
# commit-tag form (e.g. .../assisted-installer-agent-rhel9:008935c33...),
# not by digest.  Without a tag alias on mirror, podman pull returns
# "manifest unknown" and agent.service crash-loops.
# Phase 04 reads this TSV after import and adds tag aliases via podman
# tag + push (cheap — Quay dedupes by digest, no actual blob transfer).
TAG_MAPPING="$WORK_DIR/tag-mapping.tsv"
: > "$TAG_MAPPING"
for IMG in "$AI_AGENT_IMAGE" "$AI_INSTALLER_IMAGE" "$AI_CONTROLLER_IMAGE"; do
  REPO="${IMG%:*}"            # registry.redhat.io/rhai/X
  TAG="${IMG##*:}"            # commit hash
  REPO_PATH="${REPO#registry.redhat.io/}"  # rhai/X — what the mirror exposes
  DIGEST=$(skopeo inspect --no-tags --creds "$_REDHAT_CREDS" "docker://$IMG" 2>/dev/null \
             | jq -r .Digest)
  if [[ -z "$DIGEST" || "$DIGEST" == "null" ]]; then
    echo "ERROR: skopeo inspect failed for $IMG — can't resolve digest." >&2
    exit 1
  fi
  echo "    - name: ${REPO}@${DIGEST}" >> imageset-config.yaml
  # TSV columns: <repo-without-registry>  <commit-tag>  <digest>
  printf '%s\t%s\t%s\n' "$REPO_PATH" "$TAG" "$DIGEST" >> "$TAG_MAPPING"
  echo "    → pinned ${TAG} → ${DIGEST}"
done
echo "    → tag mapping written to $TAG_MAPPING"

# Alibaba Cloud Controller Manager — third-party image referenced by
# custom_manifests/01-alibaba-ccm.yaml.j2.  Upstream publishes ONLY to
# registry-cn-hangzhou.ack.aliyuncs.com (NOT registry.k8s.io despite
# the repo slot existing there).  Pin to digest like the rhai images
# so oc-mirror v2 reliably picks it up.
ALIBABA_CCM_IMAGE="${ALIBABA_CCM_IMAGE:-registry-cn-hangzhou.ack.aliyuncs.com/acs/cloud-controller-manager:v2.14.0}"
echo "[2a/8] Pinning Alibaba CCM image: $ALIBABA_CCM_IMAGE"
_CCM_REPO="${ALIBABA_CCM_IMAGE%:*}"
_CCM_TAG="${ALIBABA_CCM_IMAGE##*:}"
# No auth needed for ACR public images.
_CCM_DIGEST="${CCM_RELEASE_DIGEST:-}"
if [[ -z "$_CCM_DIGEST" ]]; then
  _CCM_DIGEST=$(skopeo inspect --no-tags "docker://$ALIBABA_CCM_IMAGE" 2>/dev/null | jq -r .Digest)
fi
if [[ -z "$_CCM_DIGEST" || "$_CCM_DIGEST" == "null" ]]; then
  echo "ERROR: skopeo inspect failed for $ALIBABA_CCM_IMAGE — can't resolve digest." >&2
  exit 1
fi
echo "    - name: ${_CCM_REPO}@${_CCM_DIGEST}" >> imageset-config.yaml
# Retain the mirror tag alias for inventory checks. The CCM Deployment uses a digest.
_CCM_REPO_PATH="${_CCM_REPO#registry-cn-hangzhou.ack.aliyuncs.com/}"
printf '%s\t%s\t%s\n' "$_CCM_REPO_PATH" "$_CCM_TAG" "$_CCM_DIGEST" >> "$TAG_MAPPING"
echo "    → pinned ${_CCM_TAG} → ${_CCM_DIGEST}"

# Phase 08 renders the CAPA controller from the pinned sibling checkout.
# Keep this tag in sync with ansible/vars/images.yml (capa_image_tag) — the SSOT
# the deploy playbooks read. This script runs on an out-of-cluster build host and
# can't read ansible vars, so override via OPENSHIFT_CAPI_IMAGE if they ever drift.
OPENSHIFT_CAPI_IMAGE="${OPENSHIFT_CAPI_IMAGE:-quay.io/samzhu/openshift-capi-alicloud:v0.1.26}"
echo "[2c/8] Pinning Alibaba CAPA image: $OPENSHIFT_CAPI_IMAGE"
_CAPI_REPO="${OPENSHIFT_CAPI_IMAGE%:*}"
_CAPI_TAG="${OPENSHIFT_CAPI_IMAGE##*:}"
# Quay public repo — no auth needed.
_CAPI_DIGEST="${CAPA_RELEASE_DIGEST:-}"
if [[ -z "$_CAPI_DIGEST" ]]; then
  _CAPI_DIGEST=$(skopeo inspect --no-tags "docker://$OPENSHIFT_CAPI_IMAGE" 2>/dev/null | jq -r .Digest)
fi
if [[ -z "$_CAPI_DIGEST" || "$_CAPI_DIGEST" == "null" ]]; then
  echo "ERROR: skopeo inspect failed for $OPENSHIFT_CAPI_IMAGE — can't resolve digest." >&2
  exit 1
fi
echo "    - name: ${_CAPI_REPO}@${_CAPI_DIGEST}" >> imageset-config.yaml
_CAPI_REPO_PATH="${_CAPI_REPO#quay.io/}"
printf '%s\t%s\t%s\n' "$_CAPI_REPO_PATH" "$_CAPI_TAG" "$_CAPI_DIGEST" >> "$TAG_MAPPING"
echo "    → pinned ${_CAPI_TAG} → ${_CAPI_DIGEST}"

# Phase 08 uses the CSI manager. Include bundle and catalog for standalone OLM.
# Same digest-pin + tag-alias treatment as CCM/CAPA so the manifests'
# tag-form references resolve on the mirror.  Quay public, no auth.
#
# Note: the catalog image expands at OLM install time into the operator-bundle
# image, which expands into the operator image.  All three must be present on
# the mirror or OLM Subscription will hit ImagePullBackOff at random points
# during the install chain.
_pin_quay_public_image() {
  local var_name="$1" default_ref="$2" step_label="$3"
  local img_ref="${!var_name:-$default_ref}"
  printf -v "$var_name" '%s' "$img_ref"
  echo "[${step_label}] Pinning Alibaba CSI image: $img_ref"
  local repo="${img_ref%:*}" tag="${img_ref##*:}"
  local digest="${4:-}"
  if [[ -z "$digest" ]]; then
    digest=$(skopeo inspect --no-tags "docker://$img_ref" 2>/dev/null | jq -r .Digest)
  fi
  if [[ -z "$digest" || "$digest" == "null" ]]; then
    echo "ERROR: skopeo inspect failed for $img_ref — can't resolve digest." >&2
    exit 1
  fi
  echo "    - name: ${repo}@${digest}" >> imageset-config.yaml
  local repo_path="${repo#quay.io/}"
  printf '%s\t%s\t%s\n' "$repo_path" "$tag" "$digest" >> "$TAG_MAPPING"
  echo "    → pinned ${tag} → ${digest}"
}

# CSI operator release version — operator/bundle/catalog images all share it.
# SSOT is ansible/vars/images.yml csi_operator_image_tag (reviewed pair).
# This script can't read ansible vars, so keep this in sync
# (or override via CSI_OPERATOR_VERSION). NOT the upstream csi-driver imageTag
# (v1.35.3), which ships inside the operator image.
CSI_OPERATOR_VERSION="${CSI_OPERATOR_VERSION:-v0.1.16}"
_pin_quay_public_image ALIBABA_CSI_OPERATOR_IMAGE \
  "quay.io/samzhu/alibaba-cloud-csi-operator:${CSI_OPERATOR_VERSION}"          "2d/8" "${CSI_RELEASE_DIGEST:-}"
_pin_quay_public_image ALIBABA_CSI_BUNDLE_IMAGE \
  "quay.io/samzhu/alibaba-cloud-csi-operator-bundle:${CSI_OPERATOR_VERSION}"   "2e/8" "${CSI_BUNDLE_RELEASE_DIGEST:-}"
_pin_quay_public_image ALIBABA_CSI_CATALOG_IMAGE \
  "quay.io/samzhu/alibaba-cloud-csi-operator-catalog:${CSI_OPERATOR_VERSION}"  "2f/8" "${CSI_CATALOG_RELEASE_DIGEST:-}"

# CSI DRIVER + 6 sidecars (Aliyun ACR). The operator's controller/node Pods pull
# these from registry.cn-hangzhou.aliyuncs.com/acs/* — tags are HARDCODED in the
# operator binary, so the cluster pulls by tag and they MUST be on the mirror or
# the driver Pods ImagePullBackOff and no PVC ever provisions. Digest-pin + tag-
# alias like the CCM image so the tag form resolves on the mirror; 08 applies an
# ITMS redirecting acs/* to the mirror. NON-FATAL: if the build host can't reach
# Aliyun ACR (cross-border), skip — 04-prepare-mirror pulls them on the mirror ECS
# (in-region) as the reliable backstop. Keep these tags in sync with the operator
# constants (internal/controller/alibabacloudcsidriver_controller.go).
# Each entry is "<source-ref-to-pull>|<mirror-namespace-repo>:<tag>". csi-plugin is
# Alibaba's own driver (acs/, bare tag). The sig-storage sidecars use upstream bare
# semver, but Alibaba ACR (acs/) does NOT carry the operator's exact tags for
# provisioner/attacher/resizer/snapshotter (it re-tags with -aliyun/commit suffixes
# and a different cadence — no v4.3.0 attacher, no v1.8.0 resizer, no v6.3.0
# snapshotter). Those exist at registry.k8s.io/sig-storage, so pull from there;
# registrar+livenessprobe exist at acs/ with bare tags. The MIRROR namespace stays
# acs/* either way so the operator refs + the 08 ITMS resolve unchanged.
# sig-storage sidecars live at registry.k8s.io/sig-storage by default, which is
# unreachable from mainland China (GFW).  Override SIG_STORAGE_REGISTRY to a China
# mirror there (e.g. registry.aliyuncs.com/google_containers — same trailing image
# name, so csi-provisioner:v3.5.0 etc. resolve); public cloud keeps k8s.io.
SIG_STORAGE_REGISTRY="${SIG_STORAGE_REGISTRY:-registry.k8s.io/sig-storage}"
for _entry in \
  "registry.cn-hangzhou.aliyuncs.com/acs/csi-plugin:v1.35.3|acs/csi-plugin:v1.35.3" \
  "${SIG_STORAGE_REGISTRY}/csi-provisioner:v3.5.0|acs/csi-provisioner:v3.5.0" \
  "${SIG_STORAGE_REGISTRY}/csi-attacher:v4.3.0|acs/csi-attacher:v4.3.0" \
  "${SIG_STORAGE_REGISTRY}/csi-resizer:v1.8.0|acs/csi-resizer:v1.8.0" \
  "${SIG_STORAGE_REGISTRY}/csi-snapshotter:v6.3.0|acs/csi-snapshotter:v6.3.0" \
  "registry.cn-hangzhou.aliyuncs.com/acs/csi-node-driver-registrar:v2.8.0|acs/csi-node-driver-registrar:v2.8.0" \
  "registry.cn-hangzhou.aliyuncs.com/acs/livenessprobe:v2.10.0|acs/livenessprobe:v2.10.0" ; do
  _cd_ref="${_entry%%|*}"     # source ref to inspect/pull (full registry path)
  _cd_mir="${_entry##*|}"     # acs/csi-plugin:v1.35.3  (mirror namespace ref)
  _cd_repo="${_cd_mir%:*}"    # acs/csi-plugin
  _cd_tag="${_cd_mir##*:}"    # v1.35.3
  echo "[2g/8] Pinning CSI driver image: $_cd_ref"
  # `|| true`: a failed inspect (unreachable registry) must fall through to the
  # WARN+skip below, not abort the whole build under `set -e`/pipefail.
  _cd_digest=$(skopeo inspect --no-tags "docker://$_cd_ref" 2>/dev/null | jq -r .Digest) || true
  if [[ -z "$_cd_digest" || "$_cd_digest" == "null" ]]; then
    echo "    WARN: skopeo inspect failed for $_cd_ref — skipping (04 pulls it on the mirror ECS)." >&2
    continue
  fi
  echo "    - name: ${_cd_ref%:*}@${_cd_digest}" >> imageset-config.yaml
  printf '%s\t%s\t%s\n' "$_cd_repo" "$_cd_tag" "$_cd_digest" >> "$TAG_MAPPING"
  echo "    → pinned ${_cd_tag} → ${_cd_digest}"
done

# Optional: mirror operator catalogs (post-install OperatorHub) for offline install.
#   OPERATOR_CATALOGS=redhat-operators,certified-operators (comma-separated) →
#     mirror the FULL catalog(s) — ~10-50 GB each, big.
#   OADP_MIRROR=true → mirror ONLY the redhat-oadp-operator package (small) for
#     the OSS backup chain (custom_manifests/05-oadp-*). Channel from OADP_CHANNEL
#     (default stable-1.4). Fine alongside OPERATOR_CATALOGS as long as
#     redhat-operators is not ALSO listed there (avoid a duplicate index entry).
# Catalog index images are tagged by MINOR (v4.20), not patch — derive it.
_OCP_MINOR="${OPENSHIFT_VERSION%.*}"
if [[ -n "${OPERATOR_CATALOGS:-}" || "${OADP_MIRROR:-}" == "true" ]]; then
  echo "  operators:" >> imageset-config.yaml
fi
if [[ -n "${OPERATOR_CATALOGS:-}" ]]; then
  echo "[2b/8] Adding operator catalogs (full): $OPERATOR_CATALOGS"
  IFS=',' read -ra _CATS <<< "$OPERATOR_CATALOGS"
  for c in "${_CATS[@]}"; do
    cat >> imageset-config.yaml <<EOF
    - catalog: registry.redhat.io/redhat/${c}-index:v${_OCP_MINOR}
EOF
  done
fi
if [[ "${OADP_MIRROR:-}" == "true" ]]; then
  echo "[2b/8] Adding redhat-oadp-operator (channel ${OADP_CHANNEL:-stable-1.4}) for OSS backup"
  cat >> imageset-config.yaml <<EOF
    - catalog: registry.redhat.io/redhat/redhat-operators-index:v${_OCP_MINOR}
      packages:
        - name: redhat-oadp-operator
          channels:
            - name: ${OADP_CHANNEL:-stable-1.4}
EOF
fi

# ── Run oc-mirror v2 (the slow step — pulls ~25-30 GB from quay.io) ──────────
# v2 syntax: oc-mirror -c <cfg> file://<dir> --v2
# Output layout differs from v1:
#   openshift-mirror/working-dir/      — staging, contains cluster-resources/
#   openshift-mirror/mirror_*.tar      — image chunks
#
# IMPORTANT: oc-mirror v2 frequently exits 0 even when some images
# failed to download (partial-success semantics).  set -e alone won't
# catch this.  We tee the log and inspect afterwards to fail loudly
# instead of shipping a half-baked tarball.
# oc-mirror v2 resume notes:
#   - Blob cache lives at $OC_MIRROR_CACHE_DIR (default: $HOME/.oc-mirror).
#     If a run dies mid-download, the next run reuses what's already there —
#     do NOT rm -rf this between runs.  Across runs, expect it to grow to
#     ~50-80 GB for a full OCP release.
#   - Default --retry-times=2 is too low for cross-border links; bump to 10.
#   - The mirror_*.tar packaging only happens at the end of a successful
#     run, so an empty mirror_000001.tar mid-run is normal.
echo "[3/6] Running oc-mirror v2 (will take 15-60 min depending on link speed)..."
echo "      cache dir : ${OC_MIRROR_CACHE_DIR:-$HOME/.oc-mirror}"
echo "      retries   : ${OC_MIRROR_RETRIES:-10}"
echo "      parallel  : ${OC_MIRROR_PARALLEL_IMAGES:-4} images x ${OC_MIRROR_PARALLEL_LAYERS:-5} layers"
echo "      img timeout: ${OC_MIRROR_IMAGE_TIMEOUT:-10m}"
OC_MIRROR_LOG="$WORK_DIR/oc-mirror.log"

# CRITICAL: wipe the per-run output dir before each oc-mirror invocation.
# v2 tracks emitted blobs in openshift-mirror/working-dir/.history/ and
# SKIPS re-emitting them on subsequent runs even when the imageset
# explicitly asks for them — leaving the mirror_NNNNNN.tar chunks as
# small incremental deltas instead of self-contained mirrors.  When we
# ship that tar to a remote ECS and run d2m there, it has no cache to
# fall back to and Quay ends up with thousands of missing blobs.
#
# Keep ~/.oc-mirror (the blob cache) — that's our cross-run speed-up
# and is local to this build host anyway.  Just nuke the disk output
# tree so the next run produces a fresh, complete tarball.
echo "[3-pre] Wiping previous openshift-mirror/ output (keeping ~/.oc-mirror cache)..."
rm -rf openshift-mirror
# Note: --workspace is rejected in mirrorToDisk (file://) mode —
# oc-mirror always uses <destination>/working-dir there.
#
# Do NOT pipe oc-mirror through `tee` — v2 detects a non-TTY stdout
# and silently switches to "non-interactive" mode, suppressing the
# per-image progress lines we used to see in v1.  Let stdout go
# straight to the terminal so progress prints live; v2 already
# writes the same content (and more) to
#   openshift-mirror/working-dir/logs/oc-mirror.log
# which our post-run validation reads from.
# Concurrency vs a slow/high-latency link: oc-mirror defaults to 4 images in
# parallel with a 10m per-image timeout.  On a ~4 MB/s link that budget is split
# four ways, so the multi-GB release images can't finish inside 10m and the whole
# run dies with "context deadline exceeded" (seen on Apsara: 17/192 mirrored —
# only the small images made it).  Fewer parallel images + a longer per-image
# timeout trades wall-clock for actually completing.
oc-mirror \
  -c imageset-config.yaml \
  --cache-dir "${OC_MIRROR_CACHE_DIR:-$HOME/.oc-mirror}" \
  --retry-times "${OC_MIRROR_RETRIES:-10}" \
  --retry-delay "${OC_MIRROR_RETRY_DELAY:-5s}" \
  --parallel-images "${OC_MIRROR_PARALLEL_IMAGES:-4}" \
  --parallel-layers "${OC_MIRROR_PARALLEL_LAYERS:-5}" \
  --image-timeout "${OC_MIRROR_IMAGE_TIMEOUT:-10m}" \
  --remove-signatures=false \
  file://./openshift-mirror --v2
OCM_RC=$?
# Mirror v2's internal log captures everything (with timestamps) for the post-run
# grep checks below.  The exact filename/path varies by oc-mirror version, so grab
# oc-mirror.log if present, else the newest *.log under logs/.
cp -f openshift-mirror/working-dir/logs/oc-mirror.log "$OC_MIRROR_LOG" 2>/dev/null \
  || cp -f "$(ls -t openshift-mirror/working-dir/logs/*.log 2>/dev/null | head -1)" "$OC_MIRROR_LOG" 2>/dev/null \
  || true

echo "[3a/6] Validating oc-mirror output..."
# Check 1: explicit exit code
if [[ "$OCM_RC" != 0 ]]; then
  echo "ERROR: oc-mirror exited with rc=$OCM_RC — aborting before upload."
  exit 1
fi
# Check 2: error / failure lines in the log (v2 prints "image X failed", "error",
# "ERRO", etc. even when rc=0).  Skipped when the log wasn't captured — Check 1
# (rc) + Checks 3/4 (chunk count + size) still gate on the real output.
if [[ -f "$OC_MIRROR_LOG" ]] \
   && grep -nEi '^(ERRO|error|failed|FATAL)|image .* failed|unable to (pull|copy)' \
     "$OC_MIRROR_LOG" \
     | grep -vEi 'no error|0 errors|warning|deprecation' \
     | head -5 \
     | grep -q .; then
  echo "ERROR: oc-mirror reported failures in log — aborting before upload:"
  grep -nEi '^(ERRO|error|failed|FATAL)|image .* failed|unable to (pull|copy)' \
       "$OC_MIRROR_LOG" | grep -vEi 'no error|0 errors|warning|deprecation' | head -20
  echo
  echo "  full log: $OC_MIRROR_LOG"
  echo "  fix the network / pull-secret / image-set config and re-run."
  exit 1
fi
# Check 3: at least one mirror chunk tarball got produced.  In v2's
# mirrorToDisk mode there is no working-dir/cluster-resources/idms-*.yaml
# (those are only emitted during the disk-to-mirror push); the source of
# truth is the mirror_NNNNNN.tar chunk files inside openshift-mirror/.
CHUNK_COUNT=$(ls openshift-mirror/mirror_*.tar 2>/dev/null | wc -l)
if (( CHUNK_COUNT == 0 )); then
  echo "ERROR: oc-mirror produced no mirror_*.tar chunks under openshift-mirror/"
  exit 1
fi
# Check 4: combined chunk size sanity.  oc-mirror v2 reuses blobs from
# the cache between runs, so the *new* tar chunks can be small if most
# blobs were already cached — but a real full mirror still always
# produces several GB of chunks.  Anything under 5 GB suggests the run
# barely did anything.  Override via MIRROR_MIN_GB if needed.
CHUNK_BYTES=$(du -cb openshift-mirror/mirror_*.tar 2>/dev/null | awk 'END{print $1}')
CHUNK_GB=$(( CHUNK_BYTES / 1024 / 1024 / 1024 ))
MIN_GB="${MIRROR_MIN_GB:-5}"
if (( CHUNK_GB < MIN_GB )); then
  echo "ERROR: combined chunk size is only ${CHUNK_GB} GB, below threshold ${MIN_GB} GB."
  echo "  oc-mirror likely produced an incomplete mirror.  Aborting."
  exit 1
fi
echo "    ✓ oc-mirror output looks complete (${CHUNK_COUNT} chunk(s), ${CHUNK_GB} GB, no error lines)"

# Collect everything into one tarball; on the receive side the entire
# directory tree gets handed back to oc-mirror via `--from file://...`.
# The imageset-config.yaml is NOT bundled into the tarball — it gets
# uploaded as a separate OSS sibling object below (see step 6b).
# Phase 04 downloads it onto the mirror ECS at import time via the same
# ECS-RAM-role path used for the tarball.  Decoupling means:
#   - any ansible controller that can reach OSS can run 04 — no need
#     to share a host with the build machine
#   - editing the isc (e.g. adding operator catalogs) only requires
#     re-uploading the isc and re-running 04 — no need to repack /
#     re-upload the 22 GB tarball
echo "[4/6] Packaging mirror data into single tarball (isc goes to OSS as a sibling object, not into the tar)..."
TARBALL_PATH="$WORK_DIR/$TARBALL_NAME"
tar -cf "$TARBALL_PATH" -C ./openshift-mirror .

# Compute checksum
sha256sum "$TARBALL_PATH" | awk '{print $1}' > "${TARBALL_PATH}.sha256"

# Record WHO built this, not just WHAT version is in it.  The 4.20 oc-mirror
# produced a byte-complete tarball of exactly the right OpenShift version whose
# sigstore attachments had been stripped (#97/#98) — "same version" was true and
# useless, and cost a whole install to diagnose.  Anything that later decides to
# REUSE this object instead of rebuilding needs the builder's version too, so
# write it down at the only moment we actually know it.
cat > "${TARBALL_PATH}.buildinfo" <<EOF
openshift_patch_version=${OPENSHIFT_PATCH_VERSION}
openshift_minor=${OPENSHIFT_VERSION}
oc_mirror_minor=$(_ocm_minor oc-mirror)
capa_image=${OPENSHIFT_CAPI_IMAGE}
csi_image=${ALIBABA_CSI_OPERATOR_IMAGE}
csi_bundle=${ALIBABA_CSI_BUNDLE_IMAGE}
csi_catalog=${ALIBABA_CSI_CATALOG_IMAGE}
capa_digest=${CAPA_RELEASE_DIGEST:-}
csi_digest=${CSI_RELEASE_DIGEST:-}
csi_bundle_digest=${CSI_BUNDLE_RELEASE_DIGEST:-}
csi_catalog_digest=${CSI_CATALOG_RELEASE_DIGEST:-}
ccm_digest=${CCM_RELEASE_DIGEST:-}
built_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
sha256=$(cat "${TARBALL_PATH}.sha256")
EOF
TARBALL_SIZE=$(du -h "$TARBALL_PATH" | cut -f1)
echo "Tarball: $TARBALL_PATH ($TARBALL_SIZE)"

# ── AK/SK: prefer env (Apsara — apsara-oss can't read ~/.aliyun/config.json),
#    else the aliyun CLI config profile (public cloud). ─────────────────────────
# Credentials, in order: environment, then APSARA_CREDS_FILE, then the aliyun
# CLI profile.  The file exists because ansible puts every `environment:` value
# on the command line of the outer `/bin/sh -c` — measured 2026-09-20 on ste2,
# AK and SK were readable in `ps` by any user on the box for the whole ~26
# minutes this script runs.  Same KEY=VALUE file apsara-rpc/apsara-oss read.
if [[ -z "${AK:-}" || -z "${SK:-}" ]] \
   && [[ -n "${APSARA_CREDS_FILE:-}" && -r "${APSARA_CREDS_FILE}" ]]; then
  set -a; . "${APSARA_CREDS_FILE}"; set +a
fi

if [[ -z "${AK:-}" || -z "${SK:-}" ]]; then
  PROFILE="${ALIYUN_PROFILE:-openshift-test}"
  read -r AK SK < <(jq -r ".profiles[] | select(.name==\"$PROFILE\") | .access_key_id + \" \" + .access_key_secret" ~/.aliyun/config.json)
fi
[[ -n "$AK" && -n "$SK" ]] || { echo "ERROR: could not read AK/SK for profile '$PROFILE'"; exit 1; }

# ── Upload to OSS ─────────────────────────────────────────────────────────────
# Ensure the bucket exists.  Apsara: apsara-oss CANNOT create buckets (the gateway
# serves a per-bucket TLS vhost, so a not-yet-existing bucket's SNI is rejected) —
# it must be pre-created in the console under the SAME account as this AK/SK.  So:
# if `ls` works we're done; otherwise try `mb` (public cloud) but treat
# BucketAlreadyExists as success (the bucket exists) rather than aborting.
echo "[5/6] Ensuring OSS bucket exists..."
if $OSS_CLI ls "oss://${OSS_BUCKET}/" \
     --endpoint="$OSS_ENDPOINT" --access-key-id="$AK" --access-key-secret="$SK" >/dev/null 2>&1; then
  echo "    ✓ bucket ${OSS_BUCKET} is accessible."
else
  _mb_out="$($OSS_CLI mb "oss://${OSS_BUCKET}" \
      --endpoint="$OSS_ENDPOINT" --access-key-id="$AK" --access-key-secret="$SK" 2>&1 || true)"
  if echo "$_mb_out" | grep -qi 'BucketAlreadyExist'; then
    echo "    ✓ bucket ${OSS_BUCKET} already exists — continuing (upload confirms access)."
  elif echo "$_mb_out" | grep -qiE 'error|denied|exception|StatusCode'; then
    echo "ERROR: cannot access or create OSS bucket '${OSS_BUCKET}':"
    echo "  ${_mb_out}"
    echo "  On Apsara, pre-create the bucket in the console under the SAME account as your AK/SK,"
    echo "  then set oss_bucket to it (apsara-oss cannot create buckets)."
    exit 1
  fi
fi

echo "[6/6] Uploading tarball + checksum to OSS (this will take a while)..."
$OSS_CLI cp "$TARBALL_PATH" "oss://${OSS_BUCKET}/${OSS_OBJECT}" \
    --endpoint="$OSS_ENDPOINT" --access-key-id="$AK" --access-key-secret="$SK" \
    --part-size=104857600 --parallel=10 --force

$OSS_CLI cp "${TARBALL_PATH}.sha256" "oss://${OSS_BUCKET}/${OSS_OBJECT}.sha256" \
    --endpoint="$OSS_ENDPOINT" --access-key-id="$AK" --access-key-secret="$SK" \
    --force

# Upload imageset-config.yaml as a sibling object next to the tarball.
# Phase 04 (ansible/playbooks/04-prepare-mirror.yml) downloads this onto
# the mirror ECS at import time.  Keeping it OUTSIDE the tarball means
# the isc can be re-uploaded standalone (after editing operator catalogs
# etc.) without re-shipping the 22 GB tarball.
echo "[6b/8] Uploading imageset-config.yaml as OSS sibling..."
$OSS_CLI cp "imageset-config.yaml" "oss://${OSS_BUCKET}/${OSS_OBJECT}.imageset-config.yaml" \
    --endpoint="$OSS_ENDPOINT" --access-key-id="$AK" --access-key-secret="$SK" \
    --force

echo "[6c/8] Uploading tag-mapping.tsv (commit-tag → digest aliases) as OSS sibling..."
$OSS_CLI cp "$TAG_MAPPING" "oss://${OSS_BUCKET}/${OSS_OBJECT}.tag-mapping.tsv" \
    --endpoint="$OSS_ENDPOINT" --access-key-id="$AK" --access-key-secret="$SK" \
    --force

# ── Generate + upload expected-images.txt ────────────────────────────────────
# 03b uses this to verify the mirror is complete after import: it queries
# Quay's catalog and fails fast if any image listed here is missing.
# Without this check, a partial mirror silently lets install start and then
# bootkube grinds for hours retrying upstream pulls that ultimately fail.
echo "[8b/8] Generating expected-images.txt from oc adm release info..."
EXPECTED_LIST="$WORK_DIR/expected-images.txt"
{
  oc adm release info --registry-config="$PULL_SECRET" \
    "quay.io/openshift-release-dev/ocp-release:${OPENSHIFT_PATCH_VERSION}-x86_64" \
    -o jsonpath='{range .references.spec.tags[*]}{.from.name}{"\n"}{end}' \
    2>/dev/null || true
  echo "$AI_AGENT_IMAGE"
  echo "$AI_INSTALLER_IMAGE"
  echo "$AI_CONTROLLER_IMAGE"
} | sort -u > "$EXPECTED_LIST"
echo "    → $(wc -l < "$EXPECTED_LIST") images expected in mirror"
$OSS_CLI cp "$EXPECTED_LIST" "oss://${OSS_BUCKET}/${OSS_PREFIX}/${CLUSTER_NAME}-${OPENSHIFT_VERSION}-expected-images.txt" \
    --endpoint="$OSS_ENDPOINT" --access-key-id="$AK" --access-key-secret="$SK" \
    --force

# ── Also fetch + upload mirror-registry installer to OSS ─────────────────────
# Why: mirror.openshift.com 307-redirects to access.cdn.redhat.com with a
# signed query string.  Cloud-init on the in-VPC mirror ECS can't reliably
# follow this from cn-* regions (cross-border, no Red Hat token).  By
# staging the installer in OSS alongside the image tarball, cloud-init pulls
# everything from one place (free VPC-internal traffic).
echo "[7/8] Fetching mirror-registry installer (~700 MB) from Red Hat..."
MR_VERSION="${MIRROR_REGISTRY_VERSION:-}"
if [[ -z "$MR_VERSION" ]]; then
  MR_VERSION=$(curl -sL https://mirror.openshift.com/pub/openshift-v4/clients/mirror-registry/ \
    | grep -oE 'href="[^"]+/"' | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | sort -V | tail -1)
  [[ -n "$MR_VERSION" ]] || { echo "ERROR: could not discover mirror-registry latest version"; exit 1; }
  echo "    → using mirror-registry $MR_VERSION (auto-detected; override with MIRROR_REGISTRY_VERSION=)"
fi

MR_TARBALL="$WORK_DIR/mirror-registry-${MR_VERSION}.tar.gz"
if [[ ! -s "$MR_TARBALL" ]]; then
  # developers.redhat.com is the redirect target; anonymous works, no Bearer token
  curl -fL --retry 5 --retry-delay 10 -o "${MR_TARBALL}.part" \
    "https://developers.redhat.com/content-gateway/file/pub/openshift-v4/clients/mirror-registry/${MR_VERSION}/mirror-registry.tar.gz"
  mv -f "${MR_TARBALL}.part" "$MR_TARBALL"
fi
ls -lh "$MR_TARBALL"

echo "[8/8] Uploading mirror-registry installer to OSS..."
$OSS_CLI cp "$MR_TARBALL" "oss://${OSS_BUCKET}/${OSS_PREFIX}/mirror-registry-${MR_VERSION}.tar.gz" \
    --endpoint="$OSS_ENDPOINT" --access-key-id="$AK" --access-key-secret="$SK" \
    --part-size=104857600 --parallel=10 --force

# Mark the "current" version so cloud-init can find it without knowing the version
echo -n "$MR_VERSION" > "$WORK_DIR/mirror-registry-version.txt"
$OSS_CLI cp "$WORK_DIR/mirror-registry-version.txt" \
    "oss://${OSS_BUCKET}/${OSS_PREFIX}/mirror-registry-version.txt" \
    --endpoint="$OSS_ENDPOINT" --access-key-id="$AK" --access-key-secret="$SK" --force

# OpenShift patch version marker — 04 reads this to fetch the matching oc-mirror
# from mirror.openshift.com.  Normally staged by ansible's mirror_stage_artefacts
# (Assisted: phase 02; Agent-based: phase 06a) — but ABI runs 04 BEFORE 06a, so
# stage it here from the build too, so 04 has it regardless of phase ordering.
echo -n "$OPENSHIFT_PATCH_VERSION" > "$WORK_DIR/openshift-patch-version.txt"
$OSS_CLI cp "$WORK_DIR/openshift-patch-version.txt" \
    "oss://${OSS_BUCKET}/${OSS_PREFIX}/openshift-patch-version.txt" \
    --endpoint="$OSS_ENDPOINT" --access-key-id="$AK" --access-key-secret="$SK" --force

# Stage oc-mirror in OSS too: 04 installs it on the mirror ECS, which reaches
# mirror.openshift.com only at ~20 KB/s on Apsara — pull it from internal OSS
# instead.  Download here (fast on the build host) and upload version-tagged.
OCM_TGZ="$WORK_DIR/oc-mirror-${OPENSHIFT_PATCH_VERSION}.tar.gz"
# Retry like the mirror-registry fetch above: mirror.openshift.com resets
# connections mid-transfer often enough that a bare curl loses the whole run at
# the very last step.  Download to a temp file and only then move it into place —
# testing -f alone would treat a truncated leftover as done and upload it.
if [[ ! -s "$OCM_TGZ" ]]; then
  curl -fL --retry 5 --retry-delay 10 -o "${OCM_TGZ}.part" \
    "https://mirror.openshift.com/pub/openshift-v4/clients/ocp/${OPENSHIFT_PATCH_VERSION}/oc-mirror.tar.gz"
  mv -f "${OCM_TGZ}.part" "$OCM_TGZ"
fi
$OSS_CLI cp "$OCM_TGZ" \
    "oss://${OSS_BUCKET}/${OSS_PREFIX}/oc-mirror-${OPENSHIFT_PATCH_VERSION}.tar.gz" \
    --endpoint="$OSS_ENDPOINT" --access-key-id="$AK" --access-key-secret="$SK" --force

# Publish the cache metadata only after all companion uploads succeed.
$OSS_CLI cp "${TARBALL_PATH}.buildinfo" "oss://${OSS_BUCKET}/${OSS_OBJECT}.buildinfo" \
    --endpoint="$OSS_ENDPOINT" --access-key-id="$AK" --access-key-secret="$SK" \
    --force

cat <<EOF

═══════════════════════════════════════════════════════════════════════
✓ Mirror artefacts ready in OSS

  Image tarball     : oss://$OSS_BUCKET/$OSS_OBJECT  ($TARBALL_SIZE)
  SHA256            : $(cat "${TARBALL_PATH}.sha256")
  mirror-registry   : oss://$OSS_BUCKET/$OSS_PREFIX/mirror-registry-${MR_VERSION}.tar.gz
  Version marker    : oss://$OSS_BUCKET/$OSS_PREFIX/mirror-registry-version.txt → $MR_VERSION

Next step — on your local ansible host:

  # Add to ansible/group_vars/all.yml:
  mirror_oss_object: $OSS_OBJECT

  # New public split install from the repository root. Choose ONE path.
  # Assisted Installer
  ansible-playbook -i ansible/inventory.yml ansible/playbooks/site.yml
  # Agent-based Installer
  ansible-playbook -i ansible/inventory.yml ansible/playbooks/site-agent.yml

  Apsara operators should continue docs/apsara/QUICKSTART.md.
  Existing mirror refresh requires Phase 03 state. Follow docs/MIRROR.md.
  Check converted manifests against docs/PLATFORM-VERSIONS.md before deployment.
═══════════════════════════════════════════════════════════════════════
EOF
