# 99-teardown.yml 参考手册

> [P2.10 维护与卸载](OIDC-LIFECYCLE.md)　先恢复旧认证，核对残留 Pod，再逐组撤信并验收。在线 99 检查工作负载，P1 退出不得用于共享 Provider。仅离线验证。

仅做预览时，从仓库根目录执行
`ansible-playbook -i ansible/inventory.yml ansible/playbooks/platform-teardown-plan.yml -e teardown_target=cluster`。
此入口只执行核对和预览。检查范围及存储审计见[只读巡检](PLATFORM-OPERATIONS.md)。

## 操作前先确认归属

如已启用 Worker 续期，在原安装的 `ansible/` 目录执行
`ansible-playbook -i inventory.yml playbooks/platform-worker-timer.yml -e worker_timer_action=disable`。
暂停其他调度器，确认没有在途轮换。见[凭据指南](PLATFORM-SECURITY.md)。

以下命令从仓库根目录执行，使用安装时的操作机、配置、云账号、地域和受保护的
`ansible/state.yml`。适用于公有云和 Apsara 的 split 部署。先备份数据，暂停自动扩缩、
修复和并发部署，核对计费资源。不要上传状态文件、kubeconfig 或原始日志。

1. 新安装的 07（Assisted 或 Agent）记录 OpenShift `ClusterVersion.spec.clusterID`、平台、
   两个 ROS 栈、地域、VPC 和 API 端点。12 收敛后记录基础设施集群 UID、命名空间、
   池 UID 与 AlibabaCloudMachine UID 到 ECS ID 的映射。
2. 旧安装缺少记录，或同一池中的 Worker 经正常替换、扩缩后，从独立安装记录或控制台
   核对目标 OpenShift ID、栈、端点和池。不要从当前待验证的 kubeconfig 自动取值，
   也不要填 Assisted 的 `cluster_id`。确认无误后执行下列登记命令。它读集群和云端，
   仅写本机状态。新装默认 `capa-workers`。旧池必须指定原命名空间，例如 `-e ownership_namespace=default`。

```bash
read -r -p 'Verified OpenShift Cluster ID: ' TARGET_ID
ansible-playbook -i ansible/inventory.yml ansible/playbooks/platform-ownership.yml -e "ownership_confirm_cluster=${TARGET_ID:?}"
```

3. 先预览。核对栈 ID、VPC、Cluster ID、池和实例。下列示例保留 mirror。
   其他模式请将预览与执行命令中的目标和选项同步修改。预览不会写云端、集群或安装状态。

```sh
ansible-playbook -i ansible/inventory.yml ansible/playbooks/99-teardown.yml -e teardown_target=cluster -e teardown_plan_only=true
```

4. 确认后去掉 `-e teardown_plan_only=true`，核对提示并输入 `yes`。
   `teardown_confirmed=true` 只跳过交互。**仅在专用集群执行**。在线 `cluster` 和
   `both` 会删除全集群 LoadBalancer 服务、全部 PVC 和直接引用这些 PVC 的 Pod，
   删除时附带 UID 前置条件，等待正常排空。随后按 UID 将已登记池缩至零，
   等待 Machine、AlibabaCloudMachine 和云端实例退出，再删除栈。镜像栈单独销毁要求
   集群栈和归属记录已清空，不执行 Kubernetes 操作。

### 预览和删除边界

- 预览会列出 PV、VolumeSnapshotContent、PVC、被引用的存储句柄、回收策略、相关 Pod 和
  LoadBalancer 服务。需要跨命名空间读取权限及快照 API。在线执行时确认后重新读取，
  清单更改、任何非 Delete 的 PV 或任何未处理的快照内容都会在第一次删除前阻止操作。
  先按业务要求完成备份、迁移和快照保护，勿修改保留策略规避检查。
