# Deploying on Apsara Stack — operator host setup + run

> **首次部署** 请先阅读[OLM 安全基线和 Worker 凭据操作指南](../PLATFORM-SECURITY.md)。
> 目前仅放行 OCP 4.20.50 及以上的 4.20 正式补丁。07 后从 `ansible/` 执行
> `ansible-playbook -i inventory.yml playbooks/platform-security-audit.yml`。08 会复查安全基线，避免 CSI 重复部署。
> 若启用 OADP，请在 08 前准备订阅、人工批准计划并验证安装。
> 完成 10 后按指南创建专用服务账号，再执行 12。新池使用 `capa-workers`。登记后从 `ansible/` 执行
> `ansible-playbook -i inventory.yml playbooks/platform-worker-client.yml` 检查期限和权限。
> 默认提前 30 分钟告警，`platform-worker-timer.yml` 需显式启用，剩余 15 分钟内才自动续期。
> 旧池不自动迁移，Phase 11 已停用。两种云均待实机验收。

> Phase 07 records the installed OpenShift Cluster ID. Follow [registration
> and teardown](../TEARDOWN.md) for upgrades and recovery. Use the original
> Apsara operator and cloudcli configuration. Preview before confirming any
> removal. The [isolated CAPA smoke](../CAPA-SMOKE.md#current-smoke) requires
> the mirrored Apsara controller build. Keep the original installation's
> `auth/kubeconfig` on direct routes. Maintenance checks the registered identity
> before staging it and on the actual writer. Review NAS, network dependencies
> and historic snapshots separately. Unverified cloud resources are preserved.


> **Installing for the first time?** Start at [QUICKSTART.md](QUICKSTART.md) —
> one config file, one command.  This file is the reference underneath it: what
> each step actually does, and why the order is what it is.

The hands-on companion to [ROS-AND-RPC.md](ROS-AND-RPC.md) (which explains the
template transform + ROS parameters).  It captures the setup done to run the
install flow on a private cloud: building the local tools, wiring config, and the
OSS/network specifics that are not obvious.

Everything here is Apsara-only. Public cloud is unaffected (defaults keep every
call on the `aliyun` CLI).

## Topology

| Host | Role | Reaches |
| ---- | ---- | ------- |
| **operator** (Apsara-internal ECS, e.g. the "Helper") | runs ansible + the tools | Apsara OpenAPI + OSS **via the Squid proxy**; GitHub via the proxy |
| **mirror ECS** (in the stack VPC, private subnet) | hosts Quay; runs the OSS downloads over SSH | OSS from inside the VPC (egress via the stack NAT) |
| **jump host** (optional) | oc / in-cluster access | cluster API |

## One-time: account + credentials

**All of ROS, ECS, VPC, RAM, and OSS must use ONE account's AccessKey.** The
`cloud_env` AK/SK builds the ROS stacks and the ECS instances, so the OSS bucket
must belong to (or be accessible by) that **same** account — otherwise OSS returns
`AccessDenied: The bucket you access does not belong to you` even though the
endpoint/TLS/proxy are all fine. Don't mix a bucket created by a different console
account with a different account's AK/SK.

OSS bucket: create it in the **owning account's** console (apsara-oss cannot
create a bucket — the gateway does per-bucket TLS vhosts, so a not-yet-existing
bucket's SNI is rejected). Then set `oss_bucket` to it.

## 1. Prepare the operator host (automated)

> Standing up the box itself — sizing, the three separate network requirements,
> and what to obtain from whoever hands over the environment — is in
> [OPERATOR-HOST.md](OPERATOR-HOST.md). Start there on a new Apsara environment;
> nothing here can run until that machine exists.

On a brand-new box, one manual step installs git + ansible; everything else is a
playbook (`playbooks/00a-prepare-operator.yml`): OS packages (git/curl/jq/tar/
skopeo/podman/golang), the SSH keypair, the Apsara Go tools, and bootstrap
oc/openshift-install.

```sh
# 1. bootstrap: git + ansible only  (PROXY= the Squid proxy, if egress needs one)
PROXY=http://<squid-host>:3128 ./scripts/bootstrap-operator.sh

# 2. get the repo (git is configured for the proxy by the playbook; for the first
#    clone, export it here)
export https_proxy=http://<squid-host>:3128
git clone <repo-url> /root/alibaba-openshift

# 3. prepare everything else
cd /root/alibaba-openshift/ansible
ansible-playbook -i inventory.yml playbooks/00a-prepare-operator.yml \
  -e operator_proxy=http://<squid-host>:3128 -e cloud_platform=apsara
```

Re-runnable; already-satisfied steps no-op.  After `group_vars/all.yml` exists,
the `-e` flags are unnecessary (it reads `cloud_env.APSARA_PROXY` +
`cloud_platform`).  To prepare a REMOTE box, add it to the inventory and pass
`-e operator_hosts=<host>`.

What it does (was manual before):

| Step | Detail |
| ---- | ------ |
| dnf/git proxy | `/etc/dnf/dnf.conf` + `git config --global http.proxy`, `http.version HTTP/1.1` (HTTP/2 is flaky via Squid) |
| packages | git, curl, jq, tar, gzip, rsync, openssh-clients, python3(+pip), skopeo, podman, golang (apsara) |
| SSH keypair | `ssh-keygen -t ed25519 -f {{ ssh_priv_key_file }} -N ""` if absent |
| Go tools | `apsara-rpc` (dynamic) and `apsara-oss` (**CGO_ENABLED=0**, static — phase 04 pushes it to the mirror ECS, a different OS) |
| clients | bootstrap `oc` + `openshift-install` into /usr/local/bin (06a extracts the version-matched pair from the mirror release) |

## 2. Config (group_vars/all.yml — single file, gitignored)

The operator's `all.yml` holds the whole Apsara config; **no `-e` extra-vars file
is needed** (a separate file duplicating keys already in all.yml caused
duplicate-key surprises). Keep one definition per key.

```yaml
# ── dispatch machinery (Apsara) ──
cloud_platform: apsara
cloud_cli: /root/alibaba-openshift/scripts/apsara/cloudcli
oss_cli:   /root/alibaba-openshift/scripts/apsara/apsara-oss/apsara-oss
cloud_env:
  CLOUD_PLATFORM: apsara
  AK: "<AK>"
  SK: "<SK>"
  REGION: "{{ region }}"          # reference the top-level region — don't repeat the value
  APSARA_PROXY: "http://<squid-host>:3128"
  ORG_ID: org-...
  RG_ID:  rs-...
  ENDPOINT_ROS: ros.cloud.ste3.com
  ENDPOINT_ECS: ecs.cloud.ste3.com
  ENDPOINT_VPC: vpc.cloud.ste3.com
  ENDPOINT_RAM: ram.cloud.ste3.com
apsara_image_id:     "aliyun_4_x86_64_20G_alibase_20260407.vhd"   # DescribeImages (ImageId == vhd name)
apsara_oss_endpoint: "https://oss-cn-wulan-ste3-d01-a.cloud.ste3.com"

# Computed OSS endpoints — copy from group_vars/all.yml.example.  These are NOT
# optional: several playbooks (04/06/99-teardown) reference _oss_pub_endpoint /
# _oss_int_endpoint, and a missing one raises a fatal undefined-var error.  On
# apsara both resolve to apsara_oss_endpoint.
_oss_pub_endpoint: "{{ apsara_oss_endpoint if (cloud_platform | default('public')) == 'apsara' else 'oss-' + region + '.aliyuncs.com' }}"
_oss_int_endpoint: "{{ apsara_oss_endpoint if (cloud_platform | default('public')) == 'apsara' else 'oss-' + region + '-internal.aliyuncs.com' }}"

# ── base config (Apsara values) ──
region: cn-wulan-ste3-d01
zone:   cn-wulan-ste3-amtest11001-a
zone2:  cn-wulan-ste3-amtest11001-a
mirror_instance_type: "ecs.g7x-k10-c1m2.2xlarge"    # image ∩ zone intersection
oss_bucket: <bucket owned by the cloud_env account>
mirror_enabled: true
# ... cluster_name, ssh_*_key_file, CIDRs, openshift_version — cloud-agnostic, unchanged
```

Also generate the SSH keypair the playbooks expect if absent:
`ssh-keygen -t ed25519 -f /root/.ssh/openshift_ed25519 -N ""`.

## 3. OSS specifics (the non-obvious part)

Apsara OSS is **not** reachable the way public OSS is. `apsara-oss` handles all of
this (see `scripts/apsara/apsara-oss`), but for the record:

- **Endpoint**: `https://oss-<region>-<zone>.cloud.ste3.com` — note the trailing
  zone segment (e.g. `-a`) and **https**. Confirm the exact domain in the OSS
  console (bucket domain shown as `<bucket>.<endpoint>`).
- **Via the proxy**: a **direct** connection lands on a default vhost and fails the
  TLS handshake with `tls: unrecognized name`. Route through `APSARA_PROXY`
  (apsara-oss reads it and uses `oss.Proxy`).
- **Internal CA**: skip cert verification (apsara-oss uses `oss.InsecureSkipVerify`).
- **Virtual-host addressing** (SDK default) — do NOT force path-style; the gateway
  serves `<bucket>.<endpoint>` and the wildcard cert matches that, not the bare
  endpoint.
- Quick check from the operator:
  ```sh
  AK=.. SK=.. APSARA_PROXY=http://<squid>:3128 \
    scripts/apsara/apsara-oss/apsara-oss ls "oss://<bucket>/" \
      --endpoint=https://oss-<region>-<zone>.cloud.ste3.com
  ```
  A real OSS reply (object list, or `AccessDenied`/`NoSuchBucket`) means the path
  works; `tls: unrecognized name` means it went direct / wrong endpoint.

### Reaching the mirror ECS (phase 04+) — two Apsara options

Phases from 04 on SSH into the mirror ECS at its **private** IP
(`mirror_private_ip`). `_ssh_root_mirror` proxies through `jump_host_ip` — but in
a private cloud we do **not** use a public jump-host EIP (unreliable / not the
model). The operator host must reach the mirror ECS's private IP directly. Pick
one (public cloud uses neither; both default off):

| | Option B — new VPC + auto peering | Option A — BYO-VPC |
| --- | --- | --- |
| mirror VPC | its own (identical to public cloud) | the operator's existing VPC |
| operator↔mirror | Router Interface peering (auto) | same VPC, direct |
| config | `apsara_peer_operator_vpc_id` | `existing_vpc_id` + `existing_vswitch_id` |
| teardown | 99-teardown unwinds the peering | delete the stack |
| isolation | mirror self-contained, doesn't touch operator VPC | mirror ECS/SG live in the operator VPC |

#### Option B — new VPC + automatic peering (default intent)

mirror-stack builds its own VPC (public-cloud-identical). Phase 03 then peers it
to the operator VPC — creates the Router Interface pair, connects it, adds the
routes both ways, and opens the mirror SG to the operator CIDR — via
`tasks/apsara_peer_vpc.yml`. 99-teardown reverses it (`tasks/apsara_unpeer_vpc.yml`)
before DeleteStack, so the RI never blocks VPC deletion.

```yaml
# leave existing_vpc_id / existing_vswitch_id EMPTY (that selects the new-VPC path)
apsara_peer_operator_vpc_id: vpc-xxxxxxxx    # the operator (Helper) VPC
# apsara_peer_operator_cidr: ""              # optional; derived from the VPC if empty
# apsara_peer_ri_spec: "Large.1"            # RI spec (Large.1 verified on ste3)
jump_host_ip: ""                             # no jump host; operator routes via the peering
```

Requires the AK/SK to have `vpc:CreateRouterInterface`/`ConnectRouterInterface`/
`CreateRouteEntry`/`ecs:AuthorizeSecurityGroup` (verified present on ste3
2026-08-09). **Apsara quirk:** the asapi gateway does **not** honour `--DryRun` —
it really performs the operation, so never use DryRun as a safe probe.

#### Option A — BYO-VPC (mirror in the operator's existing VPC)

Skip a new VPC entirely and **place the mirror stack in the operator's EXISTING
VPC** — same VPC, direct private connectivity, no peering. mirror-stack supports
this via two parameters (both default `""` → create a new VPC, so public cloud is
unchanged):

| Parameter | Meaning |
| --------- | ------- |
| `ExistingVpcId`     | when set, skip creating the VPC/subnets/NAT/EIP/SNAT |
| `ExistingVSwitchId` | the existing VSwitch (in that VPC) to place the mirror ECS in |

When `ExistingVpcId` is set the `CreateNetwork` condition turns off every network
resource; the mirror ECS's SG binds to `ExistingVpcId` and the ECS launches in
`ExistingVSwitchId`, reusing that VPC's existing NAT egress. The stack outputs
(`VpcId` / `PrivateVSwitchId` / ...) resolve to the existing ids so cluster-stack
still wires up correctly.

Config on the operator (`group_vars/all.yml`) — the operator is IN this VPC/subnet:

```yaml
existing_vpc_id:      vpc-xxxxxxxx           # the operator/Helper's VPC
existing_vswitch_id:  vsw-xxxxxxxx           # a VSwitch in it (mirror ECS lands here)
mirror_private_ip:    192.168.34.4           # a free IP in that VSwitch's CIDR
vpc_cidr:             192.168.0.0/16         # the existing VPC's CIDR — the mirror SG
                                             # allows 8443/8080/22 from VpcCidr, so this
                                             # must cover the operator's subnet for SSH
jump_host_ip:         ""                     # no jump host; operator has a direct route
```

Verify `ssh -i <key> root@<mirror_private_ip>` from the operator before running 04.
With a direct route, `_ssh_proxy_args` should be blank (no ProxyCommand needed).

> Public cloud: leave `existing_vpc_id`/`existing_vswitch_id` unset — mirror-stack
> creates its own VPC exactly as before.

### mirror-ECS side OSS (phase 04)

Phase 04 runs the large OSS downloads **on the mirror ECS** over SSH with
`--mode=EcsRamRole` (the instance RAM role). That requires:

1. `apsara-oss` present **on the mirror ECS**. Public cloud installs the `aliyun`
   CLI via cloud-init; for Apsara, **04 pushes the operator's `apsara-oss` to the
   mirror automatically** (task "(apsara) ensure apsara-oss is present on the
   mirror ECS", scp to the `oss_cli` path). Build it `CGO_ENABLED=0` (above) so the
   one binary runs on the mirror's OS too.
2. The mirror-ECS RAM role (`<cluster_name>-mirror-role`) attached with OSS read
   perms + the ECS metadata service reachable (STS). Verify:
   `curl -s http://100.100.100.200/latest/meta-data/ram/security-credentials/<cluster>-mirror-role`.
3. OSS reachable **from the mirror ECS**. The remote calls pass
   `--endpoint={{ _oss_int_endpoint }}` but do NOT inherit the operator's
   `APSARA_PROXY` (the operator's `cloud_env` isn't exported into the SSH session).
   If the mirror reaches OSS VPC-internally, nothing more is needed; if it needs
   the proxy (same `tls: unrecognized name` symptom as the operator did), the
   remote heredocs must export `APSARA_PROXY` — surfaces on 04's first OSS call.

## 3b. Build + ship the mirror content to OSS (prerequisite for 04)

04 downloads the OpenShift release + AI images (~25-30 GB) and the mirror-registry
installer from OSS. Those must be built + uploaded first — the bucket starts empty.

On the **operator/Helper** the Squid proxy is heavily throttled (~17 KB/s), but a
**direct** connection reaches quay.io at ~7 MB/s — usable. So build on the Helper
with registry pulls going **direct** and the OSS upload going through `apsara-oss`.

Run it via ansible (assembles the env from `group_vars`, dispatches OSS per
platform) — no hand-crafted env line:

```sh
cd /root/alibaba-openshift/ansible
ansible-playbook -i inventory.yml playbooks/mirror-build.yml
# ~1-2 h; follow progress with the log path it prints:  tail -f ../mirror-build-*.log
```

It reads `oss_bucket` / `openshift_version` / `cluster_name` / `region` /
`pull_secret_file` / `offline_token_file` from `all.yml`, points `OSS_CLI` at
`apsara-oss` and `OSS_ENDPOINT` at `apsara_oss_endpoint`, and passes the AK/SK from
`cloud_env`. `cloud_env` carries `APSARA_PROXY` for the OSS upload but not
`http_proxy`, so oc-mirror/skopeo pull direct. Use the [reviewed pair](../PLATFORM-VERSIONS.md) when refreshing an existing mirror.

Needs on the Helper: Red Hat pull-secret + offline token (paths in `all.yml`),
`skopeo` (the script installs oc-mirror from mirror.openshift.com — slow via the
CDN but ~180 MB one-time), and ~60 GB free disk. oc-mirror v2 keeps `~/.oc-mirror`
as a blob cache, so a dropped run resumes cheaply on re-run.

The mirror build stages the installer and the oc-mirror binary in OSS.

## 4. Run

For a fresh installation follow [QUICKSTART.md](QUICKSTART.md). From the configured
`ansible/` directory run

```sh
ansible-playbook -i inventory.yml playbooks/site-apsara.yml -e apsara_to=10
ansible-playbook -i inventory.yml playbooks/platform-security-audit.yml
# 完成安全指南第 2 节的专用客户端创建并确认成功后，再执行下一条
ansible-playbook -i inventory.yml playbooks/site-apsara.yml -e apsara_from=12
```

This prepares the mirror before 08b/08c. When CCM is enabled, 08d must run
before 06a embeds its digest in the ISO. Phase 08 follows 08a.

### 4b. Upgrade an existing Apsara cluster

Complete the [upgrade checks and mirror refresh](../PLATFORM-VERSIONS.md) through
step 3. Use the original state and a cluster with 08a already complete.
Run the following commands from `ansible/` on the Apsara operator.
Before upgrading, run the [offline combination check](../PLATFORM-OPERATIONS.md)
with `cloud_platform=apsara`. Keep the 08d CCM build digest for ISO and live
deployment separate from the public manifest. For this pair the mirror must contain CAPA v0.1.26 and CSI Operator v0.1.16.
Phases 08b and 08c produce `v0.1.26-apsara` and `v0.1.16-apsara` respectively. Verify each rebuilt digest in
the private mirror and the running deployment before scaling.
Prepare Go 1.26.12 or later and module access on the operator. Both source pins
now match their respective releases. Rebuild both local images to record their
base versions, full commits and mirror digests in state.yml. Old receipts without
the [base source record](../PLATFORM-VERSIONS.md#镜像来源与升级失效) must be rebuilt.
With CCM enabled also rebuild 08d before reusing its digest. For a running cluster
schedule a maintenance window for the two 08e steps below. The first scales CCM to zero.
The builds require Git, tar, file, make, Podman with --iidfile and --digestfile,
Skopeo, module access or a populated Go cache, and clean sibling repositories.
Use `-e platform_build_offline=true` to skip Git fetch only. The exact commit
must exist locally. The build detaches HEAD at that commit.

```sh
ansible-playbook -i inventory.yml playbooks/08b-build-capa-image.yml
ansible-playbook -i inventory.yml playbooks/08c-build-csi-operator-image.yml
ansible-playbook -i inventory.yml playbooks/platform-versions.yml
ansible-playbook -i inventory.yml playbooks/08-deploy-post-install.yml
```

Do not override the build refs or image tags. Phase 08 validates the pair and
applies the matching CRDs. Follow the [post-install checks](../POST-INSTALL.md)
and record worker and storage acceptance before production rollout.

Teardown of the persistent (mirror) stack needs RAM delete permissions the
sub-user may lack — see the teardown note in [ROS-AND-RPC.md](ROS-AND-RPC.md).

## 5. cloud-controller-manager

**The CCM is deployed by default**, on Apsara as well as public cloud
(`ccm_enabled` defaults to true). It was off on Apsara for a long time, and the
reasons it was off are worth keeping, because they are also the reasons it needs
a specific image.

### What had to be true first

Three claims used to stand in the way. Two turned out to be wrong when tested,
and the third was smaller than feared:

1. ~~*Endpoints are built in the public-cloud shape and cannot be changed.*~~
   The v2.x binary reads `ECS_ENDPOINT`, `VPC_ENDPOINT`, `SLB_ENDPOINT` and
   `NLB_ENDPOINT` from the environment, plus `ALICLOUD_CLIENT_SCHEME` for the
   HTTP/HTTPS choice — verified by reading the symbols out of the shipped image.
   The manifest passes all of them through from `cloud_env`.

2. ~~*Apsara requires the tenancy headers on every request, and the CCM cannot
   send them.*~~ The CCM genuinely cannot send them — there is no knob — but it
   does not have to. `scripts/apsara/ccmprobe` makes the same
   `DescribeLoadBalancers` call twice, with and without
   `x-acs-organizationid` / `-resourcegroupid` / `-regionid`, and this gateway
   returns the identical successful response either way. The headers matter for
   apsara-rpc's own calls; they are not a gateway-wide requirement.

3. **The SDK cannot decode what the gateway returns.** This one is real. Apsara
   serves `LoadBalancer.Tags` as a bare array where the SDK declares the
   documented `{"Tag": [...]}` object, so `DescribeLoadBalancers` comes back
   HTTP 200 with a complete body that the client discards. One tagged load
   balancer anywhere in the region breaks the call for everyone in it.

So the CCM needs an image whose SDK can parse the responses. `08d` builds one:
upstream v2.14.0 plus a forked SDK carrying one `UnmarshalJSON` that accepts
both shapes. **An install with `ccm_enabled` and a stock image will deadlock** —
see below.

The scope of that third problem was measured rather than guessed:
`ccmprobe shapecheck` walks a captured response body against the SDK's structs
by reflection and reports every disagreement at once. On
`DescribeLoadBalancers` it is exactly one field. Only that one call has been
measured; use the same tool on the others rather than assuming.

### Why a broken CCM deadlocks the install

`install-config` declaring `cloudControllerManager: External` makes kubelet run
with `--cloud-provider=external`, which taints every node
`node.cloudprovider.kubernetes.io/uninitialized:NoSchedule` until a CCM clears
it. A CCM that cannot reach its cloud never clears it: nothing schedules, OVN
never starts, nodes stay `NotReady`, and the install stalls at ~50% with no
error pointing anywhere near the CCM. Two installs died this way before it was
traced.

**If an install hangs with nodes NotReady and tainted `uninitialized`**, that is
this failure. Re-run with `-e ccm_enabled=false`, which omits the declaration
and drops the taint. The cost is ProviderID and LoadBalancer Services; api /
api-int / `*.apps` resolve through CloudDns to the node IP either way, so the
cluster itself is fine without it.

### Three things the install itself needs

Enabling the CCM makes it part of the boot chain: kubelet taints every node
`node.cloudprovider.kubernetes.io/uninitialized` and nothing schedules until
the CCM clears it. Each of these three, missing, deadlocks the install at
roughly 73% with the node `NotReady` and every other pod `Pending`. All three
were found the hard way on 2026-09-05, in this order, one per attempt.

**The image must be mirrored by digest in install-config.** Tag pulls are
redirected by an ImageTagMirrorSet, which needs a running cluster with MCO —
far too late. Only `imageDigestSources` in install-config is in force while the
first node boots, so the CCM repo has an entry there
(`registry-cn-hangzhou.ack.aliyuncs.com/acs/cloud-controller-manager`), and 08d
records the digest it pushed into `state.yml` for the manifest to reference.
Note 04 carries the same mapping for the Assisted-Installer path — a *different*
install-config. Having it there is not having it here.

**The credentials Secret must be optional.** 08 creates
`alibaba-ccm-creds`, and 08 cannot run until the cluster is up, which cannot
happen until the CCM runs. Required, the pod sits in
`CreateContainerConfigError`. Marked optional, the environment simply goes
unset and the credential chain falls through to the node RAM role, which has
the ECS permissions node initialisation needs. That is enough to lift the taint
and finish the install; 08 then writes the Secret and restarts the Deployment.

**The variable names are `ACCESS_KEY_ID` / `ACCESS_KEY_SECRET`,** not the SDK's
usual `ALIBABA_CLOUD_*`. Get them wrong and the CCM does not fail — it falls
through to the node RAM role, which can label nodes but cannot touch SLB, so
every LoadBalancer call returns Forbidden and reads like a missing permission.
The startup line says which identity is in use: `use ak mode to get token`
against `use ram role mode to get token`. Check it before believing anything
else about credentials.

### Adding it to a cluster installed without it

The manifest is baked into the agent ISO at install time, so a cluster
installed with `ccm_enabled=false` cannot gain the CCM by re-running a phase.
`08e` renders the same template and applies it live, in two deliberate steps:

```sh
ansible-playbook -i inventory.yml playbooks/08d-build-ccm-image.yml
ansible-playbook -i inventory.yml playbooks/08e-deploy-ccm.yml
# read the env it prints back off the live Deployment, then:
ansible-playbook -i inventory.yml playbooks/08e-deploy-ccm.yml -e ccm_scale_up=true
```

It stops at `replicas=0` on the first run so the environment can be read back
off the live Deployment before anything talks to the cloud. The scale-up run
snapshots the Node list first and fails loudly if any Node disappears.

That caution was aimed at the node controller deleting Nodes it could not match.
It cannot: the startup line reads `Loaded controllers: [node route service nlb]`
— there is no `cloud-node-lifecycle`, so this CCM has no code path that removes
a Node. Confirmed 2026-09-05 by leaving a Node whose instance had been deleted
in place for half an hour; the CCM never touched it. It has to be removed by
hand (`oc delete node`), and until it is, its kubelet keeps filing CSRs that the
approver rejects for having no matching Machine.

`cloud_env` must carry `ENDPOINT_SLB` (dyz7: `slb-vpc.cloud.dyz7.com`); nothing
needed it before, so older configs do not have it and `08e` asserts on it.
Note dyz7 has SLB but **no NLB** — every `nlb-*` hostname fails DNS.

### 销毁时保留 CloudDns 区域

先按[销毁指南](../TEARDOWN.md)预览。安装时可能复用已有区域，99 保留整个 PrivateZone。
从计划和 state.yml 的 `retained_private_zones` 核对区域 ID。拆除镜像栈前请 DNS 管理员核查
现有记录、关联 VPC 和其他使用方，只解除本次安装的依赖。共享区域不能整体删除。
