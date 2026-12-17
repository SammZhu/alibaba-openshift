# Provisioning the operator host (the "Helper") on a new Apsara environment

> **组合版本与 CSI 维护**。部署前按[操作指南](../PLATFORM-VERSIONS.md)准备两个固定版本的同级仓库。
> 在 `ansible/` 目录用 `ansible-playbook -i inventory.yml playbooks/platform-versions.yml` 离线核对。
> 变更存储类请使用新名称。停用和卸载前必须确认已升级到带保护机制的 CSI Operator。

Everything in this repo runs from one Apsara-internal ECS: ansible, the Apsara
Go tools, the container builds, and the mirror content build. Standing it up is
the first step on a new environment — `scripts/probe-endpoints.sh` and every
playbook need a machine inside the Apsara network to run on, so nothing else can
be discovered until this box exists.

`docs/apsara/DEPLOY.md` covers the run. This covers getting the box.

## What it does, which is why the requirements are what they are

| Job | Consequence |
| --- | --- |
| Runs ansible and `oc` | modest CPU |
| Builds the CAPA / CSI / CCM images (08b/08c/08d) with podman | needs podman + disk |
| Builds the mirror content (`mirror-build.yml`, ~1-2 h) | **the disk driver**: oc-mirror v2 keeps `~/.oc-mirror` as a blob cache |
| Renders every manifest (`delegate_to: local`) | the repo checkout lives here, and only here |
| SSHes to the mirror ECS at its **private** IP | must have a route to the stack VPC |

## Sizing

| | Documented minimum | Measured on the completed dyz7 Helper |
| --- | --- | --- |
| Instance type | — | **`ecs.s7-k-c1m2.2xlarge`** (8 vCPU / 16 GB) |
| Disk | ~60 GB **free** for the mirror build | **200 GB system disk, 93 GB used** after a full run; `~/.oc-mirror` alone 22 GB |
| OS | any dnf-based distro | `redhat_9_4_x86_64_20G_alibase_20240711.vhd` |
| ansible-core | see below | 2.14.18 (el9), Python 3.9.25 |

Three things that table does not say on its own.

**The system disk must be set at creation.** That image ships a 20 GB disk — the
`20G` in its name. dyz7's Helper runs on 200 GB because it was expanded when the
instance was created. Accept the default and the mirror build dies partway
through with no space.

**60 GB is the floor, not the plan.** It is what `mirror-build.yml` needs to
*complete*. A worked-through environment consumed 93 GB. Size for the 200 GB
that is known to be enough.

**Any RHEL 9-family distro works — but match the ansible version.**
`bootstrap-operator.sh` detects `dnf`/`yum`/`apt-get`/`zypper` and falls back to
pip when ansible is not packaged, and 00a installs through the generic
`ansible.builtin.package`. CentOS Stream 9, Rocky and Alma carry every package
00a needs (`skopeo`, `podman`, `golang`) under the same names.

The catch is version drift, not packaging. dyz7 runs **ansible-core 2.14.18 on
Python 3.9**, and that is what every playbook here has been exercised against.
CentOS Stream tracks ahead of RHEL 9, so it may hand you 2.17+ — and this repo
still has `until` conditions wrapped in `{{ }}`, which newer ansible-core
treats progressively less kindly. A failure from that looks like a problem with
the new environment and is not one.

If you take Stream, check `ansible-playbook --version` before the first run and
clear those `until` templates first. On a new environment there are already
enough unknowns without adding the automation's own runtime to the list.

(`docs/E2E-RUNBOOK.md` claims ansible-core 2.16+. The working Helper runs
2.14.18, so treat that as a floor nobody has verified rather than a real
requirement.)

**A CentOS Stream image will fail `dnf` on first use, and it looks like "no
internet".** Alibaba's CentOS Stream 9 image ships repos pointing at
`mirrors.cloud.aliyuncs.com` — the *public cloud's* internal mirror. No Apsara
deployment provides that host (dyz7 resolves it to 100.100.2.148 and then times
out on TCP 80, same as everywhere else). The symptom:

```
Errors during downloading metadata for repository 'baseos':
  - Curl error (28): Timeout was reached for
    http://mirrors.cloud.aliyuncs.com/centos-stream/9-stream/...
```

`Connection timed out`, not `Could not resolve host` — DNS answered, the route
did not. Easy to read as a missing EIP and go hunting in the wrong place.

The fix is one word apart:

```sh
sudo sed -i 's|mirrors.cloud.aliyuncs.com|mirrors.aliyun.com|g' /etc/yum.repos.d/*.repo
sudo dnf clean all
```

`mirrors.aliyun.com` is the public mirror and needs ordinary egress;
`mirrors.cloud.aliyuncs.com` is public-cloud-internal and has none here. A
subscribed RHEL image sidesteps this entirely by using `cdn.redhat.com`.

**The instance type will differ per environment.** Three Helpers, three
families, all 8 vCPU / 16 GB:

| dyz7 | ste3 | ste2 |
| --- | --- | --- |
| `ecs.s7-k-c1m2.2xlarge` | `ecs.s7-hg-k-c1m2.2xlarge` | `ecs.g6x-hg-k10-c1m2.2xlarge` |

The public cloud shares none of these shapes either. What
transfers is the *size* — 8 vCPU / 16 GB — so pick whatever the new environment
sells at that size. On a brand-new environment you have to read the console for
this, because `playbooks/tools-list-instance-types.yml` needs a working Helper
and `cloudcli` to run, which is the thing you are trying to create. Use it for
the *cluster* node types later, once this box is up.

Note the Helper is a plain RHEL box, not a cluster node, so the constraint that
binds the masters — `NvmeSupport` must not be `required`, because the RHCOS
agent image is virtio-only — does not apply here. The choice is wider than it is
for `control_plane_type`.

## Network

Three separate requirements; a box that satisfies two of them still blocks.

**1. Apsara OpenAPI + OSS — through the Squid proxy.** The AK/SK calls, the OSS
uploads, and `git clone` all go through it. Get the proxy address with the
environment.

**2. Registry pulls — DIRECT, not through the proxy.** On dyz7 the Squid proxy is
throttled to ~17 KB/s while a direct connection reaches quay.io at ~7 MB/s. The
mirror build therefore pulls direct and uploads through `apsara-oss`, and
`cloud_env` deliberately carries `APSARA_PROXY` but **not** `http_proxy`. If the
Helper on a new environment has no direct egress at all, the mirror build
strategy has to change — establish this early, because ~30 GB at 17 KB/s is not
a plan.

**3. A route to the mirror ECS's private IP.** Phases from 04 on SSH there
directly; a public jump-host EIP is not the model in a private cloud. Two
supported shapes (see DEPLOY.md §2):

- **Option B (default intent)** — the Helper keeps its own VPC and phase 03 peers
  the mirror VPC to it via a Router Interface pair. Set
  `apsara_peer_operator_vpc_id`. On dyz7 the Helper's VPC is `192.168.0.0/16`
  (its vSwitch `192.168.33.0/24`) while the cluster VPC is `10.0.0.0/16` — two
  non-overlapping ranges, which peering requires.
- **Option A (BYO-VPC)** — the mirror ECS is created inside the Helper's existing
  VPC. Set `existing_vpc_id` + `existing_vswitch_id`.

Option B needs the AK/SK to hold `vpc:CreateRouterInterface`,
`vpc:ConnectRouterInterface`, `vpc:CreateRouteEntry` and
`ecs:AuthorizeSecurityGroup`.

**4. Inbound SSH** for whoever operates it.

### Egress differs per environment — measure it, do not assume

Three environments, three different answers. Measured 2026-09-11:

| | dyz7 | ste3 | ste2 |
| --- | --- | --- | --- |
| `quay.io` | ✓ | ✓ | ✓ |
| `mirror.openshift.com` | ✓ | ✓ | ✓ |
| `goproxy.cn` | ✓ | ✓ | ✓ |
| **`github.com`** | ✓ | **0 of 7 attempts** | **1 of 13** |
| `proxy.golang.org` | — | blocked | blocked |

