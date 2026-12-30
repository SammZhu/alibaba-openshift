# OpenShift on Alibaba Cloud

[公有云 RAM Role + STS、组件独立 AK 与原生 Ansible 验证](docs/NATIVE.md)。安装和维护可直接执行，无需 AEVP。

[断网验证审批、OpenBao 换票、传输撤销与 EE 重建续传](docs/STS-OFFLINE.md#oss-resume)（仅模拟云端）。

[断网 CLI、OSS 与短期凭据三小时验证](docs/STS-OFFLINE.md)仅使用模拟服务。

AEVP 试点交付包请先按[离线预检](docs/PLATFORM-OPERATIONS.md#aevp-worker)核对三仓 Git 版本、公有云跳板机或 Apsara Helper / Peering 路径。首装按 10 → 创建专用身份 → 12 登记 → 巡检的顺序执行。保留 [Worker 峰值检查](docs/PLATFORM-OPERATIONS.md#aevp-worker)。不改变正式镜像版本。

[可选 P1 身份实验](docs/OIDC-P1.md)仅用于独占的公有云测试集群。仓库安装完成 07 或已有健康 RHDP 集群后，从 ansible 目录单独运行 `playbooks/identity-oidc.yml`。默认 `plan` 只读。旧版角色迁移前先看 [RRSA 只读对照](docs/OIDC-RRSA-AUDIT.md)，确认仅 Action 不同后按 RAM 指南执行 `migrate_role`。核对 [IMS 与 STS 接入点](docs/OIDC-RAM.md#endpoints)。[杭州 OSS 独立发布与对照](docs/OIDC-OSS.md) 和 [Route 指南](docs/OIDC-ROUTE.md)的 `publish` 写入托管资源，[独立 RAM 准备](docs/OIDC-RAM.md)的 `prepare_ram` 可创建 Provider 和 Role。见 [内置仓库探针构建](docs/OIDC-IMAGE.md) 和 [P1.8 预检、切换与回滚](docs/OIDC-ISSUER.md)。`preflight` 只读。首次切换用 `switch` 或联合入口 `apply`，均须明确授权和恢复快照。回滚使用独立 Playbook。`verify` 会创建和删除临时 Pod。

**[P2 组件身份](docs/OIDC-P2.md)**　在 ansible 目录运行 `ansible-playbook -i inventory.yml playbooks/identity-oidc-components.yml -e @oidc-p2.example.yml` 仅离线生成计划。CAPA 保留原 worker 配置。新候选 worker-v2 需显式指定机器命名空间和按量规格，尚待云端验证。可选 Ignition OSS 需另审私有 Bucket 和自动过期范围。默认 CCM 和 CSI 示例仅提供观察权限。默认 08 沿用原认证方式。已安装的 CAPA 可单独[切换 OIDC 或回滚](docs/OIDC-CAPA-08.md)，前向切换须先[核验候选镜像](docs/OIDC-CANDIDATE.md)，参见[开发项清单](docs/OIDC-ROADMAP.md)。共享 Provider 退场前必须先独立核对并撤销 P2 权限。

> [P3.1 隔离实机验收方案及预检](docs/OIDC-P3.md)　默认仅离线规划。初始环境和镜像分开核验，尚未实机验收。

> [P2.10 维护与卸载](docs/OIDC-LIFECYCLE.md)　先恢复旧认证，核对残留 Pod，再逐组撤信并验收。在线 99 检查工作负载，P1 退出不得用于共享 Provider。仅离线验证。

> [P2.9 CCM 身份迁移](docs/OIDC-CCM.md)　公有云已安装集群可离线规划节点、路由及负载均衡权限。默认仅节点查询，候选镜像未发布。切换包含停机窗口，原安装认证保持不变。

> [P2.8 CSI 身份迁移](docs/OIDC-CSI.md)　Disk 与 NAS 的控制器和节点分别绑定角色。默认认证不变。候选 Operator 和新 CRD 尚未发布，仅离线验证。切换后须先回滚再运行原 08 或变更后端。

> [P2.7 Worker 身份指南](docs/OIDC-WORKERS.md)　原 AK/SK 和 AssumeRole 命令保持默认。08 切换 OIDC 后，09、12 须带审批文件及 `-e capa_worker_identity=oidc`。此时 09 只读，11 停用，12 仅维护已登记的基础设施。仅离线验证。


**RHDP 退出**　到期前按 [P1.9 退出指南](docs/OIDC-EXIT.md) 使用 `playbooks/identity-oidc-exit.yml`。默认 audit 只读。先撤信，切换过 Issuer 时独立回滚，确认会话到期后再清理。双托管分别盘点和清理，内置构建需额外指定 `oidc_exit_build` 和原摘要文件。删除冲突时停止并重新盘点。99 不执行此步骤。杭州 OSS 的 RHDP 正反例和退出复跑已通过，未验证生产安装或业务授权。

> **ACM P0 可选模式**　已登记的独立安装可按[加密状态与 Worker 调度交接](docs/ACM-OFFLINE.md)运行离线验证。交接后由集中入口巡检和续期，暂停下文的本地 Worker 客户端与定时器。ACM 注册和双云实测仍待开展。

> **首次部署** 请先阅读[OLM 安全基线和 Worker 凭据操作指南](docs/PLATFORM-SECURITY.md)。
> 目前仅放行 OCP 4.20.50 及以上的 4.20 正式补丁。07 后从 `ansible/` 执行
> `ansible-playbook -i inventory.yml playbooks/platform-security-audit.yml`。08 会复查安全基线，避免 CSI 重复部署。
> 若启用 OADP，请在 08 前准备订阅、人工批准计划并验证安装。
> 完成 10 后按指南创建专用服务账号，再执行 12。新池使用 `capa-workers`。登记后从 `ansible/` 执行
> `ansible-playbook -i inventory.yml playbooks/platform-worker-client.yml` 检查期限和权限。
> 默认提前 30 分钟告警，`platform-worker-timer.yml` 需显式启用，剩余 15 分钟内才自动续期。
> 旧池不自动迁移，Phase 11 已停用。两种云均待实机验收。

> **当前组合为 CAPA v0.1.26 和 CSI Operator v0.1.16**，CSI 插件仍为 v1.35.3。
> v0.1.26 在创建实例前保存归属，删除前交叉核对实例 ID、UID 标签和网络。
> split 安装的 site-post、单独部署、CSI 维护和烟测都要求登记目标。直连环境必须保留安装目录的 `auth/kubeconfig`。
> 复用启动镜像前须核对原始导入记录。每次导入使用独立的 OSS 临时对象。
> 99 按确认的 UID 和云资源创建记录回收。Retain 卷、未处理的快照内容和归属冲突会阻止在线销毁。
> 旧快照、外部 NAS、未登记的网络和 OSS 残留需单独核查。CSI v0.1.16 仍可能接管无控制器属主的同名对象。
> 旧安装先按[归属登记与销毁预览](docs/TEARDOWN.md)核对历史 Worker。公有云和 Apsara 均待实机验收。
> 部署前按[操作指南](docs/PLATFORM-VERSIONS.md)准备两个固定版本的同级仓库。
> 联网准备时在 `ansible/` 运行 `ansible-playbook -i inventory.yml playbooks/platform-sync.yml`。
> 在 `ansible/` 目录用 `ansible-playbook -i inventory.yml playbooks/platform-versions.yml` 离线核对。
> 准备好 oc、PyYAML 和 jsonschema 后，从 `ansible/` 执行 `ansible-playbook -i inventory.yml playbooks/platform-compatibility.yml` 核对真实组合。
> 运行中的已登记集群可用[只读巡检、诊断、资源审计和销毁预览](docs/PLATFORM-OPERATIONS.md)。
> 安装后按[组合实机验收指南](docs/PLATFORM-REGRESSION.md)执行检查。默认只读，实测仅限隔离集群。
> [只读巡检](docs/PLATFORM-OPERATIONS.md)核对 Worker 与 ECS 归属、控制器和运行摘要，并统计长期异常。
> 中断后先核对检查点，按[回归恢复和验收](docs/PLATFORM-REGRESSION.md)、[私有推送恢复](docs/PLATFORM-VERSIONS.md#私有推送恢复)或[删除中断](docs/TEARDOWN.md#删除中断)处理。
> 从 `ansible/` 执行 `ansible-playbook -i inventory.yml playbooks/platform-acceptance.yml` 复核本机已登记的验收证据。
> 变更不可变存储参数时请使用新类名。停用或卸载前确认 v0.1.16 已就绪，等待回收结束，保留保护 finalizer。
> Apsara 凭据轮换请重跑 Phase 08。关闭 CSI 管理仍会按 CCM 开关维护凭据。
> 13–15 每轮新建命名空间，失败现场可能继续计费。请按[安装后指南](docs/POST-INSTALL.md)核对 UID 和清理状态。

Installing OpenShift Container Platform on Alibaba Cloud using the **External Platform** approach, modeled after [oracle-quickstart/oci-openshift](https://github.com/oracle-quickstart/oci-openshift).

Supports two installation methods via the same ROS template — choose `InstallationMethod` when creating the stack.

> **👉 想直接动手？**
> - **📚 全部文档索引**：[`docs/README.md`](docs/README.md) —— 按主题分组的所有参考文档导航
> - **全自动（推荐）**：[`ansible/README.md`](ansible/README.md) —— 分阶段安装与只读审计
> - **专有云 Apsara Stack（私有云）**：[`docs/apsara/QUICKSTART.md`](docs/apsara/QUICKSTART.md) —— 从零装出一套集群：分段执行，首次在 10 后配置凭据（`playbooks/site-apsara.yml`）
> - **简要 split-flow 入口**：[`QUICKSTART.md`](QUICKSTART.md) —— 一页内跑通 + 故障排查链接
> - **LEGACY 单栈 / 手动控制台流程**：[`QUICKSTART-LEGACY.md`](QUICKSTART-LEGACY.md) —— 手工参考，CCM 渲染使用 Ansible
> - **手动控制台流程深度解析（LEGACY 单栈）**：[`docs/legacy/test-walkthrough.md`](docs/legacy/test-walkthrough.md) —— 每步含预期输出 + 控制台操作，仅当排查 Ansible 自动化失败时参考
> - **China region / 跨境拉 quay.io 不稳**：[`docs/MIRROR.md`](docs/MIRROR.md) —— 私有 mirror 完整方案（架构 / 成本 / 工作流 / 故障排查）
> - **Alibaba CCM（platform=external 契约 / image / config / 升级）**：[`docs/CCM.md`](docs/CCM.md) —— CCM 设计 + 踩坑表
> - **Teardown 模式**（cluster / mirror / both / 各种 flag）：[`docs/TEARDOWN.md`](docs/TEARDOWN.md)
> - **Mirror snapshot 生命周期**（05 创建 / 03 fast-path / 99 删除 / 互斥规则）：[`docs/SNAPSHOT.md`](docs/SNAPSHOT.md)
> - **CAPI 升级与资源所有权**：[`docs/CAPI-UPGRADES.md`](docs/CAPI-UPGRADES.md) —— override 基线、并发保护和恢复前置条件
> - **Post-install 组件**（CAPA / CSI / OADP 部署步骤 + 当前路径与 OLM design 的差异）：[`docs/POST-INSTALL.md`](docs/POST-INSTALL.md)
> - **Bootstrap reboot / 节点挂住怎么恢复**（clone-vdb-to-vda hook、ReplaceSystemDisk vs RebootForce）：[`docs/bootstrap-reboot.md`](docs/bootstrap-reboot.md)
>
> 本 README 是设计参考。

---

## Architecture

**混合云管理与应用交付规划**　[ACM 与 AAP 架构提案](docs/ACM-MANAGED-SERVICE.md)覆盖阿里云公有云、Apsara 专有云及两者组成的[混合云](docs/ACM-MANAGED-SERVICE.md#混合云架构)。首期试点分别验收集群管理和[通过 ACM 与 OpenShift GitOps 部署同一应用](docs/PLATFORM-REGRESSION.md#混合云应用验收)。该集成尚未实现，现有安装流程保持不变。

The current recommended deployment uses **two decoupled ROS stacks** driven by
the Ansible Phase 00–08 playbooks.  A legacy single-stack flow is preserved
for reference (see "Legacy monolithic flow" below).

```
┌────────────────────────────────────────────────────────────────────────┐
│ Persistent — ros-templates/mirror-stack.yaml                            │
│ (created once by Phase 03; survives cluster rebuilds)                   │
│                                                                         │
│   VPC + VSwitches (×2) + NAT + EIP                                      │
│   NodeRamRole (Instance Principal — no AK/SK on nodes)                  │
│   Optional jump host (SSH bastion) + JumpHost SG                        │
│   Mirror ECS (Quay + Postgres + Redis) + 200 GB cloud_essd data disk    │
│                                                                         │
│   Outputs consumed by cluster-stack:                                    │
│     VpcId, PrivateVSwitchId{,2}, NodeRamRoleName,                       │
│     JumpHostSecurityGroupId, MirrorIp                                   │
└────────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Short-lived — ros-templates/cluster-stack.yaml                          │
│ (created by Phase 06; torn down freely with teardown_target=cluster)    │
│                                                                         │
│   Control-plane + worker SecurityGroups (+ cross-SG ingress)            │
│   API NLB + ServerGroups + Listeners (6443 / 22623)                     │
│   PrivateZone (api / api-int / *.apps / etcd-N) + reverse zones         │
│   3 × master ECS  + optional worker InstanceGroup                       │
│                                                                         │
│   Outputs: ApiLBEndpoint, master IPs, DynamicCustomManifest             │
└────────────────────────────────────────────────────────────────────────┘

Phase pipeline (driven by `ansible/playbooks/`, run via `site.yml` or one by one):

  00-preflight             sanity-check tooling, RAM, NLB service-linked role
  01-prepare-iso           download Discovery ISO + upload to OSS
  02-import-image          ImportImage → custom ECS image
  03-create-mirror-stack   create the persistent mirror-stack (fast-path:
                           restore from prior snapshot + custom image)
  04-prepare-mirror        oc-mirror d2m → push to Quay (idempotent, re-runnable)
  05-verify-mirror         smoke-test pulls + snapshot mirror vda + vdb
  06-create-cluster-stack  create the short-lived cluster-stack
  07-install-cluster       drive AI: register infra-env, boot nodes, inject mirror
                           CA + custom manifests (CCM, OVN MTU, ProviderID MCs),
                           wait for install-complete
  08-deploy-post-install   apply CAPA + verify Ingress SLB DNS

  99-teardown              tears down by `teardown_target=cluster|mirror|both`
                           (full matrix in docs/TEARDOWN.md)
```

For a fresh public split installation set `mirror_enabled: true` and
`enable_jump_host: true` in `ansible/group_vars/all.yml`. Phase 06 requires
network and RAM outputs from Phase 03. Prepare the [mirror](docs/MIRROR.md)
before running either installation wrapper.

For the **manual / console-driven Assisted or Agent-based flow** (no Ansible,
single legacy `create-cluster-LEGACY.yaml` stack), see "Legacy monolithic flow"
and the step-by-step sections lower in this file.

---

## Differences from OCI Approach

| Feature | OCI | Alibaba Cloud |
|---------|-----|---------------|
| IaC tool | Terraform (BSL licence) | ROS (native, no licence issues) |
| Installation method | Assisted or Agent-based | Assisted or Agent-based |
| Worker pool scaling | Manual Terraform `add-nodes` | **CAPA MachineDeployment** (declarative replica count) |
| CCM auth | Instance Principal | RAM Role on ECS (equivalent) |
| Dynamic Manifest | Terraform output | ROS `DynamicCustomManifest` output |
| Ingress SLB | Manual | CCM-managed (auto-created for LoadBalancer Services) |

---

## Prerequisites

| Item | Notes |
|------|-------|
| Alibaba Cloud account | Installer RAM role or direct AK profile (see below) |
| Red Hat account | OpenShift subscription + pull secret |
| `oc` CLI | Any version compatible with your OCP release |
| `openshift-install` | Agent-based only — download from [mirror.openshift.com](https://mirror.openshift.com/pub/openshift-v4/clients/ocp/) |

### Required RAM managed policies

For [STS installation](docs/NATIVE.md), grant infrastructure permissions to
the installer role. Restrict the source user to assuming that role. For direct
AK deployments the installer identity is the profile user. Grant runtime
permissions separately to the component identity.  `AliyunNLBFullAccess` is
easy to miss because NLB is a separate service from classic SLB — without
it Phase 03 fails with `Forbidden.NoPermission` when ROS tries to create
the API load balancer.

| Managed policy | Used by |
|---|---|
| `AliyunECSFullAccess` | ROS provisions ECS instances + disks; ImportImage |
| `AliyunVPCFullAccess` | VPC / VSwitch / NAT / EIP / SG |
| `AliyunNLBFullAccess` | **API server load balancer (NLB, not classic SLB)** |
| `AliyunSLBFullAccess` | CCM-managed LoadBalancer Services (post-install) |
| `AliyunRAMFullAccess` | ROS creates node RAM role + attaches policy |
| `AliyunROSFullAccess` | Stack CRUD |
| `AliyunPvtzFullAccess` | PrivateZone (`api`, `api-int`, `*.apps`, etcd records) |
| `AliyunOSSFullAccess` | Upload Discovery ISO + mirror tarball |
| `AliyunSTSAssumeRoleAccess` | Required by ImportImage's service-linked role |

These broad managed policies are a reference. Scope actions and resources by phase before production use.

### Mirror registry sizing (when `mirror_enabled: true`)

The mirror ECS hosts Quay + Postgres + Redis + oc-mirror's d2m staging
cache.  Peak runtime memory is 6-8 GB on top of Quay's ~3 GB resident
set; peak data-disk usage is ~100 GB during the brief window when the
downloaded tarball, the extracted chunks, the d2m cache, and Quay's
own datastorage all coexist.

| Resource | Minimum | Default in `mirror-stack.yaml` |
|---|---|---|
| Instance type | `ecs.g7.xlarge` (4 vCPU / **16 GB**) | `ecs.g7.xlarge` |
| Data disk | 200 GB cloud_essd | 200 GB |

Smaller types (`g7.large` 8 GB, `c7.large` 4 GB) get OOM-killed
during the chunk-extract phase of `oc-mirror v2 d2m`.  See
[docs/MIRROR.md → "附录 A — oc-mirror v1 → v2 迁移踩坑笔记"](docs/MIRROR.md#附录-a--oc-mirror-v1--v2-迁移踩坑笔记2026-05)
for the full failure-mode table and recovery cookbook.

---

## Two flows: split (recommended) vs monolithic (legacy)

This repo ships two flows for provisioning the infrastructure.

### Flow A — Split (mirror-stack + cluster-stack)  ← recommended

Two ROS stacks: `mirror-stack.yaml` (VPC, RAM, jump host, mirror
ECS — persistent) and `cluster-stack.yaml` (SGs, NLB, PrivateZone,
masters, workers — short-lived).  Cluster-stack reads mirror-stack
outputs (VpcId, VSwitches, NodeRamRoleName, JumpHostSGId, MirrorIp)
as parameters.

**Tearing down the cluster does not touch the mirror**, so the next
install skips the ~30 min mirror prep entirely.

**Installation method** (set in `group_vars`): `installation_method: Assisted`
→ `site.yml` (AI), or `installation_method: Agent-based` → `site-agent.yml`
(ABI, fully air-gapped). Both support HA (multi-AZ) and SNO (`cluster_topology:
sno`), then share `site-post.yml` for the CAPA/CSI worker plane. Use the
convenience wrappers rather than running every phase by hand:

```bash
# From the repository root, prepare the OSS content on the connected build host.
ansible-playbook -i ansible/inventory.yml ansible/playbooks/mirror-build.yml
# Assisted Installer (AI):
ansible-playbook -i ansible/inventory.yml ansible/playbooks/site.yml
# — or — Agent-based Installer (ABI, air-gapped):
ansible-playbook -i ansible/inventory.yml ansible/playbooks/site-agent.yml

# Prepare pinned siblings on a connected operator, or stage offline as documented.
ansible-playbook -i ansible/inventory.yml ansible/playbooks/platform-sync.yml
# Worker plane (CAPA + CSI), order 08a → 08 → 10 → 12:
ansible-playbook -i ansible/inventory.yml ansible/playbooks/platform-security-audit.yml
# 仅限已配置有效专用令牌的重跑。初装按安全指南分步执行至 10，创建客户端后再执行 12。
ansible-playbook -i ansible/inventory.yml ansible/playbooks/site-post.yml

```

### Installation identity and mirror upgrades

First installation runs through 07 without a prior Cluster ID. Phase 07 registers
the split installation. Before site-post, live maintenance or inspection of an
existing cluster, [verify the stored identity](docs/PLATFORM-OPERATIONS.md).
Apsara image builds run before enrollment. Keep the published CAPA v0.1.26,
CSI Operator v0.1.16 and CCM v2.14.0 pins. Replace bare mirror digest overrides
with [reviewed conversion records](docs/PLATFORM-VERSIONS.md#镜像来源与升级失效).
Rebuild old Apsara receipts with 08b/08c and, for CCM, 08d before reuse.

### Before removing a split cluster

Phase 07 records the OpenShift Cluster ID and stack details in `ansible/state.yml`.
Phase 12 records verified pool UIDs and ECS IDs. For older installs or after
worker replacement, follow [registration and recovery](docs/TEARDOWN.md) first.
Pause autoscaling and other writers, back up data and review this read-only plan.

```sh
ansible-playbook -i ansible/inventory.yml ansible/playbooks/99-teardown.yml -e teardown_target=cluster -e teardown_plan_only=true
```

Only on a dedicated cluster, confirm the stack IDs, VPC, cluster and worker list.
The following command prompts before **cluster-wide** LoadBalancer, PVC and
consumer cleanup, CAPI scale-down and stack deletion. The mirror stays up.
Review PV reclaim policies and snapshot contents first. The plan lists evidence,
including tracked imports and network entries. Audit orphan disks, NAS, retained
zones and untracked network resources separately. See [scope and blockers](docs/TEARDOWN.md).

```sh
ansible-playbook -i ansible/inventory.yml ansible/playbooks/99-teardown.yml -e teardown_target=cluster
```

Use the original installation path to rebuild. See [worker smoke tests](docs/CAPA-SMOKE.md)
and [combined acceptance](docs/PLATFORM-REGRESSION.md) for isolated validation.

> `site.yml` drives `00 → 07`; `site-agent.yml` drives the ABI variant
> (`00 → 03/04/05 → 06 → 06a → 06b → 07`). Full step-by-step, prerequisites and
> the ABI ENI-first/reimage model: **[docs/E2E-RUNBOOK.md](docs/E2E-RUNBOOK.md)**
> (doc index: [docs/README.md](docs/README.md)).

### Flow B — Monolithic (legacy, single ROS stack)

One `create-cluster-LEGACY.yaml` stack contains everything (VPC + RAM +
optional jump host + mirror ECS + masters + NLB + PrivateZone).
Simpler to reason about; **tearing the cluster down also tears down
the mirror**, so each cluster rebuild re-runs the ~30 min mirror
preparation.

```bash
ansible-playbook -i ansible/inventory.yml ansible/playbooks/00-preflight.yml
ansible-playbook -i ansible/inventory.yml ansible/playbooks/01-prepare-iso.yml
ansible-playbook -i ansible/inventory.yml ansible/playbooks/02-import-image.yml
ansible-playbook -i ansible/inventory.yml ansible/playbooks/03-create-stack-LEGACY.yml          # ← monolithic stack
ansible-playbook -i ansible/inventory.yml ansible/playbooks/04-prepare-mirror.yml
ansible-playbook -i ansible/inventory.yml ansible/playbooks/07-install-cluster.yml

# teardown (uses the LEGACY-specific teardown playbook + teardown_from index):
ansible-playbook -i ansible/inventory.yml ansible/playbooks/99-teardown-LEGACY.yml \
  -e teardown_from=3 -e teardown_confirmed=true
```

> **完整 teardown 参考**：模式矩阵 / 互斥规则 / state 字段处置 / 典型场景 / 故障排查
> → [`docs/TEARDOWN.md`](docs/TEARDOWN.md)
> 包含 `teardown_target` × `teardown_preserves_ai` × `delete_mirror_snapshots` 所有合法组合。
> snapshot-restore 场景下用 `-e teardown_preserves_ai=true` 可把重建时间压到 ~10 min。

### Which to pick?

| Use case | Flow |
|---|---|
| Iterating on cluster install (frequent teardown + rebuild) | **A (split, recommended)** |
| Sharing one mirror across multiple clusters | A (split, with distinct ClusterName per cluster-stack) |
| One-shot proof-of-concept install | B (monolithic) |
| Limited Aliyun RAM permissions | B — split needs both RAM full access scopes |

The two flows write distinct fields in `state.yml`
(`mirror_stack_id` + `cluster_stack_id` for A vs `ros_stack_id` for B)
so they do not collide; teardown playbooks match accordingly
(`99-teardown.yml` for A, `99-teardown-LEGACY.yml` for B).

### One-time NLB service-linked role

If you've never used NLB on this account before, create its service-linked
role once — otherwise Phase 03 fails with `OperationDenied.ServiceLinkedRoleNotExist`:

```bash
aliyun resourcemanager CreateServiceLinkedRole \
  --ServiceName nlb.aliyuncs.com \
  --endpoint resourcemanager.aliyuncs.com \
  --profile <your-profile>
```

Phase 00 (`00-preflight.yml`) checks for this role and fails fast with the
exact command above if it's missing.

---

## Legacy monolithic flow — manual / console-driven

> The two sections below document the **legacy single-stack flow** driven by
> hand from the Red Hat Hybrid Cloud Console + Alibaba ROS Console, using
> `ros-templates/create-cluster-LEGACY.yaml`.  They are kept for reference
> and for users who cannot run Ansible.
>
> For the **recommended path** (Ansible Phase 00–08 against the split
> mirror-stack + cluster-stack), see [`ansible/README.md`](ansible/README.md)
> and the Architecture section above.

## Step-by-Step (legacy): Assisted Installer

### Step 0 — Import Discovery ISO as Custom ECS Image

> **This step is required before creating the ROS stack.**  
> ECS instances use an Alibaba Cloud image ID, not a URL.

1. Go to [cloud.redhat.com/openshift](https://cloud.redhat.com/openshift) → **Create cluster** → **Assisted Installer**
2. Set cluster name and base domain — note them down (they go into the ROS parameters too)
3. Download the **Discovery ISO**
4. Upload the ISO file to an Alibaba Cloud OSS bucket
5. In the ECS Console: **Images → Import Image**
   - OSS Object URL: your uploaded ISO
   - Architecture: `x86_64`
   - OS Type: `Linux`
   - Image Format: `ISO`
6. Wait for the import to complete (5–15 minutes)
7. Copy the resulting **Image ID** (e.g. `m-bp1xxxxxxxxxxxxxxxxx`)

### Step 1 — Provision Infrastructure

1. Open **Alibaba Cloud ROS Console** → Create Stack
2. Upload `ros-templates/create-cluster-LEGACY.yaml`
3. Fill in parameters:

   | Parameter | Value |
   |-----------|-------|
   | `ClusterName` | Same as Red Hat console |
   | `BaseDomain` | Your base domain (e.g. `example.com`) |
   | `InstallationMethod` | `Assisted` |
   | `ImageId` | Image ID from Step 0 |
   | `Region` | Target region |
   | `ZoneId` / `ZoneId2` | Two AZs in the region |
   | Instance types | Adjust for your workload |

4. Create the stack — wait ~10 minutes for completion
5. From the **Outputs** tab:
   - `InstallConfig` → paste into Red Hat console (replaces the console-generated one)
   - `DynamicCustomManifest` → save as `alibaba-ccm-config.yaml`

### Step 2 — Complete Installation in Red Hat Console

1. Discovery agents will appear in the console as nodes boot (~5 minutes)
2. Assign roles: **3 masters** + N workers
3. Go to **Custom manifests** → upload these **5 files**:

   | File | Source |
   |------|--------|
   | `alibaba-ccm-config.yaml` | ROS `DynamicCustomManifest` output |
   | `00-ovn-mtu.yaml` | `custom_manifests/00-ovn-mtu.yaml` |
   | `01-alibaba-ccm.yaml` | `custom_manifests/01-alibaba-ccm.yaml.j2` in this repo — **render first** (see below) |
   | `03-machineconfig-providerid-master.yaml` | `custom_manifests/03-machineconfig-providerid-master.yaml` |
   | `03-machineconfig-providerid-worker.yaml` | `custom_manifests/03-machineconfig-providerid-worker.yaml` |

   For this connected public legacy flow, run from the repository root with
   the actual cluster name and domain. Use a clean inventory without mirror settings.

   ```bash
   ansible-playbook -i ansible/inventory.yml ansible/playbooks/render-ccm.yml \
     -e cluster_name=my-cluster -e base_domain=example.com -e "ccm_output=$PWD/01-alibaba-ccm.yaml"
   ```

4. Click **Start installation** — takes ~45 minutes

### Post-Installation

```bash
# For standalone worker management follow the provider setup, including credentials.
# https://github.com/SammZhu/openshift-capi-alicloud/blob/main/docs/GETTING-STARTED.md

# Get Ingress SLB IP (CCM creates it automatically for the ingress-operator Service)
oc get svc -n openshift-ingress router-default -o jsonpath='{.status.loadBalancer.ingress[0].ip}'

# Add wildcard DNS record in Alibaba Cloud PrivateZone (or your public DNS):
# *.apps.<ClusterName>.<BaseDomain>  →  <Ingress SLB IP>
```

---

## Step-by-Step (legacy): Agent-based Installer

### Step 0 — Decide Parameters

Choose values for all parameters **before** generating the ISO — they must match between the ISO and the ROS stack:

```
ClusterName:   my-cluster
BaseDomain:    example.com
Region:        cn-wulanchabu
ZoneId:        cn-wulanchabu-a
RendezvousIp:  10.0.16.5   (must be within PrivateSubnetCidr 10.0.16.0/20)
```

### Step 1 — Generate Agent ISO

```bash
mkdir -p install-dir/openshift

# install-config.yaml — fill in pullSecret and sshKey
cat > install-dir/install-config.yaml <<'EOF'
apiVersion: v1
metadata:
  name: my-cluster
baseDomain: example.com
networking:
  networkType: OVNKubernetes
  clusterNetwork:
    - cidr: 10.128.0.0/14
      hostPrefix: 23
  machineNetwork:
    - cidr: 10.0.0.0/16
  serviceNetwork:
    - 172.30.0.0/16
compute:
  - name: worker
    replicas: 3
controlPlane:
  name: master
  replicas: 3
platform:
  external:
    platformName: AlibabaCloud
    cloudControllerManager: External
pullSecret: '<your-pull-secret>'
sshKey: '<your-ssh-public-key>'
EOF

# agent-config.yaml — rendezvousIP must match RendezvousIp ROS parameter
cat > install-dir/agent-config.yaml <<'EOF'
apiVersion: v1alpha1
kind: AgentConfig
metadata:
  name: my-cluster
rendezvousIP: 10.0.16.5
hosts: []
EOF

# Connected public legacy flow only. Match install-config.yaml and use a clean inventory.
mkdir -p install-dir/openshift
ansible-playbook -i ansible/inventory.yml ansible/playbooks/render-ccm.yml \
  -e cluster_name=my-cluster -e base_domain=example.com -e "ccm_output=$PWD/install-dir/openshift/01-alibaba-ccm.yaml"
cp custom_manifests/00-ovn-mtu.yaml install-dir/openshift/
cp custom_manifests/03-machineconfig-providerid-master.yaml install-dir/openshift/
cp custom_manifests/03-machineconfig-providerid-worker.yaml install-dir/openshift/
# Note: alibaba-ccm-config.yaml is added AFTER the ROS stack outputs are available

# Generate the agent ISO
openshift-install agent create image --dir install-dir/
# Output: install-dir/agent.x86_64.iso
```

### Step 2 — Import Agent ISO as Custom ECS Image

1. Upload `install-dir/agent.x86_64.iso` to Alibaba Cloud OSS
2. In the ECS Console: **Images → Import Image** (same steps as Assisted Step 0)
3. Copy the resulting **Image ID**

### Step 3 — Provision Infrastructure

1. Open **Alibaba Cloud ROS Console** → Create Stack
2. Upload `ros-templates/create-cluster-LEGACY.yaml`
3. Fill in parameters — use the **exact same values** chosen in Step 0:

   | Parameter | Value |
   |-----------|-------|
   | `InstallationMethod` | `Agent-based` |
   | `ImageId` | Image ID from Step 2 |
   | `RendezvousIp` | Same as agent-config.yaml |
   | Other params | Same as Step 0 |

4. Create the stack — nodes boot automatically from the agent ISO

### Step 4 — Add Dynamic Manifest & Monitor

```bash
# Save CCM ConfigMap from ROS Outputs → DynamicCustomManifest
# (contains actual Region/VPC/VSwitch values from the stack)
# Save it as:
cp /path/to/ros-output install-dir/openshift/alibaba-ccm-config.yaml

# Monitor installation
openshift-install agent wait-for bootstrap-complete --dir install-dir/
openshift-install agent wait-for install-complete --dir install-dir/
```

### Post-Installation

```bash
# For standalone worker management follow the provider setup, including credentials.
# https://github.com/SammZhu/openshift-capi-alicloud/blob/main/docs/GETTING-STARTED.md

# Get Ingress SLB IP and add *.apps DNS record (same as Assisted post-install)
oc get svc -n openshift-ingress router-default -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
```

---

## Node Auto-Scaling (CAPA)

Unlike the OCI approach (manual Terraform `add-nodes`), this implementation uses **Cluster API** for automatic scaling. See `examples/capi-machinedeployment.yaml` for a complete example.

```bash
# Scale workers
oc scale machinedeployment <cluster>-workers --replicas=5 -n openshift-cluster-api
```

---

## Repository Structure

```
alibaba-openshift/
├── ros-templates/
│   ├── mirror-stack.yaml                       # Split: persistent (VPC + RAM + jump + mirror ECS)
│   ├── cluster-stack.yaml                      # Split: short-lived (SGs + NLB + DNS + masters/workers)
│   └── create-cluster-LEGACY.yaml              # Legacy monolithic stack (single-stack flow)
│                                               #   Key output: DynamicCustomManifest
│                                               #     → save as alibaba-ccm-config.yaml
├── custom_manifests/
│   ├── 00-ovn-mtu.yaml                         # OVN geneve MTU pin              [install-time]
│   ├── 01-alibaba-ccm.yaml.j2                  # CCM: SA, RBAC, Deployment       [install-time, Jinja]
│   │   # CAPA (CRDs + RBAC + controller + webhooks + metrics) now lives in the
│   │   # provider repo's config/ kustomize SSOT — applied via `oc kustomize`.
│   ├── 03-machineconfig-providerid-master.yaml # kubelet ProviderID (master)     [install-time]
│   ├── 03-machineconfig-providerid-worker.yaml # kubelet ProviderID (worker)     [install-time]
│   ├── 04-csi-driver-cr.yaml                   # CSI driver CR template rendered by Phase 08
│   ├── 04-csi-catalogsource.yaml              # Optional OLM example pinned to the reviewed Catalog digest
│   ├── 05-oadp-*                               # platform-oadp.yml + Phase 08 (docs/PLATFORM-SECURITY.md)
│   └── butane/                                 # placeholder; MCs are hand-written today
├── ansible/
│   ├── playbooks/
│   │   ├── 00-preflight.yml … 08-deploy-post-install.yml   # split-flow phases
│   │   ├── 03-create-stack-LEGACY.yml                      # legacy monolithic create
│   │   ├── 99-teardown.yml          # split-flow teardown (teardown_target=…)
│   │   ├── 99-teardown-LEGACY.yml   # legacy teardown (teardown_from=…)
│   │   ├── mirror-rebuild.yml       # refresh mirror contents without touching cluster
│   │   └── site.yml                 # runs Phase 00→07 sequentially
│   └── tasks/                       # shared task includes (load_state, create_stack,
│                                    # mirror_defaults, refresh_tag_mapping, …)
├── docs/
│   ├── MIRROR.md                    # private mirror architecture + oc-mirror v2 cookbook
│   ├── TEARDOWN.md                  # teardown_target × _preserves_ai × snapshot matrix
│   ├── CCM.md                       # Alibaba CCM design + lessons learned
│   ├── csi-driver-design.md         # CSI driver layout (matches 04-csi-*.yaml)
│   ├── boot-image-import.md         # ISO → custom ECS image walkthrough
│   └── legacy/                      # frozen reference docs (LEGACY-flow
│                                    # walkthrough, design summary, validation
│                                    # checklist) — see docs/legacy/README.md
└── scripts/                         # legacy bash deployment scripts (RHEL8-only;
                                     # kept for reference — Ansible is the active path)
```

---

## ROS Template Parameters Reference

| Parameter | Default | Description |
|-----------|---------|-------------|
| `ClusterName` | — | OpenShift cluster name; must match Red Hat console |
| `BaseDomain` | — | Base domain (e.g. `example.com`) |
| `Region` | `cn-wulanchabu` | Alibaba Cloud region |
| `ZoneId` | — | Primary AZ (masters 1/2 + workers) |
| `ZoneId2` | — | Secondary AZ (master 3) |
| `ImageId` | — | Custom ECS image ID from imported ISO |
| `InstallationMethod` | `Assisted` | `Assisted` or `Agent-based` |
| `RendezvousIp` | `10.0.16.5` | Agent-based only: fixed IP for master-1 |
| `RamRoleName` | `openshift-node-role` | RAM Role name for instance principal |
| `VpcCidr` | `10.0.0.0/16` | VPC CIDR |
| `PrivateSubnetCidr` | `10.0.16.0/20` | Primary private subnet (masters 1/2 + workers) |
| `PrivateSubnetCidr2` | `10.0.32.0/20` | Secondary private subnet (master 3) |
| `ControlPlaneInstanceType` | `ecs.c6.2xlarge` | Master node instance type |
| `ComputeInstanceType` | `ecs.c6.xlarge` | Worker node instance type |
| `SystemDiskCategory` | `cloud_essd` | Disk type for all nodes |
| `SystemDiskSize` | `120` | System disk size in GiB |

## Maintenance validation

From the operator host use the Ansible entry points in QUICKSTART.md and
ansible/README.md; `site-post.yml` includes all four worker-plane prerequisites.
Credential Secrets are passed through stdin with no_log, not shell arguments.
Run `python3 scripts/scope_test.py`, `python3 scripts/credential_secrets_test.py` and
`python3 scripts/capi_overrides_test.py` (Ansible + PyYAML) before shipping
post-install changes. These tests use fake oc and create no cloud resources.
The CAPI override architecture remains subject to [CAPI-UPGRADES](docs/CAPI-UPGRADES.md).
