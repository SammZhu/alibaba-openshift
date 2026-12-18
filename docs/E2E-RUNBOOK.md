# End-to-End Install Runbook

> **首次部署** 请先阅读[OLM 安全基线和 Worker 凭据操作指南](PLATFORM-SECURITY.md)。
> 目前仅放行 OCP 4.20.50 及以上的 4.20 正式补丁。07 后从 `ansible/` 执行
> `ansible-playbook -i inventory.yml playbooks/platform-security-audit.yml`。08 会复查安全基线，避免 CSI 重复部署。
> 若启用 OADP，请在 08 前准备订阅、人工批准计划并验证安装。
> 完成 10 后按指南创建专用服务账号，再执行 12。新池使用 `capa-workers`。登记后从 `ansible/` 执行
> `ansible-playbook -i inventory.yml playbooks/platform-worker-client.yml` 检查期限和权限。
> 默认提前 30 分钟告警，`platform-worker-timer.yml` 需显式启用，剩余 15 分钟内才自动续期。
> 旧池不自动迁移，Phase 11 已停用。两种云均待实机验收。

> **当前组合为 CAPA v0.1.26 和 CSI Operator v0.1.16**，CSI 插件仍为 v1.35.3。
> 部署前按[操作指南](PLATFORM-VERSIONS.md)准备两个固定版本的同级仓库。
> 在 `ansible/` 目录用 `ansible-playbook -i inventory.yml playbooks/platform-versions.yml` 离线核对。
> 安装后按[组合实机验收指南](PLATFORM-REGRESSION.md)执行检查。默认只读，实测仅限隔离集群。
> 变更不可变存储参数时请使用新类名。停用或卸载前确认 v0.1.16 已就绪，等待回收结束，保留保护 finalizer。