- 在线执行时先在操作机生成权限 0600 的 `ansible/teardown-*.json`，记录安装、云配置名和存储证据。
  它含真实标识，请离线保管。CSI 按正常的 PVC 生命周期回收卷。99 不直接删除孤儿盘、
  CSI 快照、NAS 文件系统、挂载点、访问组或规则。旧的 `teardown_sweep_orphan_nas=true` 会被拒绝。
- Apsara 的 CloudDns PrivateZone 可能与其他 VPC 共用。99 不级联删除，预览列出 ID，
  集群栈删除后在 state.yml 的 `retained_private_zones` 留档。拆除镜像栈前核对记录及绑定。
- 只有 12 创建并记录的 vSwitch 和 SNAT 项会单独回收。复核栈、VPC、子网、源交换机、
  SNAT 表和 IP。已有网络、历史规则、未完成创建的资源需要人工复核。ROS 仍会删除栈内资源。
- 02、06a、10 每次上传使用独立的 `transit/` 对象键。中断时用日志中的完整键核对
  OSS 和 ImportImage 任务，确认不再使用才可单独回收。不要按目录批量删除。
- 02、06a、10 在提交导入后、等待可用前保存记录。复用时核对记录和云端返回。由 01、07、06a 或 99 回收时按精确 ID、名称、
  所属平台、地域和配置名验证，重查镜像与后端快照映射。不按历史名称清扫。
  已有同名镜像、遗失记录、旧版仅有 ID 或查询不完整时，先对照原始导入日志、云账号和当前依赖。
  不手工编造记录。无法核实的资源交由原责任人处置。
- 99 删除 mirror 默认保留快照。显式请求仅限当前镜像栈有 05 创建记录的数据盘快照。
  来自上一个栈的恢复种子、旧系统盘快照须单独确认。快照详情见[操作说明](SNAPSHOT.md)。
- 使用专用安装环境并冻结其他写入。云配置名不能证明账号，执行前核对实际账号和租户。
  预览不替代账单审计。外部依赖可能阻止 ROS 删除，遗留资源可能继续计费。
  若云端已部分删除，保存原计划和状态，逐个核对操作记录，禁止强制重跑。

### 被拒绝或中断时

- 同名池换 UID、额外的测试池、属主链断开、VPC 或标签不符、重复实例、API 查询失败、
  ECS 返回不完整均应先停止。核对原始创建记录、CAPI 父对象、实例 ID 和 UID 两路查询。
  先恢复访问并等控制器稳定，再刷新同一组池。不要删状态、改标签或强制移除 finalizer。
  旧资源缺失标签时，即使控制器允许逐台人工授权，本流程也不自动接管。
- 07 前失败、丢失状态或池 UID 已替换时，先对照 ROS 和云端记录人工核查，
  不靠重跑 99 猜测归属。若回退代码，保留受保护的状态副本，避免用旧版清扫逻辑处理未决资源。
- **仅限已登记 Worker 且集群确实无法恢复的网络故障**。独立复核安装记录与全部实例，
  确认接受跳过 Kubernetes 回收及遗留磁盘、负载均衡和费用风险。以下仍为预览。
  只有确认后去掉预览参数才允许逐台强制释放。每次释放前按 ID 和机器 UID 复查，
  未登记或冲突的实例不会作为候选。API 可用、权限失败和未知错误不允许此模式。

```bash
read -r -p 'Verified OpenShift Cluster ID: ' TARGET_ID
ansible-playbook -i ansible/inventory.yml ansible/playbooks/99-teardown.yml -e teardown_target=cluster -e "teardown_offline_cluster=${TARGET_ID:?}" -e teardown_plan_only=true
```

### 离线复核

安装 ansible-core 和 PyYAML 后，在仓库根目录运行 `python3 scripts/ownership_test.py` 和 `python3 scripts/scope_test.py`。
使用临时状态和模拟客户端，覆盖登记、预览、池替换、身份冲突、分页、在线缩容、
离线恢复和隔离烟测。实机验收另见[组合回归指南](PLATFORM-REGRESSION.md)。



split 架构下 `ansible/playbooks/99-teardown.yml` 的所有模式、行为、组合规则、典型场景。

