# Post-install components: CAPI / CSI / optional OADP

[可选 P1 身份实验](OIDC-P1.md)仅用于独占的公有云测试集群。仓库安装完成 07 或已有健康 RHDP 集群后，从 ansible 目录单独运行 `playbooks/identity-oidc.yml`。默认 `plan` 只读。旧版角色迁移前先看 [RRSA 只读对照](OIDC-RRSA-AUDIT.md)，确认仅 Action 不同后按 RAM 指南执行 `migrate_role`。核对 [IMS 与 STS 接入点](OIDC-RAM.md#endpoints)。[杭州 OSS 独立发布与对照](OIDC-OSS.md) 和 [Route 指南](OIDC-ROUTE.md)的 `publish` 写入托管资源，[独立 RAM 准备](OIDC-RAM.md)的 `prepare_ram` 可创建 Provider 和 Role。见 [内置仓库探针构建](OIDC-IMAGE.md) 和 [P1.8 预检、切换与回滚](OIDC-ISSUER.md)。`preflight` 只读。首次切换用 `switch` 或联合入口 `apply`，均须明确授权和恢复快照。回滚使用独立 Playbook。`verify` 会创建和删除临时 Pod。

**[P2 组件身份](OIDC-P2.md)**　在 ansible 目录运行 `ansible-playbook -i inventory.yml playbooks/identity-oidc-components.yml -e @oidc-p2.example.yml` 仅离线生成计划。CAPA 保留原 worker 配置。新候选 worker-v2 需显式指定机器命名空间和按量规格，尚待云端验证。可选 Ignition OSS 需另审私有 Bucket 和自动过期范围。默认 CCM 和 CSI 示例仅提供观察权限。默认 08 沿用原认证方式。已安装的 CAPA 可单独[切换 OIDC 或回滚](OIDC-CAPA-08.md)，前向切换须先[核验候选镜像](OIDC-CANDIDATE.md)，参见[开发项清单](OIDC-ROADMAP.md)。共享 Provider 退场前必须先独立核对并撤销 P2 权限。

> [P3.1 隔离实机验收方案及预检](OIDC-P3.md)　默认仅离线规划。初始环境和镜像分开核验，尚未实机验收。

> [P2.10 维护与卸载](OIDC-LIFECYCLE.md)　先恢复旧认证，核对残留 Pod，再逐组撤信并验收。在线 99 检查工作负载，P1 退出不得用于共享 Provider。仅离线验证。

> [P2.9 CCM 身份迁移](OIDC-CCM.md)　公有云已安装集群可离线规划节点、路由及负载均衡权限。默认仅节点查询，候选镜像未发布。切换包含停机窗口，原安装认证保持不变。

> [P2.8 CSI 身份迁移](OIDC-CSI.md)　Disk 与 NAS 的控制器和节点分别绑定角色。默认认证不变。候选 Operator 和新 CRD 尚未发布，仅离线验证。切换后须先回滚再运行原 08 或变更后端。

> [P2.7 Worker 身份指南](OIDC-WORKERS.md)　原 AK/SK 和 AssumeRole 命令保持默认。08 切换 OIDC 后，09、12 须带审批文件及 `-e capa_worker_identity=oidc`。此时 09 只读，11 停用，12 仅维护已登记的基础设施。仅离线验证。


**RHDP 退出**　到期前按 [P1.9 退出指南](OIDC-EXIT.md) 使用 `playbooks/identity-oidc-exit.yml`。默认 audit 只读。先撤信，切换过 Issuer 时独立回滚，确认会话到期后再清理。双托管分别盘点和清理，内置构建需额外指定 `oidc_exit_build` 和原摘要文件。删除冲突时停止并重新盘点。99 不执行此步骤。杭州 OSS 的 RHDP 正反例和退出复跑已通过，未验证生产安装或业务授权。

> **首次部署** 请先阅读[OLM 安全基线和 Worker 凭据操作指南](PLATFORM-SECURITY.md)。
> 目前仅放行 OCP 4.20.50 及以上的 4.20 正式补丁。07 后从 `ansible/` 执行
> `ansible-playbook -i inventory.yml playbooks/platform-security-audit.yml`。08 会复查安全基线，避免 CSI 重复部署。
> 若启用 OADP，请在 08 前准备订阅、人工批准计划并验证安装。
> 完成 10 后按指南创建专用服务账号，再执行 12。新池使用 `capa-workers`。登记后从 `ansible/` 执行
> `ansible-playbook -i inventory.yml playbooks/platform-worker-client.yml` 检查期限和权限。
> 默认提前 30 分钟告警，`platform-worker-timer.yml` 需显式启用，剩余 15 分钟内才自动续期。
> 旧池不自动迁移，Phase 11 已停用。两种云均待实机验收。

> Existing installations must [register their verified identity](TEARDOWN.md)
> before running site-post, standalone deployments (08, 08a, 08e), 09–15,
> CVO restore or CSI lifecycle operations. Phase 07 registers new split installations.
> Keep the original inventory, installation state, stack IDs, VPC and API endpoint.
> Direct access verifies `output_dir/auth/kubeconfig` before staging it. The writer
> checks `/root/kubeconfig` against the registered Cluster ID again, including on
> a jump host. Do not override the kubeconfig or run selected tasks out of sequence.
> Stop on a mismatch and restore the original route. Never enroll the unexpected cluster.
> Before installing v0.1.16, check existing CSI RBAC, workloads, driver and classes
> against the UID of `AlibabaCloudCSIDriver/cluster`. Stop on missing or different
> controller ownership. That release can adopt unowned objects.
> Pause other writers. Phase 12 reconciles in place, checks ownership and saves
> the converged worker identities. Investigate conflicts before retrying.
> Verify rollout of v0.1.26 and the original infrastructure identity before
> reducing a pool. If `ECSDeletionBlocked` appears, keep the finalizer in place.

> **当前组合为 CAPA v0.1.26 和 CSI Operator v0.1.16**，CSI 插件仍为 v1.35.3。
> 部署前按[操作指南](PLATFORM-VERSIONS.md)准备两个固定版本的同级仓库。
> 在 `ansible/` 目录用 `ansible-playbook -i inventory.yml playbooks/platform-versions.yml` 离线核对。
> 准备好 oc、PyYAML 和 jsonschema 后，从 `ansible/` 执行 `ansible-playbook -i inventory.yml playbooks/platform-compatibility.yml` 核对真实组合。
> 运行中的已登记集群可用[只读巡检、诊断、资源审计和销毁预览](PLATFORM-OPERATIONS.md)。
> 安装后按[组合实机验收指南](PLATFORM-REGRESSION.md)执行检查。默认只读，实测仅限隔离集群。
> 回归中断后按原运行 ID 检查身份并按该指南恢复。使用 `platform-acceptance.yml` 复核完整实测证据。
> 08b 至 08d 推送成功但保存失败时先核对[私有推送记录](PLATFORM-VERSIONS.md#私有推送恢复)。
> 变更不可变存储参数时请使用新类名。停用或卸载前确认 v0.1.16 已就绪，等待回收结束，保留保护 finalizer。

Run on the same operator host and configuration used for cluster installation:

```sh
cd ansible
ansible-playbook -i inventory.yml playbooks/platform-security-audit.yml
# 仅限已配置有效专用令牌的重跑。初装按安全指南分步执行至 10，创建客户端后再执行 12。
ansible-playbook -i inventory.yml playbooks/site-post.yml
```

The wrapper enforces `08a → 08 → 10 → 12`: upstream CAPI core, infrastructure
provider + CSI operator, worker boot image, then declarative worker pools.
It resolves the deploy host from state and runs cluster commands there; do not
SSH into the jump host and start another copy of the installation workflow.
Phase 08 alone is only for existing clusters whose CAPI prerequisites already
exist. The optional smoke playbooks are not required deployment steps.

## Upgrade an existing installation

Complete the [pre-upgrade checks and mirror refresh](PLATFORM-VERSIONS.md) first.
For Apsara, also rebuild both images using [08b and 08c](apsara/DEPLOY.md#4b-upgrade-an-existing-apsara-cluster).
From `ansible/` on the configured operator host with the original state and 08a already complete, run

```sh
ansible-playbook -i inventory.yml playbooks/platform-versions.yml
ansible-playbook -i inventory.yml playbooks/08-deploy-post-install.yml
ansible-playbook -i inventory.yml playbooks/csi-lifecycle.yml
```

The final command inspects a managed CSI instance. Omit it if CSI is unmanaged.
Check rollout and the protection finalizer before any disable or uninstall operation.

## Deployment sources

CAPA and CSI are rendered from their sibling repositories' config/default
kustomize bases. The full-platform flow does NOT use OLM to install these two
operators. CAPA OLM distribution is blocked. Standalone CSI OLM is a separate path,
do not enable both managers over the same resources.

Image versions come from ansible/vars/images.yml, with recorded Apsara build
versions/digests taking precedence when applicable. Do not use historical
v0.1.0 or CSI-driver version tags as operator version overrides. Controller
Secrets are serialized to oc apply stdin with no_log, never interpolated into
shell arguments. Do not copy earlier --from-literal examples for automation.

Phase 08 always checks the security baseline and refuses a second CSI manager.
For optional OADP, [prepare the manual subscription](PLATFORM-SECURITY.md) with
`platform-oadp.yml` before Phase 08. An administrator reviews and approves the
InstallPlan. Run the same playbook without prepare to verify installation.
Phase 08 rechecks plan identity, CSV and API readiness before applying paired
backup credentials and the DPA. Leave both keys blank for verification only.

## Check after installation

Use the target cluster kubeconfig on the deploy host. Skip the CSI commands
when CSI is unmanaged. Compare the manager images with the selected tags or
the recorded mirror digests.

```sh
oc -n capi-system get deployment capi-controller-manager
oc -n capa-system rollout status deployment/capa-controller-manager --timeout=180s
oc -n capa-system get deployment capa-controller-manager -o jsonpath='{.spec.template.spec.containers[*].image}{"\n"}'
oc -n alibaba-cloud-csi-operator-system rollout status deployment/alibaba-cloud-csi-operator-controller-manager --timeout=180s
oc -n alibaba-cloud-csi-operator-system get deployment alibaba-cloud-csi-operator-controller-manager -o jsonpath='{.spec.template.spec.containers[*].image}{"\n"}'
oc get alibabacloudcsidriver cluster -o yaml
oc get machines.cluster.x-k8s.io -A
oc get nodes
```

Check workload rollout status and observedGeneration as well as pod presence.
CSI v0.1.16 reports Enabled on Available when the requested drivers are ready.
While Draining or Uninstalling, keep the manager running. For Blocked inspect
the Degraded message and migrate consumers. Require Disabled before full removal. Run
playbooks/13-csi-smoke.yml separately for real PVC/snapshot/NAS acceptance;
playbooks/14-ccm-smoke.yml and 15-ccm-dataplane.yml cover LB control/data paths.
These tests create cloud resources; follow their cleanup output.

## Upgrade and recovery

[CAPI-UPGRADES](CAPI-UPGRADES.md) describes the retained CVO override limitation,
original override backup, concurrency checks and guarded restoration playbook.
Do not delete CAPI objects or CSI CRs to force an upgrade. Use the sibling
RESOURCE-IDENTITY and OPERATIONS guides for their component-specific acceptance.

## Phase 08 凭据轮换与回退

在原安装目录的 `ansible/` 下操作，沿用已核对的集群状态和镜像锁。暂停其他配置写入。
公有云 CSI 使用节点 RAM 角色。Apsara 默认启用 `csi_static_credentials: true`。
在 `group_vars/all.yml` 中设置 `csi_credentials_secret`，默认 `alibaba-csi-creds`。
该名称必须专用于本安装，08 会在 `kube-system` 中更新它。[STS 安装](NATIVE.md)须指定独立的 `component_ak_profile`。直接 AK 模式默认沿用安装 Profile，变更前核对 CAPA、CSI、CCM 共用该来源的影响。不要把密钥放进命令行或 Git。

1. 在原凭据源更新密钥，先保留旧密钥的有效性。需要更换 Secret 名称时同时更新配置。
2. 在现有集群按下列命令重跑 08。它会先写入 Secret，再将 Secret 的 UID 和
   resourceVersion 写入 CR 的 `CSI_CREDENTIALS_REVISION`。驱动从 Secret 读取密钥。
   版本改变后，Operator 会滚动更新已启用的控制器和节点插件。同一版本重跑不会触发新轮换。
3. 核对就绪条件，按下节实测读写和快照恢复。确认所有引用者已切换后再退役旧密钥。
   如果上次中断，修复原因后重跑 08。仅运行 `csi_action=configure` 只修改后端开关。

```sh
ansible-playbook -i inventory.yml playbooks/08-deploy-post-install.yml
ansible-playbook -i inventory.yml playbooks/csi-lifecycle.yml
```

恢复节点角色时先验证目标环境的磁盘、NAS 和快照权限，尤其是 Apsara 的 DescribeSnapshots。
将 `csi_static_credentials: false` 写入配置并重跑 08，确认 CR 中两条 Secret 引用和版本标记
均已移除。旧 Secret 保留供审计。回退时恢复原配置和有效凭据，再次运行 08。
`csi_managed: false` 会跳过 CSI 写入，省略上述第二条命令。Apsara 的 CCM 仍由
`ccm_enabled` 和 `ccm_static_credentials` 独立控制。

等待条件为同一 UID 和提交的 generation、observedGeneration 一致、保护 finalizer 存在、
无删除时间、Available=True、Progressing=False、Degraded=False。Available 的 reason 还须与目标一致，至少一个后端启用时为 Enabled，两项均关闭时为 Disabled。停用时额外核对
Deployment、DaemonSet、CSIDriver 以及本 CR 拥有的类。需能读取 OpenShift 快照 API。
残留或读取失败时检查事件和[停用、卸载步骤](PLATFORM-VERSIONS.md#csi-维护)，勿继续卸载。

## 隔离烟测与人工恢复

仅在获准的隔离集群运行，禁止其他写入者向测试命名空间放置资源。在 `ansible/` 内按需逐项执行。
13 需要磁盘驱动，NAS 为可选检查。14、15 需要 CCM 和 SLB 权限。Apsara 的默认流程
已经按组件开关选择验收阶段。每次重跑都会新建资源，可能持续计费。

```sh
ansible-playbook -i inventory.yml playbooks/13-csi-smoke.yml
ansible-playbook -i inventory.yml playbooks/14-ccm-smoke.yml
ansible-playbook -i inventory.yml playbooks/15-ccm-dataplane.yml
```

记录输出中的命名空间、UID 和每个测试资源的 UID。每轮独占一个服务器生成的命名空间。
13 的读写标记和 15 的 HTTP 返回值包含本轮 UID。必测项通过后检查资源归属，
使用命名空间 UID 前置条件请求删除并等待。13 的 `-e csi_smoke_keep_ns=true` 和
15 的 `-e ccm_keep=true` 可在成功后保留现场。必测项失败时不提交清理。
已提交删除后超时可能只剩部分资源，重跑不会认领之前的命名空间。

1. 在部署主机选定目标 kubeconfig，将本次输出的名称和 UID 赋给 `NS` 和 `RUN_UID`，
   先执行只读核对。遇到同名新 UID、陌生对象或 API 错误立即停止。
2. 根据 PVC 的 volumeName 和快照的 boundVolumeSnapshotContentName 检查 PV、
   VolumeAttachment、内容对象的引用 UID、回收策略和云端卷、快照。对 Service 核对 UID、
   CCM 事件、集群标签和 SLB。云端前后列表差异仅用于告警，不能单独证明归属。
3. 修复控制器、凭据、网络或权限后等待正常回收。对仍未提交删除的现场，由管理员逐一核对
   全部对象和备份，再用带原 UID 前置条件的命名空间删除请求回收。已处于 Terminating
   时检查阻塞原因，不要强制移除 Service、快照、快照内容或命名空间的 finalizer。
   无法证明确切归属或确认数据安全时保留证据并升级给平台管理员。
4. 确认命名空间消失，再单独核对云端计费资源和 Retain 数据，记录处置结果。

```sh
test "$(oc get namespace "${NS:?}" -o jsonpath='{.metadata.uid}')" = "${RUN_UID:?}" &&
  oc -n "$NS" get pod,deploy,svc,pvc,volumesnapshot -o custom-columns=KIND:.kind,NAME:.metadata.name,UID:.metadata.uid
oc -n "${NS:?}" get events --sort-by=.metadata.creationTimestamp
```

离线验证从仓库根目录执行，使用 ansible-core、PyYAML 和模拟 oc，无需云密钥。

```sh
python3 scripts/credential_secrets_test.py
python3 scripts/csi_lifecycle_test.py
python3 scripts/p1_maintenance_test.py
```
