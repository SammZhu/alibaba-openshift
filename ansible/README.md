# Ansible 自动化（推荐路径）

[公有云 RAM Role + STS、组件独立 AK 与原生 Ansible 验证](../docs/NATIVE.md)。安装和维护可直接执行，无需 AEVP。

[断网 CLI、OSS 与短期凭据三小时验证](../docs/STS-OFFLINE.md)仅使用模拟服务。

[可选 P1 身份实验](../docs/OIDC-P1.md)仅用于独占的公有云测试集群。仓库安装完成 07 或已有健康 RHDP 集群后，从 ansible 目录单独运行 `playbooks/identity-oidc.yml`。默认 `plan` 只读。旧版角色迁移前先看 [RRSA 只读对照](../docs/OIDC-RRSA-AUDIT.md)，确认仅 Action 不同后按 RAM 指南执行 `migrate_role`。核对 [IMS 与 STS 接入点](../docs/OIDC-RAM.md#endpoints)。[杭州 OSS 独立发布与对照](../docs/OIDC-OSS.md) 和 [Route 指南](../docs/OIDC-ROUTE.md)的 `publish` 写入托管资源，[独立 RAM 准备](../docs/OIDC-RAM.md)的 `prepare_ram` 可创建 Provider 和 Role。见 [内置仓库探针构建](../docs/OIDC-IMAGE.md) 和 [P1.8 预检、切换与回滚](../docs/OIDC-ISSUER.md)。`preflight` 只读。首次切换用 `switch` 或联合入口 `apply`，均须明确授权和恢复快照。回滚使用独立 Playbook。`verify` 会创建和删除临时 Pod。

**[P2 组件身份](../docs/OIDC-P2.md)**　在 ansible 目录运行 `ansible-playbook -i inventory.yml playbooks/identity-oidc-components.yml -e @oidc-p2.example.yml` 仅离线生成计划。CAPA 保留原 worker 配置。新候选 worker-v2 需显式指定机器命名空间和按量规格，尚待云端验证。可选 Ignition OSS 需另审私有 Bucket 和自动过期范围。默认 CCM 和 CSI 示例仅提供观察权限。默认 08 沿用原认证方式。已安装的 CAPA 可单独[切换 OIDC 或回滚](../docs/OIDC-CAPA-08.md)，前向切换须先[核验候选镜像](../docs/OIDC-CANDIDATE.md)，参见[开发项清单](../docs/OIDC-ROADMAP.md)。共享 Provider 退场前必须先独立核对并撤销 P2 权限。

> [P3.1 隔离实机验收方案及预检](../docs/OIDC-P3.md)　默认仅离线规划。初始环境和镜像分开核验，尚未实机验收。

> [P2.10 维护与卸载](../docs/OIDC-LIFECYCLE.md)　先恢复旧认证，核对残留 Pod，再逐组撤信并验收。在线 99 检查工作负载，P1 退出不得用于共享 Provider。仅离线验证。

> [P2.9 CCM 身份迁移](../docs/OIDC-CCM.md)　公有云已安装集群可离线规划节点、路由及负载均衡权限。默认仅节点查询，候选镜像未发布。切换包含停机窗口，原安装认证保持不变。

> [P2.8 CSI 身份迁移](../docs/OIDC-CSI.md)　Disk 与 NAS 的控制器和节点分别绑定角色。默认认证不变。候选 Operator 和新 CRD 尚未发布，仅离线验证。切换后须先回滚再运行原 08 或变更后端。

> [P2.7 Worker 身份指南](../docs/OIDC-WORKERS.md)　原 AK/SK 和 AssumeRole 命令保持默认。08 切换 OIDC 后，09、12 须带审批文件及 `-e capa_worker_identity=oidc`。此时 09 只读，11 停用，12 仅维护已登记的基础设施。仅离线验证。


**RHDP 退出**　到期前按 [P1.9 退出指南](../docs/OIDC-EXIT.md) 使用 `playbooks/identity-oidc-exit.yml`。默认 audit 只读。先撤信，切换过 Issuer 时独立回滚，确认会话到期后再清理。双托管分别盘点和清理，内置构建需额外指定 `oidc_exit_build` 和原摘要文件。删除冲突时停止并重新盘点。99 不执行此步骤。杭州 OSS 的 RHDP 正反例和退出复跑已通过，未验证生产安装或业务授权。

> **ACM P0 可选模式**　已登记的独立安装可按[加密状态与 Worker 调度交接](../docs/ACM-OFFLINE.md)运行离线验证。交接后由集中入口巡检和续期，暂停下文的本地 Worker 客户端与定时器。ACM 注册和双云实测仍待开展。

> **首次部署** 请先阅读[OLM 安全基线和 Worker 凭据操作指南](../docs/PLATFORM-SECURITY.md)。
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
> 99 按确认的 UID 和云资源创建记录回收。Retain 卷、未处理的快照内容和归属冲突会阻止在线销毁。
> 旧快照、外部 NAS、未登记的网络和 OSS 残留需单独核查。CSI v0.1.16 仍可能接管无控制器属主的同名对象。
> 旧安装先按[归属登记与销毁预览](../docs/TEARDOWN.md)核对历史 Worker。公有云和 Apsara 均待实机验收。
> 部署前按[操作指南](../docs/PLATFORM-VERSIONS.md)准备两个固定版本的同级仓库。
> 在 `ansible/` 目录用 `ansible-playbook -i inventory.yml playbooks/platform-versions.yml` 离线核对。
> 准备好 oc、PyYAML 和 jsonschema 后，从 `ansible/` 执行 `ansible-playbook -i inventory.yml playbooks/platform-compatibility.yml` 核对真实组合。
> 运行中的已登记集群可用[只读巡检、诊断、资源审计和销毁预览](../docs/PLATFORM-OPERATIONS.md)。
> 安装后按[组合实机验收指南](../docs/PLATFORM-REGRESSION.md)执行检查。默认只读，实测仅限隔离集群。
> [只读巡检](../docs/PLATFORM-OPERATIONS.md)核对 Worker 与 ECS 归属、控制器和运行摘要，并统计长期异常。
> 中断后先核对检查点，按[回归恢复和验收](../docs/PLATFORM-REGRESSION.md)、[私有推送恢复](../docs/PLATFORM-VERSIONS.md#私有推送恢复)或[删除中断](../docs/TEARDOWN.md#删除中断)处理。
> 从 `ansible/` 执行 `ansible-playbook -i inventory.yml playbooks/platform-acceptance.yml` 复核本机已登记的验收证据。
> 变更不可变存储参数时请使用新类名。停用或卸载前确认 v0.1.16 已就绪，等待回收结束，保留保护 finalizer。
> Apsara 凭据轮换请重跑 Phase 08。关闭 CSI 管理仍会按 CCM 开关维护凭据。
> 13–15 每轮新建命名空间，失败现场可能继续计费。请按[安装后指南](../docs/POST-INSTALL.md)核对 UID 和清理状态。

Ansible 是公有云与 Apsara 的操作主入口。流程编排、配置和状态管理由 Playbooks 完成。
镜像内容构建目前仍调用 `build-mirror-tarball.sh` 底层助手；该部分尚未迁移为原生 tasks，
不能将本工程描述为所有底层脚本均已迁移。

- 重试用 `retries:` + `until:`，不用 bash 循环
- 幂等用模块语义（`stat` / `creates:` / `changed_when:`），不用 `[ -f ]`
- HTTP 用 `ansible.builtin.uri`，自动 JSON 解析，不用 `curl | jq`
- 状态用 YAML `state.yml`，跨 playbook `include_vars` 读取
- 错误处理走 Ansible 自己的 `failed_when:` + 结构化输出

## 文件结构

```
ansible/
├── ansible.cfg
├── inventory.yml                       # localhost; jump host 动态加入
├── group_vars/
│   ├── all.yml.example                 # 配置模板
│   └── all.yml                         # 你的配置（gitignored）
├── tasks/                              # 共享 task include
│   ├── load_state.yml                  # 读 state.yml
│   ├── save_state.yml                  # 合并写 state.yml
│   ├── path_defaults.yml               # repo_root / output_dir 等路径默认值
│   ├── assisted_token.yml              # 刷新 Red Hat access token
│   ├── create_stack.yml                # 通用 ROS 建栈 + adopt + wait
│   ├── mirror_defaults.yml             # mirror_enabled 时填补 mirror_* 默认值
│   ├── mirror_stage_artefacts.yml      # 把 mirror tarball 暂存到本地/OSS
│   └── refresh_tag_mapping.yml         # 从 ImageSetConfig 重算 tag 映射
├── playbooks/
│   ├── 00-preflight.yml                # CLI + 凭证 + 权限自检（含 NLB SLR 检查）
│   ├── 01-prepare-iso.yml              # Assisted API → Discovery ISO（mirror_enabled 时注入 registries.conf）
│   ├── 02-import-image.yml             # OSS 上传 + RAM 角色 + ImportImage + 等就绪
│   │
│   │  ── split 流程（推荐）─────────────────────────────────────
│   ├── 03-create-mirror-stack.yml      # 建持久 mirror-stack（VPC + RAM + 跳板 + mirror ECS）
│   │                                   #   可从版本匹配的数据盘快照恢复
│   ├── 04-prepare-mirror.yml           # oc-mirror d2m → 推 Quay（幂等，可重跑）
│   ├── 05-verify-mirror.yml            # mirror 健康检查 + smoke-test pull + 拍 vdb 快照
│   ├── 06-create-cluster-stack.yml     # 建短命 cluster-stack（SG + NLB + DNS + masters/workers）
│   ├── 07-install-cluster.yml          # 注册 infra-env → 等节点 → 注入 manifest → 等装完 → 拉 kubeconfig
│   ├── 08-deploy-post-install.yml      # 在跳板上跑：CAPA、CSI、OADP 等 post-install
│   ├── 99-teardown.yml                 # split 流程销毁（teardown_target=cluster|mirror|both）
│   │
│   │  ── legacy 单栈流程 ──────────────────────────────────────
│   ├── 03-create-stack-LEGACY.yml      # 单一 monolithic 栈（VPC+RAM+mirror+masters+NLB+DNS）
│   ├── 99-teardown-LEGACY.yml          # legacy 流程销毁（teardown_from=1..4）
│   │
│   │  ── 辅助 ────────────────────────────────────────────────
│   ├── mirror-rebuild.yml              # 仅刷新 mirror 镜像内容（不动 cluster；与 04 重跑等价）
│   ├── site.yml                        # 端到端跑 Phase 00→07（08 需手动在跳板跑）
│   └── site-apsara.yml                 # 专有云分段入口：helper 准备→mirror→装机→worker→验收
│                                       #   见 docs/apsara/QUICKSTART.md
├── state.yml                           # 流水线状态（gitignored，自动生成）
└── README.md
```

## 阿里云服务开通（Phase 03 前必做）

以下服务默认未激活，ROS 建栈时若未开通会报 `Service.Status.Illegal` 错误：

| 服务 | 开通链接 |
|---|---|
| OSS / ECS / VPC / SLB / ROS / RAM | 各自控制台首页点击开通 |
| **PrivateZone**（最易遗漏）| https://pvtz.console.aliyun.com — 进入后点"立即开通" |
| **NLB service-linked role**（最易遗漏）| `aliyun resourcemanager CreateServiceLinkedRole --ServiceName nlb.aliyuncs.com --endpoint resourcemanager.aliyuncs.com --profile <p>` — 00-preflight 会替你检查 |

## 一次性准备

```sh
# 1. Ansible 本身
pip install --user "ansible-core>=2.16"  # 或者 dnf install ansible-core

# 2. 配置
cp ansible/group_vars/all.yml.example ansible/group_vars/all.yml
vi ansible/group_vars/all.yml         # 改 oss_bucket / aliyun_profile / 文件路径

# 3. Red Hat offline token
# 打开 https://console.redhat.com/openshift/token → Load token → 复制
mkdir -p ~/.openshift
read -s X && echo "$X" > ~/.openshift/offline-token && chmod 600 ~/.openshift/offline-token && unset X
```

首次安装由 07 登记 Cluster ID。旧集群运行 site-post、维护、巡检或退役前，
先按[入口与归属边界](../docs/PLATFORM-OPERATIONS.md)核对登记、销毁计划和人工审计范围。
转存改变摘要时按[来源记录](../docs/PLATFORM-VERSIONS.md#镜像来源与升级失效)替换旧单值配置。
专有云旧构建记录需重跑 08b、08c，启用 CCM 时还需 08d。

## 跑 — split 流程（推荐）

```sh
cd ansible

# 新建公有云 split 环境需在 group_vars/all.yml 设置 mirror_enabled 和 enable_jump_host 为 true。
# 在联网构建机准备 OSS 内容，操作机使用相同配置。离线时预置同级仓库并运行 platform-versions.yml。
ansible-playbook -i inventory.yml playbooks/mirror-build.yml
ansible-playbook -i inventory.yml playbooks/platform-sync.yml

# 端到端 Phase 00→07（约 90 分钟）
ansible-playbook playbooks/site.yml

# 分步跑（调试时）
ansible-playbook playbooks/00-preflight.yml
ansible-playbook playbooks/01-prepare-iso.yml
ansible-playbook playbooks/02-import-image.yml
ansible-playbook playbooks/03-create-mirror-stack.yml
ansible-playbook playbooks/04-prepare-mirror.yml
ansible-playbook playbooks/05-verify-mirror.yml
ansible-playbook playbooks/06-create-cluster-stack.yml
ansible-playbook playbooks/07-install-cluster.yml

# 留在操作机，完整 worker 平面（08a → 08 → 10 → 12）：
ansible-playbook -i inventory.yml playbooks/platform-security-audit.yml
# 仅限已配置有效专用令牌的重跑。初装按安全指南分步执行至 10，创建客户端后再执行 12。
ansible-playbook -i inventory.yml playbooks/site-post.yml

# split 集群先核对归属和只读计划，确认备份后再交互销毁，保留 mirror
ansible-playbook -i inventory.yml playbooks/99-teardown.yml -e teardown_target=cluster -e teardown_plan_only=true
ansible-playbook -i inventory.yml playbooks/99-teardown.yml -e teardown_target=cluster
```

仅用于专用集群。在线销毁会清理全群负载均衡服务、PVC 和直接引用这些 PVC 的 Pod。
07 记录集群身份，12 记录 Worker 归属。旧安装或更换 Worker 后，先按[销毁手册](../docs/TEARDOWN.md)登记或刷新。
`both` 同时拆 mirror，`mirror` 只允许在集群已拆除后使用。

## 跑 — legacy 单栈流程

只在需要单栈部署时使用（一次性 PoC、RAM 权限受限等）：

```sh
ansible-playbook playbooks/00-preflight.yml
ansible-playbook playbooks/01-prepare-iso.yml
ansible-playbook playbooks/02-import-image.yml
ansible-playbook playbooks/03-create-stack-LEGACY.yml      # 单栈：VPC+RAM+mirror+masters+NLB+DNS
ansible-playbook playbooks/04-prepare-mirror.yml           # mirror_enabled=true 时
ansible-playbook playbooks/07-install-cluster.yml

# 销毁（注意是 LEGACY 后缀的 teardown）
ansible-playbook playbooks/99-teardown-LEGACY.yml -e teardown_from=3 -e teardown_confirmed=true
```

> **不要混跑** split 和 legacy：state.yml 字段不同
> （split: `mirror_stack_id` + `cluster_stack_id` vs legacy: `ros_stack_id`），
> 但 mirror_enabled 公共字段会冲突。不同流程使用独立安装目录和状态备份。

## Disconnected install via private mirror（cn-* region）

保留示例中的 `mirror_oss_object` 模板，使用完整的 `openshift_version` 补丁版本。
首次安装按上面的 split 流程执行。已有集群更新 CAPA 和 CSI 时，先执行
[版本同步和升级检查](../docs/PLATFORM-VERSIONS.md)。以下命令从 `ansible/` 执行。

```sh
ansible-playbook -i inventory.yml playbooks/mirror-build.yml
ansible-playbook -i inventory.yml playbooks/04-prepare-mirror.yml
ansible-playbook -i inventory.yml playbooks/05-verify-mirror.yml
```

📘 **完整文档**：[`docs/MIRROR.md`](../docs/MIRROR.md)（架构、成本、配置参考、故障排查、设计要点）

## 失败恢复

每个 playbook 都做了幂等：

- `01`：cluster + infra-env 按 name+domain 查现有，没有再建；ISO 按大小校验已下载就跳过
- `02`：只复用与导入记录一致的 image；OSS 中转对象每次单独命名
- `03`（mirror-stack 或 LEGACY）：stack 按名字查现有，状态对就 adopt；mirror-stack 可使用版本匹配的数据盘快照恢复
- `04`：oc-mirror d2m + push 全程幂等，重跑只补差量
- `05`：smoke-test + 拍快照；保留历史快照供核查
- `06`：cluster-stack 按名字查现有；mirror-stack outputs 缺失会 assert fail
- `07`：manifest POST 接受 409（已存在），install 接受 409（已在装）

发生归属冲突或部分删除时先停止操作并独立复核。`state.yml` 记录所有中间 ID，跨 playbook 透传。

## 与 `scripts/` 的关系

`scripts/` 里的 bash 等价物保留作快速参考，但不再维护新特性。**生产用 ansible/**。

## 故障排查

| 现象 | 检查 |
|---|---|
| `failed_when` 触发 | playbook 输出会显示具体 task + 模块返回 |
| Token 失效 | offline token 被 revoke，去 https://console.redhat.com/openshift/token 重拿 |
| `ImportImage` 报 Forbidden.RAM | 02 第一次跑会自建 `AliyunECSImageImportDefaultRole`，等 30s 后会自动重试 |
| ROS stack `CREATE_FAILED` | `aliyun ros GetStackResources --StackId ...` 看哪个资源失败 |
| `OperationDenied.ServiceLinkedRoleNotExist`（建 NLB 时）| NLB SLR 未建 — 跑表格顶部那条 `CreateServiceLinkedRole` |
| Hosts 一直不上线 | ECS 实例没启动？登 ECS VNC 看是否进了 Discovery 界面 |
| 07 卡 ready | `ai_curl GET /clusters/<id>/host-requirements` 看 validation 哪条没过 |
| 03 卡 "Wait for mirror registry"（mirror 启用时）| 经 jump host SSH 进 mirror ECS `tail /var/log/mirror-setup.log` 看 cloud-init 进度，或 `05-verify-mirror.yml` 跑健康检查 |
| 07 节点拉 mirror 镜像 401 | `pull_secret` 没有 mirror auth — 重跑 Phase 01 自动注入 |
| 07 节点拉 mirror 镜像 manifest unknown | tarball 缺这个 image — 重 build + 重跑 `04-prepare-mirror.yml` |

## CAPI ownership and upgrades

Phase 08a preserves other components' overrides and records an immutable,
cluster-bound baseline. It still uses unmanaged CAPI CRD overrides; this patch
is not an automatic CRD migration. Follow [CAPI-UPGRADES](../docs/CAPI-UPGRADES.md)
before changing OCP/CAPI versions or restoring overrides. The workflow tests
`credential_secrets_test.py` and `capi_overrides_test.py` need Ansible + PyYAML.