Everything `00a` needs works everywhere: the `oc` clients come from
`mirror.openshift.com`, and `GOPROXY` already defaults to `goproxy.cn` because
`proxy.golang.org` is Google-hosted and unreachable from China.

**Only `git clone` breaks**, and only on some environments. Sample it several
times before concluding either way — a single probe told us `mirror.openshift.com`
was blocked on ste2 when it answers `302` reliably, and told us GitHub worked
there when it succeeds once in thirteen tries.

## Obtain from whoever hands over the environment

- [ ] The ECS itself, sized as above, with a dnf repo it can reach
- [ ] Squid proxy address (`http://<host>:3128`)
- [ ] **One** account's AccessKey pair — see the warning below
- [ ] Organization ID and Resource Group ID (the `x-acs-*` tenancy headers)
- [ ] Region ID
- [ ] An OSS bucket, **pre-created in the account that owns the AccessKey**
- [ ] SSH access

### The one-account rule

**ROS, ECS, VPC, RAM and OSS must all use the same account's AccessKey.** The
`cloud_env` AK/SK builds the ROS stacks and the ECS instances, so the OSS bucket
must belong to that same account. Mixing them returns

```
AccessDenied: The bucket you access does not belong to you
```

with the endpoint, TLS and proxy all working correctly — which sends you looking
in the wrong place.

The bucket must be created in the owning account's console. `apsara-oss` cannot
create it: the gateway does per-bucket TLS vhosts, so a not-yet-existing bucket's
SNI is rejected before anything else happens.

## Bootstrap

One manual step, then a playbook.

```sh
# 1. git + ansible only   (drop PROXY= entirely where egress is direct)
PROXY=http://<squid>:3128 ./scripts/bootstrap-operator.sh

# 2. the repo -- see the note below: `git clone` does not work everywhere
export https_proxy=http://<squid>:3128
git clone <repo-url> /root/alibaba-openshift

# 3. everything else
cd /root/alibaba-openshift/ansible
ansible-playbook -i inventory.yml playbooks/00a-prepare-operator.yml \
  -e operator_proxy=http://<squid>:3128 -e cloud_platform=apsara
```

00a installs `git curl jq tar gzip rsync openssh-clients python3 python3-pip
skopeo podman` plus `golang` on Apsara, generates the SSH keypair, builds the
Apsara Go tools (`apsara-rpc`, `apsara-oss`), and fetches `oc` /
`openshift-install`. It is idempotent.

### Getting the repo in where GitHub is unreachable

On ste2 and ste3 `git clone` is not an option (see the table above). The repo,
and the sibling repos the playbooks reach for, have to be delivered from a
machine that can see both GitHub and the Helper.

Note **which** repos: `08`, `08b`, `08c` and `08d` resolve their sources as
`{{ playbook_dir }}/../../../<repo>` — the *parent* of alibaba-openshift. So the
working set is four directories side by side, not one:

```
<parent>/alibaba-openshift
<parent>/openshift-capi-alicloud
<parent>/alibaba-cloud-csi-operator
<parent>/cloud-provider-alibaba-cloud      # CCM, needed by 08d
```

Preserve each checkout's .git directory and run the offline platform check.
Exclude each repo's `bin/` when copying: those are build tools a Makefile
downloaded for the *copying* machine's architecture. Including them shipped 723
MB of darwin/arm64 binaries where 45 MB of source was wanted.

That leaves one thing unsolved on a GitHub-less Helper: `make build` wants to
download `controller-gen` and friends into `bin/` itself. Copy a populated
`bin/` from a Helper that could, or arrange another source.

### Client downloads

`mirror.openshift.com` is slow from China and the installer archive is much the
larger of the two. `-e operator_oc_only=true` fetches only `oc`; 06a extracts a
version-matched `openshift-install` from the mirror release later.

## Ready when

```sh
which oc skopeo podman git ansible-playbook
ls scripts/apsara/apsara-rpc/apsara-rpc scripts/apsara/apsara-oss/apsara-oss
df -h /            # expect the mirror build's ~60 GB to be available
curl -sI -x http://<squid>:3128 https://github.com  | head -1   # proxy path
curl -sI --max-time 10 https://quay.io              | head -1   # direct path
```

