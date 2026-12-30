# QUICKSTART — split flow (recommended)

[公有云 RAM Role + STS、组件独立 AK 与原生 Ansible 验证](docs/NATIVE.md)。安装和维护可直接执行，无需 AEVP。

[断网 CLI、OSS 与短期凭据三小时验证](docs/STS-OFFLINE.md)仅使用模拟服务。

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
> 部署前按[操作指南](docs/PLATFORM-VERSIONS.md)准备两个固定版本的同级仓库。
> 在 `ansible/` 目录用 `ansible-playbook -i inventory.yml playbooks/platform-versions.yml` 离线核对。
> 安装后按[组合实机验收指南](docs/PLATFORM-REGRESSION.md)执行检查。默认只读，实测仅限隔离集群。
> [只读巡检](docs/PLATFORM-OPERATIONS.md)核对 Worker 与 ECS 归属、控制器和运行摘要，并统计长期异常。
> 中断后先核对检查点，按[回归恢复和验收](docs/PLATFORM-REGRESSION.md)、[私有推送恢复](docs/PLATFORM-VERSIONS.md#私有推送恢复)或[删除中断](docs/TEARDOWN.md#删除中断)处理。
> 从 `ansible/` 执行 `ansible-playbook -i inventory.yml playbooks/platform-acceptance.yml` 复核本机已登记的验收证据。
> 变更不可变存储参数时请使用新类名。停用或卸载前确认 v0.1.16 已就绪，等待回收结束，保留保护 finalizer。

首次安装由 07 登记 Cluster ID。旧集群运行 site-post、维护、巡检或退役前，
先按[入口与归属边界](docs/PLATFORM-OPERATIONS.md)核对登记、销毁计划和人工审计范围。
转存改变摘要时按[来源记录](docs/PLATFORM-VERSIONS.md#镜像来源与升级失效)替换旧单值配置。
专有云旧构建记录需重跑 08b、08c，启用 CCM 时还需 08d。

从零部署一套 OpenShift 集群到阿里云，**端到端约 90 分钟**，全程 Ansible
驱动。包含 CCM、（可选）私有 mirror、（post-install）CSI / CAPA。

> [!TIP]
> **只需要其中一部分？** 这个仓库装**整套** OpenShift on 阿里云。如果你已经有集群、
> 只想要其中一块，直接去对应的兄弟工程（都带一条命令的无云 `make demo`）：
> - 只加 **ECS worker 节点** → [`openshift-capi-alicloud`](https://github.com/SammZhu/openshift-capi-alicloud)（day-2 worker plane）
> - 只要 **块 / 文件存储（CSI）** → [`alibaba-cloud-csi-operator`](https://github.com/SammZhu/alibaba-cloud-csi-operator)
>
> 装整套时，本仓库会在 **post-install（`site-post`）** 阶段自动把这两者部署进集群。

> **想看每一步细节 / 故障排查 / 命令解释**：[`ansible/README.md`](ansible/README.md)
> **装到专有云 Apsara Stack（私有云）**：[`docs/apsara/QUICKSTART.md`](docs/apsara/QUICKSTART.md) —— 这份文档讲的是公有云；专有云是另一条入口（`site-apsara.yml`）
> **想理解架构 / 为什么是双栈**：[`README.md`](README.md)
> **手动 / 控制台方式（不跑 Ansible）**：[`QUICKSTART-LEGACY.md`](QUICKSTART-LEGACY.md)

---

## 0. 一次性准备（~10 min）

```sh
# Ansible 本体
pip install --user "ansible-core>=2.16"     # 或者 dnf install ansible-core

# Red Hat offline token（一次性，长期有效）
# 浏览器打开 https://console.redhat.com/openshift/token → Load token → 复制
mkdir -p ~/.openshift
read -s X && echo "$X" > ~/.openshift/offline-token && chmod 600 ~/.openshift/offline-token && unset X

# 配置（改 oss_bucket / aliyun_profile / cluster_name / base_domain 等）
cp ansible/group_vars/all.yml.example ansible/group_vars/all.yml
vi ansible/group_vars/all.yml
```

阿里云一次性开通项目（00-preflight 会替你检查并报错）：

- 控制台开通：OSS / ECS / VPC / NLB / SLB / ROS / RAM / PrivateZone
- NLB service-linked role：
  ```sh
  aliyun resourcemanager CreateServiceLinkedRole \
    --ServiceName nlb.aliyuncs.com \
    --endpoint resourcemanager.aliyuncs.com \
    --profile <your-profile>
  ```

---

## 1. 端到端跑（~90 min）

选安装方式（在 `group_vars/all.yml` 用 `installation_method` 切换）：

```sh
cd ansible
# 新建公有云 split 环境前，在 group_vars/all.yml 设 mirror_enabled 和 enable_jump_host 为 true。
# 在联网构建机上用相同配置准备 OSS 镜像内容，然后在操作机上选择一种安装方式。
ansible-playbook -i inventory.yml playbooks/mirror-build.yml
# Assisted Installer（AI，默认）：
ansible-playbook playbooks/site.yml           # Phase 00 → 07
# — 或 — Agent-based Installer（ABI，air-gapped / ENI-first reimage）：
ansible-playbook playbooks/site-agent.yml     # Phase 00 → 07（ABI 变体）
```

> 两条路径产出同一个集群；ABI 的 ENI-first/reimage 模型（占位镜像起→采 MAC→
> agent-config 绑→UpdateStack 换镜像）见 [`docs/E2E-RUNBOOK.md`](docs/E2E-RUNBOOK.md)。

`site.yml` / `site-agent.yml` 完成后，留在同一操作机的 `ansible/` 目录，
使用相同配置运行以下步骤。离线环境预置同级仓库后用 platform-versions.yml 替换联网同步。

```sh
ansible-playbook -i inventory.yml playbooks/platform-sync.yml
ansible-playbook -i inventory.yml playbooks/platform-security-audit.yml
# 仅限已配置有效专用令牌的重跑。初装按安全指南分步执行至 10，创建客户端后再执行 12。
ansible-playbook -i inventory.yml playbooks/site-post.yml
```

顺序固定为 `08a → 08 → 10 → 12`：CAPI core、Provider/CSI、worker 引导镜像、
worker 池。Playbook 会根据 state 连接跳板或部署主机，无需 SSH 后再启动另一套流程。
已有集群只更新组件时才单独运行 08，且必须已满足 08a 的前置条件。
镜像内容首次构建使用 `playbooks/mirror-build.yml`，详见主指南。
CAPI 的 CVO override 约束和恢复步骤见 [CAPI-UPGRADES](docs/CAPI-UPGRADES.md)。

## 2. 分步跑（调试时）

```sh
cd ansible
ansible-playbook playbooks/00-preflight.yml             # 工具 + 权限自检
ansible-playbook playbooks/01-prepare-iso.yml           # Discovery ISO + 注入 clone-vdb-to-vda
ansible-playbook playbooks/02-import-image.yml          # OSS 上传 + ImportImage
ansible-playbook playbooks/03-create-mirror-stack.yml   # 持久 mirror-stack（VPC+RAM+跳板+mirror ECS）
ansible-playbook playbooks/04-prepare-mirror.yml        # oc-mirror d2m → Quay（mirror_enabled 时）
ansible-playbook playbooks/05-verify-mirror.yml         # 健康检查 + 拍 vdb 快照并保留历史快照
ansible-playbook playbooks/06-create-cluster-stack.yml  # 短命 cluster-stack（SG+NLB+DNS+masters/workers）
ansible-playbook playbooks/07-install-cluster.yml       # 驱动 AI 装到 install-complete
```

发生归属检查失败时先核查原始安装和实际资源，再决定是否重试。

---

## 3. 销毁

仅限专用集群。先按[销毁手册](docs/TEARDOWN.md)核对身份、刷新 Worker 记录并备份数据。
以下命令在 `ansible/` 内执行。下列命令默认只预览，核对计划后去掉 `-e teardown_plan_only=true` 再执行。
正式执行会要求交互确认，在线回收全集群 LoadBalancer 服务、PVC 和直接引用这些 PVC 的 Pod。
非 Delete 策略的 PV 和未处理的快照内容会阻止执行。旧安装请先按销毁手册登记目标。


仅拆除集群栈，保留镜像栈。重建时重新使用原安装入口。

```sh
ansible-playbook -i inventory.yml playbooks/99-teardown.yml -e teardown_target=cluster -e teardown_plan_only=true
```

清整套（mirror + cluster + jump host）：

```sh
ansible-playbook -i inventory.yml playbooks/99-teardown.yml -e teardown_target=both -e teardown_plan_only=true
```

完整 teardown 模式矩阵（`teardown_target × teardown_preserves_ai × delete_mirror_snapshots`）见
[`docs/TEARDOWN.md`](docs/TEARDOWN.md)。

---

## 常见踩坑

| 现象 | 看 |
|---|---|
| 节点装到一半挂住，怎么恢复？ | [`docs/bootstrap-reboot.md`](docs/bootstrap-reboot.md) |
| China region / quay.io 跨境不稳 | [`docs/MIRROR.md`](docs/MIRROR.md) |
| CCM Service LB / providerID / RAM | [`docs/CCM.md`](docs/CCM.md) |
| 销毁出问题（孤儿资源 / state.yml 字段） | [`docs/TEARDOWN.md`](docs/TEARDOWN.md) |
| ISO → 自定义镜像导入失败 | [`docs/boot-image-import.md`](docs/boot-image-import.md) |
| 想看完整手动操作（含每个命令的预期输出，LEGACY 单栈） | [`docs/legacy/test-walkthrough.md`](docs/legacy/test-walkthrough.md) |