> 适用：split 架构（`mirror-stack` 持久 + `cluster-stack` 短命）。
> legacy 单 stack 架构请用 `ansible/playbooks/99-teardown-LEGACY.yml`，规则不同。
>
> snapshot 相关的生命周期、互斥规则、典型恢复路径有专门一份：
> [`docs/SNAPSHOT.md`](SNAPSHOT.md)。本文聚焦销毁矩阵；snapshot 的"为什么这样设计"
> 看 SNAPSHOT.md。

---

## 1. 核心变量

| 变量 | 默认 | 取值 | 含义 |
|---|---|---|---|
| `teardown_target` | `cluster` | `cluster` / `mirror` / `both` | 拆哪一层 |
| `teardown_preserves_ai` | `false` | bool | mirror 拆除时是否保留 AI cluster + infra-env + ECS image |
| `delete_mirror_snapshots` | `false` | bool | 申请删除有创建记录的 mirror 数据盘快照 |
| `cluster_includes_ai` | `false` | bool | cluster 拆除时是否也拆 AI cluster + infra-env + ECS image（用于改 `openshift_version`） |
| `teardown_confirmed` | `false` | bool | `true` 跳过交互确认；脚本/CI 场景必填 |

---

## 2. 各 target 在云上删什么

### `teardown_target=cluster`（默认）

| 资源 | 默认 | `-e cluster_includes_ai=true` |
|---|---|---|
| `aliocp1-cluster` ROS stack（含 3 master + NLB + SG + 公有云栈内 PrivateZone）| ✅ | ✅ |
| state.yml 里 `cluster_*` 字段 | ✅ | ✅ |
| mirror-stack | ❌ | ❌ |
| AI cluster + infra-env | ❌ | **✅** |
| ECS image（Phase 02 build 的） | ❌ | **✅** |
| state.yml 里 `cluster_id` / `infra_env_id` / `ecs_image_id` / `iso_path` | ❌ | **✅ (清空)** |
| mirror snapshot（vdb）| ❌ | ❌ |

**默认用途**：迭代 cluster install。常见场景。按原安装入口重建，先核对 discovery 镜像是否需要重新导入。

**`cluster_includes_ai=true` 用途**：换 OCP `openshift_version`。AI v2 API 不允许 PATCH 已创建 cluster 的 openshift_version（属于不可变字段），所以必须重建 AI cluster + infra-env + 配套 ECS image。mirror 内容不动（不需要重 build tarball、不需要重导入 image），只需要：`01 → 02 → 04 → 06 → 07`（mirror 用 already_ready 跳过 import，整体 ~50 min）。

### `teardown_target=mirror`

行为受 `teardown_preserves_ai` + `delete_mirror_snapshots` 联合决定。见第 3 节。

### `teardown_target=both`

先按 `cluster` 模式拆 cluster-stack，再按 `mirror` 模式拆 mirror。`teardown_preserves_ai` 在这里没意义（cluster 也死了，AI 留着也没用）—— 不要组合用。

---

## 3. `teardown_target=mirror` 的三种模式

mirror 拆除时的资源处置依赖两个开关。下表是**完整组合矩阵**：

| 命令 | mirror-stack | mirror snapshot | AI cluster + infra-env | ECS image | 下次重建路径 | 总耗时 |
|---|---|---|---|---|---|---|
| `-e teardown_target=mirror`（默认）| 删 | **留** | 删 | 删 | 01 → 02 → 03 (fast-path) → 04 (skip import) → 06 → 07 | ~15 min |
| `-e teardown_target=mirror -e teardown_preserves_ai=true` | 删 | **留** | **留** | **留** | 按原安装入口准备缺失镜像并恢复 | **~10 min** ✨ |
| `-e teardown_target=mirror -e delete_mirror_snapshots=true` | 删 | 删 | 删 | 删 | 01 → 02 → 03 (fresh) → 04 (full import ~30 min) → 06 → 07 | ~70 min |