Then, and only then, `scripts/apsara/probe-endpoints.sh <domain-suffix>` has
somewhere to run, and the environment survey can start.

## Writing this environment's `all.yml`

Start from a **working** environment's `all.yml`, not from `all.yml.example`.
The example is a generic template; a file that has carried a cluster to green
has months of iteration in its structure and comments — which keys a private
cloud actually needs, and what constrains each value.

Copying it wholesale is the trap. A half-updated `all.yml` is worse than a blank
one: it looks complete while still pointing at the other environment's stacks,
VPC and mirror, so a playbook runs the new environment's credentials against the
old environment's resources.

```sh
scripts/apsara/adapt-all-yml.sh <reference all.yml> [output]
```

Run it on the target Helper. It reads the target's identity from the metadata
service, rewrites what it can determine, blanks what it cannot to
`CHANGEME-<key>`, and — the point of the exercise — **refuses to emit anything
if a single reference-environment value survives**.

Endpoints are derived by taking the shapes the reference environment actually
uses and swapping the environment name, then checking DNS. That beats guessing
naming conventions, because there are none to guess: one Apsara deployment
carries `ros.cloud.X`, `ecs-internal.cloud.X`, `ram-vpc.cloud.X`,
`dns-control.pop.cloud.X` and `oss-<region>-a.cloud.X` side by side. On ste2 all
six of dyz7's shapes resolved on the first try.

What it cannot fill divides in two:

| Needs a human | Needs credentials first |
| --- | --- |
| `AK` / `SK`, `ORG_ID` / `RG_ID` | `zone` / `zone2` / `zone3` (`DescribeZones`) |
| `oss_bucket` (pre-created, same account) | the four instance types |
| `mirror_init_password` | `system_disk_category`, `apsara_image_id` |

So it is two passes: run it, fill the left column, then resolve the right one
with `playbooks/tools-list-instance-types.yml` and `DescribeZones`.

### What it structurally cannot find

The script substitutes values for keys the reference file already has. A
capability the **target** has and the reference does not will not appear, because
nothing tells it the key exists.

That is not hypothetical. dyz7 has no NAS, so its `all.yml` carries no
`ENDPOINT_NAS` line at all — and ste2's candidate came out without one, even
though ste2's NAS is live. Its endpoint is
`nas-pub.<region>.cloud.<env>`, a shape no other service on that deployment
uses (`ecs-pub`, `vpc-pub`, `ros-pub`, `slb-pub` all fail DNS), so neither the
shape-reuse pass nor a naming guess would have reached it.

After running the script, check what the target environment actually offers
against what the reference did, and add the difference by hand.

A second kind of leftover is easier to miss, because it does not look
environment-specific at all: an **absolute path into the reference environment's
layout**. `cloud_cli` and `oss_cli` are full paths to binaries in the repo, and
on a host where the repo lives somewhere else they point at nothing — or worse,
at a stale checkout that happens to exist. They carry no environment name or
region, so the residue scan cannot see them as residue.

The script now rewrites paths containing `.../alibaba-openshift` to the repo it
is running from, and the residue scan flags any that still point elsewhere. The
failure it prevents:

```
fatal: [local]: FAILED! => "[Errno 2] No such file or directory:
  b'/root/alibaba-openshift/scripts/apsara/cloudcli'"
```

Loud here, because the path did not exist. It would have been silent on a host
that still had an old checkout at that path.

## Driving the phases with `sudo`

The playbooks install `oc` and `openshift-install` into `/usr/local/bin` and
then invoke them by name — about 114 `argv: [oc, ...]` call sites across the
phases. That works when ansible runs as root with a normal login PATH.

`sudo ansible-playbook` is not that. RHEL-family sudoers ships

```
Defaults secure_path = /sbin:/bin:/usr/sbin:/usr/bin
```

with no `/usr/local/bin`, so every one of those calls fails to resolve. The
first symptom is 00a reporting `oc MISSING` while `oc` sits exactly where 00a
installed it — a check that is now fixed, but the 114 call sites behind it are
not, and they fail later and less clearly.