Operational playbook for taking a brand-new Aliyun account from zero to a
running OpenShift cluster via this repo's Ansible flow.  Distilled from the
P0-3 verification run on 2026-05-31 — 8 real bugs found and fixed during
that run are listed under [Known gotchas](#known-gotchas-2026-05-31) below.

For architecture / design rationale see:
- [README.md](../README.md) — top-level overview, two-flow choice
- [QUICKSTART.md](../QUICKSTART.md) — current split-stack flow quick reference
- [CCM.md](CCM.md), [MIRROR.md](MIRROR.md), [POST-INSTALL.md](POST-INSTALL.md)
  — component deep dives
- Drive doc *"阿里云OpenShift — 预研、设计与开发总结 (v2.3)"* — project-level
  decision record

---

## 1. Audience and scope

You should be reading this if you are about to:

- Run `site.yml` from scratch against a freshly cleaned Aliyun account,
- Re-launch a cluster after `99-teardown.yml`,
- Resume a half-finished install (Stage 1/2/3 partial),
- Debug a stuck install.

Assumed configuration:

- `mirror_enabled: true` (disconnected/restricted-network path — the
  documented and tested production path on China-region accounts)
- `installation_method: Assisted` (this runbook covers the Assisted path via
  `site.yml`).  The **Agent-based Installer (ABI)** is also supported via
  `site-agent.yml` (`installation_method: Agent-based`) — fully air-gapped, no
  assisted-service dependency.  ABI supports both HA (3-master multi-AZ) and SNO
  (`cluster_topology: sno`, single node in zone1) — see [SNO-MODE.md](SNO-MODE.md#agent-based-abi-sno).

  **ABI network model — ENI-first via reimage (MAC↔hostname binding).**  For
  deterministic node names (including the rendezvous/node-zero, which an earlier
  DHCP-only + empty-`hosts[]` attempt left named after its MAC) the agent-config
  `hosts[]` binds each master's primary-ENI MAC → hostname, so the MACs must be
  known *before* the ISO is built.  ROS can't attach a pre-created ENI as an
  instance's primary NIC, so the cluster-stack is built in two phases:
    1. **06** (phase-1) creates the SGs/NLB/DNS and boots the 3 masters from a
       throwaway **placeholder** system image (Alibaba Cloud Linux; override via
       `abi_placeholder_image_id`) with their fixed IPs → auto primary ENIs.  It
       harvests each master's primary-ENI MAC into `state.yml`
       (`PrimaryNetworkInterfaceId` output → `DescribeNetworkInterfaces`).
    2. **06a** (`06a-build-agent-iso`) builds the agent ISO with `agent-config`
       `hosts[]` binding each MAC → `<cluster>-master-N` (+ `rootDeviceHints:
       /dev/vda`), then imports it to an ECS image (`ecs_image_id`).
    3. **06b** (`06b-reimage-masters`) `UpdateStack`s the cluster-stack with
       `ImageId = ecs_image_id`; ROS applies it as an in-place
       **ReplaceSystemDisk** (an "interruption", not a replacement) so each
       master keeps its ENI/MAC/IP and reboots into the agent image to install.
    4. **07** (`07-install-cluster-agent`) monitors via `openshift-install agent
       wait-for`, rewrites `*.apps`, and harvests the kubeconfig.
  Masters install **straight to `/dev/vda`** (no `vdb`, no clone hook): the
  minimal agent ISO runs its rootfs from RAM.

  **Multi-AZ control plane (ABI).**  ABI spreads the 3 masters one-per-AZ for
  real HA: master-1 in `zone` (`PrivateVSwitchId`, 10.0.16.0/20, alongside the
  mirror), master-2 in `zone2` (`PrivateVSwitch2Id`, 10.0.32.0/20), master-3 in
  `zone3` (`PrivateVSwitch3Id`, 10.0.48.0/20).  The mirror-stack creates the 3rd
  VSwitch only when `zone3` is set (Condition `HasZone3`); the cluster-stack gates
  the per-master VSwitch + NLB zone3 mapping + `48.0.10.in-addr.arpa` reverse zone
  on `IsAgentBased`/`HasZone3`.  **Assisted stays all-zone2 (zero regression).**
  Set in `group_vars/all.yml`: `zone3: cn-wulanchabu-c`,
  `private_subnet_cidr3: 10.0.48.0/20`, `rendezvous_ip: 10.0.16.5` (master-1 in
  zone1; master-2/3 use the ROS defaults 10.0.32.6 / 10.0.48.7).  capa-worker's
  dynamic /24 allocator (phase 12) runs after the mirror stack and skips
  10.0.48.0/20, taking 10.0.64.0/24+.
  > **Tradeoff:** real HA, but if the control-plane instance type is temporarily
  > out of stock in *any* of the 3 zones at create time, the whole stack create
  > fails (all-zone2 was the stock-safe fallback).  Verify stock first:
  > `aliyun ecs DescribeAvailableResource --DestinationResource InstanceType
  > --InstanceType <type> --ZoneId <zone>`.

  **Air-gap.** The External-platform agent ISO is always *minimal* and fetches
  its ~1 GB rootfs over HTTP; `agent-config bootArtifactsBaseURL` points at an
  in-VPC HTTP server on the mirror ECS (`:8080`), so no public rhcos mirror.
  The ISO is built **on the mirror ECS** (in-VPC): the operator host only
  renders configs + orchestrates over ssh; the mirror ECS runs
  `openshift-install agent create image` (release pulled from its own
  `localhost:8443`), uploads to OSS (internal endpoint) + `ImportImage` via its
  instance RAM role.  So the **mirror** must be up before ABI runs.

  **Monitoring.** 07 is the authoritative ABI monitor: `openshift-install agent
  wait-for bootstrap-complete` then `... install-complete` on the mirror ECS,
  launched backgrounded (`poll: 0`, tracked via `async_status` → a meaningful
  "(N retries left)" countdown, full output dumped on completion).  For a fully
  streaming view run `scripts/abi-monitor.sh` in a second terminal (same
  `agent wait-for`).  Needs the cluster-stack SG to allow `:8090` from the VPC
  CIDR (the template adds this for Agent-based).  Live HA install validated
  end-to-end 2026-06-19 (3 nodes Ready incl. rendezvous=`<cluster>-master-1`,
  34/34 cluster operators Available).
- compact 3-node (`compute_count: 0`) — workers schedule on masters

---

## 2. Operator-box prerequisites

Run on a Linux box with reachable network egress to:

- `api.openshift.com` (Assisted Installer)
- `sso.redhat.com` (offline-token exchange)
- Aliyun OpenAPI endpoints for the target region

Tools (all must `--version` clean):

```
aliyun  (>= 3.3.x)
curl
jq
skopeo               # needed by build-mirror-tarball.sh
ansible-playbook     # ansible-core 2.16+
openshift-install    # matches openshift_version in group_vars/all.yml
oc                   # only used post-install to validate
```

Credentials and keys (paths can be overridden in `group_vars/all.yml`):

| File | Purpose | Source |
|---|---|---|
| `~/work/alibabacloud/pull-secret.txt` | OCP image pulls | <https://console.redhat.com/openshift/install/pull-secret> |
| `~/work/alibabacloud/offline-token` | refresh-token for AI API | <https://console.redhat.com/openshift/token> |
| `~/work/alibabacloud/sshkey/20231118_ed25519{,.pub}` | SSH into ECS | `ssh-keygen -t ed25519` |
| `aliyun configure` profile (`openshift-test` by default) | Aliyun OpenAPI calls | RAM user with full ECS / VPC / SLB / NLB / ROS / RAM / PVTZ / OSS / NAS |

Aliyun account requirements (00-preflight will fail with actionable
messages if missing):

- NLB service-linked role `AliyunServiceRoleForNlb` (created once per
  account; preflight prints the `aliyun resourcemanager
  CreateServiceLinkedRole` command if absent).
- OSS bucket matching `oss_bucket` in `all.yml` (globally unique name).
- ECS instance type stock in `region`/`zone`/`zone2` for control plane,
  mirror, jump host.

`group_vars/all.yml` (gitignored — copy from `all.yml.example`) — critical
fields:

```
cluster_name:        aliocp1
base_domain:         example.local
openshift_version:   "4.20.50"       # pin X.Y.Z, NOT channel
region:              cn-wulanchabu
zone:                cn-wulanchabu-a
zone2:               cn-wulanchabu-b
mirror_enabled:      true
mirror_oss_object:   "mirror-tarballs/{{ cluster_name }}-{{ openshift_version }}.tar"
mirror_private_ip:   "10.0.16.4"
aliyun_profile:      openshift-test
oss_bucket:          openshift-iso-samzhu-test
enable_jump_host:    true            # REQUIRED for the *.apps DNS rewrite
```

> **Jump host is mandatory.**  Phase 07 runs `oc` from the jump host to
> discover router-default pod hostIPs (the kubeconfig's `api.<cluster>.<base>`
> only resolves on PrivateZone, and the API NLB is `AddressType=Intranet`
> — operator box cannot reach it).  Without a jump host the DNS rewrite
> task fails fast.

---

## 3. Mirror tarball — one-time build

Run the cache check even if an OSS tarball exists. Its .buildinfo must match
the OCP patch, oc-mirror minor and all four CAPA and CSI image references.

```sh
# Configure group_vars/all.yml on the operator/build host, then:
cd ansible
ansible-playbook -i inventory.yml playbooks/mirror-build.yml
```

This is the supported operation entry point for both public and Apsara config.
It currently invokes `scripts/build-mirror-tarball.sh` as a lower-level build
helper; its internals have not all been migrated to native Ansible tasks.


The script (since 2026-05-31 commit `7054bfe`) automatically pins:

- OCP release imageset for the requested version
- 3 × rhai/* Assisted Installer images by digest
- Alibaba CCM `registry-cn-hangzhou.ack.aliyuncs.com/acs/cloud-controller-manager:v2.14.0`
- CAPA, CSI Operator, Bundle and Catalog from `ansible/vars/images.yml`

Allow for a ~25 GB tarball plus .sha256, .imageset-config.yaml, .tag-mapping.tsv,
installer tools and .buildinfo.

---

## 4. Assisted Installer (AI) — three-stage run (recommended)

Run each stage in `tmux`/`screen`, validate before advancing.  All
playbooks are individually idempotent.

### 4.0 tmux invocation template — ALWAYS set PYTHONUNBUFFERED

When `ansible-playbook` runs under tmux + `tee` (no TTY), Python's
stdout switches to block-buffering (~4 KB).  In `retries:N delay:60`
polling tasks (Phase A, Phase B, ROS poll, etc.) each retry emits
~80 bytes; buffering means up to 50 retries' worth of output sits
unflushed.  Result: log mtime appears frozen for 30+ minutes while
the playbook is actually progressing normally.  Observed 2026-06-05
P3-COST.2 verification run — appeared "hung" at Phase A for 30 min
when ansible was healthily retrying.

**Always launch tmux+ansible with `env PYTHONUNBUFFERED=1`**:

```bash
tmux new -d -s install \
  "env PYTHONUNBUFFERED=1 \
   ansible-playbook -i inventory.yml playbooks/site.yml \
   2>&1 | tee /tmp/install.log"

# Then tail.  Output now flushes line-by-line.
tail -f /tmp/install.log
```

Alternative: `python3 -u`-invoke ansible explicitly, but PYTHONUNBUFFERED
is the cleanest fix.  Affects only Python's own buffering; tee is
line-buffered to a file by default.

### Stage 1 — preflight + ISO + image (10–30 min)

```bash
cd ansible/
env PYTHONUNBUFFERED=1 ansible-playbook -i inventory.yml \
  playbooks/00-preflight.yml \
  playbooks/01-prepare-iso.yml \
  playbooks/02-import-image.yml \
  2>&1 | tee logs/stage1.log
```

Three `PLAY RECAP` lines, all `failed=0 unreachable=0`.  Verify:

```bash
# state.yml gains: cluster_id, infra_env_id, ecs_image_id, iso_path
grep -E '^(cluster_id|infra_env_id|ecs_image_id|iso_path):' state.yml

# Aliyun custom image is Available
aliyun ecs DescribeImages --RegionId $region --ImageOwnerAlias self \
  | jq '.Images.Image[] | select(.ImageName | startswith("openshift-"))'
```

### Stage 2 — mirror-stack + content (30–60 min)

```bash
env PYTHONUNBUFFERED=1 ansible-playbook -i inventory.yml \
  playbooks/03-create-mirror-stack.yml \
  playbooks/04-prepare-mirror.yml \
  playbooks/05-verify-mirror.yml \
  2>&1 | tee logs/stage2.log
```

Three `PLAY RECAP` lines, all `failed=0`.  Verify:

```bash
# ROS stack is CREATE_COMPLETE
aliyun ros ListStacks --RegionId $region \
  | jq '.Stacks[] | select(.StackName | endswith("-mirror"))'

# Both mirror ECS + jump host Running
aliyun ecs DescribeInstances --RegionId $region \
  | jq '.Instances.Instance[] | {InstanceName, Status, PrivateIp: .VpcAttributes.PrivateIpAddress.IpAddress[0]}'

# state.yml gains: mirror_stack_id, mirror_init_password, mirror_snapshot_*,
# jump_host_ip, mirror_node_ram_role, etc.

# Phase 05 creates the data-disk+system-disk snapshots that 03 reuses
# next time (fast-path).  Persisted in state.yml as mirror_snapshot_{data,system}_id.
```

If 04 hits `unauthorized` while pushing CCM to mirror (HTTP 401), see
[Known gotchas — bug 1](#1-mirror_init_password-cleared-by-teardown-while-snapshots-survived).

### Stage 3 — cluster-stack + install (60–90 min)

```bash
env PYTHONUNBUFFERED=1 ansible-playbook -i inventory.yml \
  playbooks/06-create-cluster-stack.yml \
  playbooks/07-install-cluster.yml \
  2>&1 | tee logs/stage3.log
```

Two `PLAY RECAP` lines.  06 is straightforward (~10 min, builds cluster
SGs, ApiNLB, PrivateZone, 3 master ECS).  07 is the long-poll phase; by
the time it returns:

- AI cluster `status: installed`
- All 34 cluster operators `Available=True Progressing=False Degraded=False`
- `~/openshift-install/<cluster>/auth/{kubeconfig,kubeadmin-password}` on disk
- kubeconfig copied to jump host at `/root/kubeconfig`
- PrivateZone `*.apps` rewritten from the bogon placeholder to a real
  router-default pod hostIP

Validate (run via the jump host since api-int is intranet-only):

```bash
ssh -i $sshkey root@$jumphost \
  'oc --kubeconfig=/root/kubeconfig get nodes -o jsonpath="{range .items[*]}{.metadata.name}{\"\t\"}{.spec.providerID}{\"\n\"}{end}"'
```

Every line should show ProviderID in `alicloud://<region>.<instanceID>`
form — proves the MachineConfig providerid injection + CCM init worked.

```bash
ssh -i $sshkey root@$jumphost \
  'oc --kubeconfig=/root/kubeconfig get co --no-headers' | awk '$3$4$5 != "TrueFalseFalse"'
```

Empty output ⇒ all cluster operators healthy.

### (Stage 4) — Post-install: CAPA / CSI / OADP

Out of scope for this runbook; see [POST-INSTALL.md](POST-INSTALL.md).
Phase 08 runs on the jump host inventory and is intentionally not
included in `site.yml`.

---

## 4b. Agent-based Installer (ABI) end-to-end

The fully air-gapped path (no assisted-service). Same mirror foundation as the AI
run; the cluster bring-up differs (ENI-first/reimage — see the model in
[§1](#1-audience-and-scope)). Drives `site-agent.yml`. Validated live 2026-06-22
(HA multi-AZ + SNO). For SNO specifics also see
[SNO-MODE.md](SNO-MODE.md#agent-based-abi-sno).

### 4b.0 group_vars (ABI-specific)

```yaml
installation_method: Agent-based
cluster_topology:    ha            # or: sno
rendezvous_ip:       10.0.16.5     # zone1 subnet; default is fine (master-1 lands in zone1)
# control_plane_type — ABI has hard constraints (06 preflight-asserts cores+NVMe):
#   HA  → must be sellable in ALL master AZs + >=4 vCPU      e.g. ecs.g7.xlarge
#   SNO → >=8 vCPU AND non-NVMe AND sellable in zone-a       e.g. ecs.g6.2xlarge
control_plane_type:  ecs.g7.xlarge
# HA multi-AZ also needs: zone / zone2 / zone3 + private_subnet_cidr3
```

Run the env-free preflight first (templates / instance type cores+NVMe / zone /
prereq files): `scripts/preflight-dryrun.sh` → expect `0 FAIL`.

### 4b.1 Run

Mirror stages (`03/04/05`) are identical to the AI run (Stage 2 above) — do those
first (or let `site-agent.yml` drive them). Then:

```bash
tmux new -d -s install \
  "env PYTHONUNBUFFERED=1 \
   ansible-playbook -i inventory.yml playbooks/site-agent.yml \
   2>&1 | tee /tmp/install.log"
tail -f /tmp/install.log
```

`site-agent.yml` order: `00 → 03/04/05 → 06 → 06a → 06b → 07` (no separate `02`;
image import is folded into `06a`):

| Phase | Does | `state.yml` gains |
|---|---|---|
| `06-create-cluster-stack` | phase-1: SGs/NLB/DNS + boot masters from a **placeholder** image (`abi_placeholder_image_id`), harvest each primary-ENI MAC | `abi_master_macs` (list), `master_mac1/2/3` |
| `06a-build-agent-iso` | build agent ISO **on the mirror ECS** with `agent-config hosts[]` (MAC↔`<cluster>-master-N`), import to ECS image | `ecs_image_id` (agent image) |
| `06b-reimage-masters` | `UpdateStack` `ImageId=ecs_image_id` → in-place ReplaceSystemDisk (keeps ENI/MAC/IP), reboot into agent image | — |
| `07-install-cluster-agent` | `openshift-install agent wait-for` (bootstrap → install-complete), `*.apps` rewrite | kubeconfig on disk + jump host |

> **Monitoring**: `07`'s `agent wait-for` runs async (stdout buffered). For a live
> stream use `scripts/abi-monitor.sh`, or `tail` `wait-bootstrap.log` /
> `wait-install.log` on the mirror ECS.

### 4b.2 Verify

```bash
# nodes named <cluster>-master-N (NOT a MAC) and Ready:
ssh -i $sshkey root@$jumphost 'oc --kubeconfig=/root/kubeconfig get nodes'
# all cluster operators healthy (empty output = all green):
ssh -i $sshkey root@$jumphost 'oc --kubeconfig=/root/kubeconfig get co --no-headers' | awk '$3$4$5 != "TrueFalseFalse"'
# HA: the 3 masters land in distinct AZs (a/b/c)
aliyun ecs DescribeInstances --RegionId $region | jq '.Instances.Instance[] | select(.InstanceName|contains("master")) | {InstanceName, ZoneId}'
```

`node-zero`/rendezvous showing `<cluster>-master-1` (not `00-16-3e-…`) confirms the
MAC↔hostname binding worked; matching MACs before/after the 06b reimage confirm the
in-place ReplaceSystemDisk kept ENI/MAC/IP.

### 4b.3 ABI-specific gotchas (live-hardened)

| Symptom | Cause | Fix |
|---|---|---|
| `CreateStack`/`UpdateStack` rejected (often `no_log`-hidden); SNO 8-core assert fails; reimage *"requires NVMe"* | `control_plane_type` wrong for ABI | SNO needs ≥8 vCPU **non-NVMe** sellable in zone-a (`ecs.g6.2xlarge`); HA needs a type sellable in **all** AZs (`ecs.g7.xlarge`). Verify with `DescribeInstanceTypes` (cores/NvmeSupport) + `PreviewStack` (zone). |
| `openshift-install` panics / `unknown field additionalNTPSources` | NTP put in install-config | `additionalNTPSources` is an **agent-config.yaml** field, not install-config. |
| `06a` reuses a stale ISO after a config change | resume guard | `agent create image` consumes its inputs on success; 06a only skips when the configs are already consumed, else it rebuilds — don't hand-edit the ISO. |
| wait-for: *"Cannot access Rendezvous Host"* | mirror→rendezvous `:8090` blocked | cluster-stack opens 8090 from VpcCidr under `IsAgentBased` (already in template). |
| bootstrap loops on *"clock is not synchronized"* (esp. a multi-AZ master with no egress) | no NTP reachable in that subnet during bootstrap | mirror-stack adds the NAT SnatEntry per AZ; `additionalNTPSources` (internal aliyun NTP) covers the pre-MachineConfig window. |

### 4b.4 Worker plane

With an existing worker client, run `site-post.yml` (order `08a → 08 → 10 → 12`) — see
[COMPONENTS-AND-ORDER](COMPONENTS-AND-ORDER.md#3-deployment-order-and-why) and
[POST-INSTALL](POST-INSTALL.md).

---

## 5. Idempotent re-run

Every phase is safe to re-run.  Specifically, **after a successful install,
re-running `playbooks/07-install-cluster.yml` is a 30-second no-op**
(commit `42d6493`):

- Pre-install block is gated `when: cluster_pre.json.status != 'installed'`
  → skipped entirely.
- Phase A poll exits immediately (cluster is already `installed`).
- Kubeconfig is re-downloaded fresh.
- DNS rewrite re-runs (idempotent UpdateZoneRecord).
- Phase B poll skipped via `when:`.

This is useful when you just want to refresh `kubeconfig`, sync DNS to a
new router pod after node reshuffle, or recover the kubeconfig on a
different operator box.

---

## 6. Known gotchas (2026-05-31)

Eight real failures hit during the P0-3 verification run, all fixed in
main on the same day.  If a future run reproduces any of these, the linked
commits show how the fix is shaped — useful for diagnosis if the fix
regresses.

### 1. `mirror_init_password` cleared by teardown while snapshots survived
- **Symptom**: `04-prepare-mirror.yml` task *"Ensure Alibaba CCM image is
  on mirror (pre-pull + push if missing)"* fails with `podman push ...
  unauthorized: access to the requested resource is not authorized`.
- **Root cause**: previous `99-teardown.yml` unconditionally cleared
  `mirror_init_password` in state.yml while preserving mirror snapshots.
  Next 03 fast-path restores Quay DB from snapshot (old password baked
  in) but cloud-init writes the freshly generated password into
  `/root/.docker/config.json`.  podman uses fresh value, Quay DB rejects.
- **Fix**: commit `4d22cc2` — preserve `mirror_init_password` whenever
  `delete_mirror_snapshots=false`.  Adds an auth sentinel
  (`podman login`) in 04 to fail-fast with an actionable message if a
  drift ever recurs.
- After retiring the cluster, follow [TEARDOWN.md](TEARDOWN.md) to plan
  mirror removal with `delete_mirror_snapshots=true` and rebuild from Stage 1.

### 2. IDMS task fails with censored `no_log: true` error
- **Symptom**: 04 fails at *"Build install_config_overrides JSON
  (imageDigestSources + CA)"* with `{"censored": "the output has been
  hidden due to the fact that 'no_log: true' was specified"}`.
- **Root cause**: a `# CAPA controller image ...` comment was inside the
  YAML `>-` folded scalar holding a Jinja `{{ ... }}` expression.
  Newlines fold to spaces, so `#` ended up inside the Jinja expression
  where it is not a valid token.
- **Fix**: commit `77019c1` — comments moved above the task as YAML
  comments; in-block warning notes the constraint.

### 3. Auth sentinel uses wrong Quay endpoint
- **Symptom**: 04 fails at *"Auth sentinel — verify state.yml password
  actually works against Quay"* with HTTP 401 even when the password is
  correct.
- **Root cause**: probe hit `/api/v1/user/` which is Quay's UI API
  (session cookie / OAuth required) — basic auth returns 401 for valid
  registry credentials.
- **Fix**: commit `dc95d96` — switch probe to `podman login`, the same
  token-auth flow `podman push/pull` use later.

### 4. CCM template `vars:` block self-references
- **Symptom**: 07 fails at *"Render Jinja manifests (01-alibaba-ccm.yaml)"*
  with `recursive loop detected in template string: {{ cluster_name }}`.
- **Root cause**: a `vars:` block on the template task bound
  `cluster_name: "{{ cluster_name }}"` — Ansible recurses resolving the
  binding into itself.
- **Fix**: commit `b1726c3` — drop the `vars:` block; play-scope vars
  from `group_vars/all.yml` are visible to the template module
  automatically.

### 5. CCM render assert false-positive on legitimate cluster name
- **Symptom**: 07 fails at *"Assert rendered CCM has no template
  residue and FQDN matches cluster"* with `FAIL: old hardcode
  'aliocp1.example.local' present`.
- **Root cause**: naive grep flagged the historical demo value
  `aliocp1.example.local`, but for any operator whose `cluster_name`
  happens to be `aliocp1` + `base_domain` `example.local`, the
  legitimate rendered FQDN matches that substring.
- **Fix**: commit `de7eb2d` — replace with positive assertion
  (rendered file must contain `value: api-int.<cluster_name>.<base_domain>`
  exactly).

### 6. `*.apps` DNS chicken-and-egg
- **Symptom**: install reaches AI status `finalizing` and sits there
  indefinitely.  `oc get co console` shows
  `RouteHealthAvailable: failed to GET route (...): context deadline
  exceeded`.
- **Root cause**:
  - `cluster-stack.yaml` seeds `*.apps` PrivateZone record to the
    `IngressVip` placeholder (`10.0.16.6` bogon).
  - On `platform=external`, ingress operator defaults to HostNetwork —
    no LoadBalancer Service is auto-created.  router-default binds
    master:80/443.
  - `console` operator probes `console-openshift-console.apps.<cluster>.<base>`
    — wildcard must point at a master IP, otherwise it times out
    forever.
  - Old `07-install-cluster.yml` ran the DNS-rewrite post-hook only
    AFTER the `installed` poll returned, but `installed` never arrived
    because of console.
  - Even if the post-hook had run, it called `oc` on the operator box.
    kubeconfig server URL is api.<cluster>.<base> (intranet only) and
    ApiNLB is `AddressType=Intranet` → oc silently returned empty
    → `when: _apps_target_ip | length > 0` skipped all PATCH tasks
    silently.
- **Fix**: commit `5f5622f` — split the poll into Phase A (until
  `finalizing or installed`) and Phase B (until `installed`).  Between
  them: download kubeconfig (AI allows during finalizing), scp to jump
  host, discover router pod hostIPs via `ssh root@jumphost oc ...`,
  then PATCH `*.apps`.  Add a hard `fail` on empty discovery result so
  this can never silently regress again.
- **One-shot recovery** (if stuck right now):
  ```bash
  # Find *.apps RecordId
  aliyun pvtz DescribeZoneRecords --ZoneId <forward_zone_id> \
    | jq '.Records.Record[] | select(.Rr == "*.apps")'
  # PATCH to any master IP from state.yml
  aliyun pvtz UpdateZoneRecord --RecordId <id> --Rr '*.apps' \
    --Type A --Value <master_ip1> --Ttl 60
  ```

### 7. Idempotent re-run on installed cluster hangs in "Poll for hosts to discover"
- **Symptom**: re-running 07 against an already-installed cluster hangs
  at *"Poll for {{ expected_hosts }} hosts to discover"* for 30 min then
  fails.
- **Root cause**: poll waits for hosts in `['known', 'known-unbound',
  'insufficient']`, but installed hosts have moved past those states.
- **Fix**: commit `42d6493` — wrap the entire pre-install section
  (poll-for-known + host PATCHes + manifest upload + ready poll +
  mirror-CA inject + trigger-install) in a `when:
  cluster_pre.json.status != 'installed'` block.  Re-run on installed
  cluster now skips straight to Phase A.

### 8. `oc` over ssh argv mangles jsonpath with embedded spaces
- **Symptom**: 07 fails at *"Discover hostIPs of router-default pods
  (run via jump host, inside VPC)"* with `error: name cannot be
  provided when a selector is specified` (oc).
- **Root cause**: ssh joins argv elements after `user@host` with single
  spaces and sends the resulting string verbatim to the remote shell.
  jsonpath `{range .items[*]}{.status.hostIP}{"\n"}{end}` contains
  literal spaces → remote shell re-splits → `{range` goes to `-o` and
  `.items[*]}{.status.hostIP}{"\n"}{end}` becomes a positional arg →
  `oc get pods <name>` collides with `-l`.
- **Fix**: commit `01bd934` — collapse the entire remote command into
  ONE shell-quoted argv element AND switch to the simpler jsonpath
  `{.items[*].status.hostIP}` which has no internal spaces.  Updated
  `until:` and `_apps_target_ip` to use `.split()` since IPs come back
  space-separated.

---

## 7. Recovery patterns

### Cluster install hung in `finalizing`
- Most likely gotcha 6 above (pre-fix).  After commit `5f5622f` this is
  handled automatically; the one-shot manual PATCH listed in the gotcha
  unblocks any stale install.

### Stage 2 mirror push failed (HTTP 401)
- Gotcha 1.  Run the recovery teardown command, then start from Stage 1.

### Ansible polling something forever
- Always check the live AI cluster + operators state via the jump host
  before assuming Ansible is hung — it usually isn't, but on long polls
  (`Wait for install-complete`, `Poll for {{ expected_hosts }} hosts to
  discover`) no output is printed between attempts.
- Process check:
  ```bash
  ps -o pid,wchan:30,cmd -p $(pgrep -f ansible-playbook)
  # hrtimer_nanosleep = sleeping in the delay between retries (healthy)
  # __x64_sys_poll    = blocked on a network I/O (HTTP/SSH)
  ```

### Need a fresh kubeconfig
- Re-run `playbooks/07-install-cluster.yml` (30-second no-op against an
  installed cluster — see [Idempotent re-run](#5-idempotent-re-run)).

### Clean slate (everything)
Use [TEARDOWN.md](TEARDOWN.md) to register older installations, preview
`teardown_target=both` with `delete_mirror_snapshots=true` and confirm
only after reviewing cluster-wide storage reclamation and worker IDs.

---

## 8. Version history

| Date | Change |
|---|---|
| 2026-05-31 | Initial — distilled from P0-3 verification run (commits 7054bfe → 01bd934).  Eight bugs found and fixed during the same run; all documented under "Known gotchas". |

## Maintenance and upgrades

For an existing installation with a valid worker client, the post-install entry point is `ansible-playbook -i inventory.yml playbooks/site-post.yml`
from the operator's ansible/ directory, not 08 alone from a new SSH session.
See [CAPI-UPGRADES](CAPI-UPGRADES.md) before changing CAPI/OCP versions.