### 互斥规则

`teardown_preserves_ai=true` 跟 `delete_mirror_snapshots=true` 互斥，playbook 开头 assert 拦截。原因：preserves_ai 假设你下次走 snapshot 恢复（AI install-config 引用的 CA/IP 在快照里仍有效），snapshot 都删了 AI 留着没用——AI 的 ignition / IDMS 跟新 mirror 对不上。

### 为什么 mirror 拆除会牵连 AI cluster + ECS image（默认模式）

它们三个是一组耦合资源：
- AI cluster 的 install-config 被 Phase 04 PATCH 过，里面写死了 **mirror 的 CA cert + IP**（trustBundle + IDMS）
- ECS image (Phase 02) 烤进去了 discovery ignition，里面写死了 **infra-env-id + 同一组 CA/IP**

mirror 重建 = 通常新 CA + 新 IP → AI install-config 失效 → AI cluster 重建 → infra-env 重建 → ECS image 重建。

镜像恢复使用数据盘快照。复用前独立验证 IP、证书、镜像内容和 Assisted 记录仍然有效。
07 成功后会回收有记录的 discovery 镜像。重建前按原安装入口重新准备缺失的镜像。

## 4. state.yml 字段处置

每种模式拆除后 `ansible/state.yml` 的字段变化：

| 字段 | `cluster` | `mirror` 默认 | `mirror -e teardown_preserves_ai=true` | `mirror -e delete_mirror_snapshots=true` | `both` |
|---|---|---|---|---|---|
| `cluster_stack_id` | 清空 | — | — | — | 清空 |
| `api_lb_endpoint`, `worker_sg`, `master_ip*`, `*_zone_id*` | 清空 | — | — | — | 清空 |
| `mirror_stack_id` 系列 (VPC/VSwitch/SG/RamRole) | — | 清空 | 清空 | 清空 | 清空 |
| `mirror_init_password` | — | 清空 | 清空 | 清空 | 清空 |
| `mirror_snapshot_system_id`, `mirror_snapshot_data_id` | — | **保留** | **保留** | 清空 | 保留 / 清空（同 mirror 规则）|
| `cluster_id`, `infra_env_id` | — | 清空 | **保留** | 清空 | 清空 |
| `ecs_image_id`, `iso_path` | — | 清空 | **保留** | 清空 | 清空 |

清空 = 写入空字符串而非 unset，保证 `load_state.yml` 后所有 fact 都已定义（避免 `is defined` 检查歧义）。

---

## 5. 典型使用场景

以下重建步骤针对 Assisted 安装。Agent 和 Apsara 使用原安装入口。
先用相同参数加 `-e teardown_plan_only=true` 核对计划。只拆 mirror 的场景要求集群已退役。
按上面的预览和删除边界核对保留项。Assisted 重建使用 site.yml 重新准备引导镜像。

### 常用预览

以下示例在仓库根目录运行，按实际目标选择一条。先完成前置条件，复核计划并备份，
再去掉 `-e teardown_plan_only=true` 进入交互确认。跨 OCP 版本升级前重新准备镜像内容。

```sh
# 退役集群并保留 mirror
ansible-playbook -i ansible/inventory.yml ansible/playbooks/99-teardown.yml -e teardown_target=cluster -e teardown_plan_only=true

# 退役集群并重建 Assisted 引导材料
ansible-playbook -i ansible/inventory.yml ansible/playbooks/99-teardown.yml -e teardown_target=cluster -e cluster_includes_ai=true -e teardown_plan_only=true

# 仅限集群已经退役，保留可复用的 Assisted 记录
ansible-playbook -i ansible/inventory.yml ansible/playbooks/99-teardown.yml -e teardown_target=mirror -e teardown_preserves_ai=true -e teardown_plan_only=true

# 两栈和已验证的 mirror 数据快照
ansible-playbook -i ansible/inventory.yml ansible/playbooks/99-teardown.yml -e teardown_target=both -e delete_mirror_snapshots=true -e teardown_plan_only=true
```