Pick one, once:

```sh
# make sudo's PATH match what the phases expect
sudo sed -i 's|^\(Defaults[[:space:]]\+secure_path.*\)$|\1:/usr/local/bin|' /etc/sudoers
sudo visudo -c
```

```sh
# or use a root login shell, which already has the wider PATH
sudo -i
```

This comes up when the repos live outside root's home (see below), because then
reaching for `sudo` is the natural thing to do.

## If the checkout is not owned by the user running ansible

Keeping the repos somewhere other than root's home — a shared path, an operator
account's home — works, but git will not let root operate on a checkout it does
not own:

```
fatal: detected dubious ownership in repository at '<path>'
```

Grant it once per repo, for the account that runs the playbooks:

```sh
sudo git config --global --add safe.directory <parent>/alibaba-openshift
sudo git config --global --add safe.directory <parent>/openshift-capi-alicloud
sudo git config --global --add safe.directory <parent>/alibaba-cloud-csi-operator
```

This is a prerequisite of the layout, not a workaround for one task. `08b`, `08c` and
`08d` fetch and check out inside the sibling repos, so they hit the same wall —
and later, where the cause is further from the symptom.

The failure it produces first is the least obvious one. `go build` stamps
binaries with VCS metadata, so it runs `git status`; refused, it exits with

```
error obtaining VCS status: exit status 128
    Use -buildvcs=false to disable VCS stamping.
```

after the module downloads have already succeeded — which reads as a Go problem.
00a now passes `-buildvcs=false` for its own two tools, but that does not cover
the git operations in 08b/08c/08d. The CCM sibling must contain the
[reviewed fork commit](https://github.com/SammZhu/cloud-provider-alibaba-cloud/commit/2d9b5dc04b7c050e8cb321c698f78464640d9484).
`platform-sync.yml` manages CAPA and CSI only. Stage the CCM fork separately
or use 00a. See [offline build prerequisites](DEPLOY.md#4b-upgrade-an-existing-apsara-cluster).

## What does not travel between environments

Everything below held on the reference environment and broke on the next one.
The shape repeats: something that was never a property of the *deployment* — a
resolver address, a storage tier, a file's owner, whether a VM can boot — got
treated as one. The cost is rarely an error message; it is usually a wait.

| What | Looked like | Where it is now handled |
|---|---|---|
| Node resolvers (`apsara_node_dns`) | 5 nodes registered, then `0 hosts ready, 5 hosts not validated` for an hour | 06a probes them from the mirror ECS and fails (`scripts/apsara/dns-probe.py`) |
| NAS storage tier | PVC Pending, no reason given | `nas_storage_type`, see `docs/apsara/NAS.md` |
| Checkout ownership | `git fetch` refused, reported as a network failure | 00a registers `safe.directory` for each checkout |
| libguestfs appliance | phase 10 at 100% CPU, no output, forever | 10 probes it (below) |
| OperatorHub catalogs | every MCO drain wedged for 40 minutes | 08 disables them when the mirror carries no catalog |
| kubelet serving certs | three CSI checks "failed" against healthy volumes | the CAPA controller renews them (openshift-capi-alicloud #24); 08 now only asserts none are left pending, and 13 says when a verdict is inconclusive |
| NAS access group | PVC Pending: "The specified AccessGroup does not exist" | 08 creates the group and its VPC rule |
| NAS StorageClass parameters | `Forbidden: updates to parameters are forbidden` | Set a new csi_nas_class_suffix and migrate consumers |
| SLB tag service | CCM could neither claim nor delete its own CLB, and leaked one | CCM fork falls back to `Slb DescribeTags` on `InvalidAction.NotFound` |

### Nobody approves an ABI node's kubelet certificates

kubelet rotates its serving certificate and the new one takes effect only once
its CSR is approved. `machine-approver` approves those only for nodes backed by
a `machine.openshift.io` Machine — which ABI-installed nodes are not — and the
CAPA fork approves only its own CAPI machines. So on a 3+2 ABI cluster the
`cluster1-*` nodes accumulate pending CSRs and the `caworkers-*` ones do not.

The failure does not look like a certificate. When the cert expires, `oc exec`
and `oc logs` to that node return `remote error: tls: internal error`, and
whatever needed exec reports its own kind of failure instead. On ste2 that was
three CSI smoke checks reporting FAIL against PVCs that were Bound and healthy
— the same file read back fine the moment the CSRs were approved.

```bash
# is anything waiting?  (oc jsonpath has no null literal; use jq)
oc get csr -o json | jq '[.items[] | select((.status.conditions // []) | length == 0)] | length'
# can the API reach that kubelet at all?
oc get --raw "/api/v1/nodes/<node>/proxy/healthz"
```

08 approves them as its first task — before anything it applies or waits on,
since the MCO waits and readiness checks below it all depend on reaching a
kubelet.

### The libguestfs appliance may not boot at all

Phase 10 re-stamps `ignition.platform.id=aliyun` into the RHCOS boot partition
with `guestfish`, and every guestfish call boots a small appliance VM. On the
RHEL8 runner that takes seconds. On ste2's host it never finishes booting:

```
supermin: internal insmod ata_piix.ko
supermin: internal insmod virtio_blk.ko      <- stops here, then spins at 100% CPU
```

**The dividing line is the host CPU.** dyz7 is Intel; ste2 is Hygon — a
Chinese AMD-Zen derivative that reports `vendor_id: AuthenticAMD`, `cpu family
24` (Dhyana) and loads `kvm_amd`:

```
model name : Hygon C86 7285 32-core Processor
```

libguestfs launches the appliance with `-cpu max`, which hands the guest every
feature bit the host advertises. That is the plausible mechanism here, and it
is why "which distro / which kernel" is the wrong thing to look at — check the
CPU vendor first. (Whether a narrower `-cpu` keeps KVM's speed on Hygon is
untested; TCG was enough to get moving.)

Nothing upstream is broken, which is what makes it expensive to diagnose:
`/dev/kvm` is present, the CPU carries the virtualisation flags, `kvm_amd` shows
references, and a hand-rolled `qemu-kvm` starts normally. Only the appliance
hangs — with no error, no timeout and no output. Ansible's last task banner
still reads `Install libguestfs tooling` from two tasks earlier, so the reader
goes looking at dnf, which is fine.

Two measurements separate "slow" from "hung", and they are worth taking before
theorising:

```bash
# 1. Is the appliance burning CPU, or blocked?  20s of CPU in 20s = spinning.
Q=$(pgrep -f '[q]emu-kvm' | head -1)
a=$(awk '{print $14+$15}' /proc/$Q/stat); sleep 20
echo "ticks in 20s: $(( $(awk '{print $14+$15}' /proc/$Q/stat) - a ))"

# 2. Is it this image, or any image?  A 64MB scratch disk answers it.
timeout 180 guestfish -N /tmp/probe.img=disk:64M list-filesystems
```

Same host, same command, same minute:

| backend | rc | time | output |
|---|---|---|---|
| `LIBGUESTFS_BACKEND_SETTINGS=force_tcg` | 0 | **34s** | `/dev/sda: unknown` |
| KVM (default) | 124 | 240s | none (timeout) |

Phase 10 now probes this itself (90s, 32MB disk) and prints which backend it
chose and why. Hosts where KVM works keep the fast path — TCG is minutes where
KVM is seconds, so it is not something to enable everywhere because one host
needs it. `bootimage_force_tcg: true|false` skips the probe in either direction.

## Two Apsara quirks worth knowing before you touch anything

**`--DryRun` is not honoured.** The asapi gateway really performs the operation.
Never use it as a safe probe.

**Endpoints cannot be guessed.** They are assigned per deployment and read from
the console; the ones in use across two environments share no shape
(`ros.cloud.ste3.com`, `slb-vpc.cloud.dyz7.com`,
`dns-control.pop.cloud.ste3.com`). `probe-endpoints.sh` finds the ones that
happen to match a naming pattern and will silently miss the rest — see
`docs/apsara/NAS.md` for a worked example of that failure.