## 6. 安全 / 互锁

- `teardown_confirmed=false` (默认) 时会交互式 `Type 'yes' to proceed`，规模信息在提示里
- `teardown_confirmed=true` 跳过提示（CI / 脚本用）
- 互斥 assert 在 playbook 第一组 task 里跑，配置错了立刻挂掉不会动云
- 删除 stack 用 `--RetainAllResources false`，stack 里所有资源真删，栈外费用须另行审计
- AI cluster 删除走 `DELETE /clusters/{id}`，status_code 接受 `[202, 204, 404]`（404 = 已经被别人删了，也算成功）
- 归属检查、Worker 回收和 ROS 删除确认失败会停止。部分外围资源清理仍需在云端复核。

---

## 7. 故障排查

| 现象 | 可能原因 | 应对 |
|---|---|---|
| `teardown_preserves_ai=true 跟 delete_mirror_snapshots=true 互斥` assert 失败 | 同时设了两个 true | 按上面的互斥规则选择 |
| 拆 mirror 后想用 snapshot 但发现 image 也被删了 | 控制台手工删 image 时勾了"同时删除快照" | 不可逆，只能 fresh bring-up |
| `DeleteStack` 卡 `DELETE_IN_PROGRESS` 超过 30 min | NLB / ROS 后端慢，或某个资源依赖循环 | 看 Aliyun ROS 控制台 stack 事件日志；通常 EIP/NLB 卸载需要时间 |
| 拆 cluster 后跑 06 报 stale `cluster_stack_id` | 99 拆 cluster 时 state 没清干净（很罕见） | 先核对 ROS GetStack 和状态备份，确认清理结果并恢复可信状态 |

---

## 8. 跟 build / OSS 的关系

`ship_via_oss.yml` 按安装和本次传输生成独立对象键，仅删除本次对象。99 不再递归清理 `transit/`。中断后的对象须按原记录核查。
mirror tarball、版本标记和本地构建目录另行管理。确认保留策略后仅处置已核实的对象。

## 删除中断

99 在每次提交 ROS DeleteStack 前把原始目标、栈类型与 ID、平台、配置名、地域、集群名和时间写入
`state.yml` 的 `pending_ros_delete`。完成对应阶段并清空该栈记录时才解除。响应丢失、轮询中断、
后续镜像或快照清理失败都可能留下记录。原范围和扩大范围的预览与执行都会停止。

先备份现场，暂停并发操作。在原账号及地域的 ROS 控制台按记录的 **栈 ID** 核对事件和删除状态，
对照原始 0600 清单逐项确认 ECS、磁盘、网络、镜像与快照。查询报错不能作为栈已删除的依据。
仅在确认请求未生效、栈仍完好且登记信息一致时，人工复核后将该字段改为 `{}` 并重新预览原目标。
删除进行中等待完成。已删除、失败或只完成部分清理时，保留记录，独立核销残留及状态后再解除阻断。
不要靠更换目标、删除整个状态文件或按同名资源重建记录继续。此保护不提供自动重放或云端回滚。

## Apsara 专有云对等连接

03 只为本次创建并回读一致的两个接口与两条路由写入 mirror_peer_receipt。
保持原账号、地域、profile、栈和两个 VPC 配置。预览 mirror 或 both 时按创建记录
复核系统表、CIDR、互指关系、接口和路由 ID、下一跳。需要 DescribeVpcs、DescribeRouteTableList、
DescribeRouterInterfaces、DescribeRouteEntryList 和按 RouteEntryId 删除的能力。
单页不完整、旧 ID 无记录、返回结构不同、同名或替换对象都要停下核查。
执行前再次复核，删除后确认接口消失。仅退役 cluster 保留连接。
操作中断时保存原始状态，逐项核对云端操作记录、剩余 ID 和依赖关系，交由网络管理员处理。
禁止补写虚假创建记录或用删除栈绕过保护。未在真实专有云验证接口兼容性。
