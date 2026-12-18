# 架构决策提案：复用 Red Hat ACM 管理阿里云上的 OpenShift 集群

**状态为待验证。** 本文记录公有云和 Apsara 的技术选型，供后续设计和验收使用。当前安装无需 ACM 或 AAP，仓库尚未实现下述注册和集中运维流程。现有用户继续使用 [Ansible 安装指南](../ansible/README.md)和[平台巡检指南](PLATFORM-OPERATIONS.md)。

## 决策与理由

优先复用 Red Hat Advanced Cluster Management for Kubernetes（ACM）及其 multicluster engine（MCE）。第一步保留现有 Ansible + ROS 建群路径，在集群验收后按需导入 ACM。先做统一资产管理、只报告的合规检查和集中巡检，暂缓自研第四个通用多集群管理平台。

这样可以独立验证两个问题。一个是 ACM 能否管理已经运行的集群，另一个是云平台生命周期操作能否安全集中执行。前者无需等待 CAPI 迁移、Hosted Control Plane 或阿里云原生建群插件。未来若有客户自助申请、配额审批或计费需求，单独评估这些功能的服务接口。

**支持边界**　以 [ACM 2.16 支持矩阵](https://access.redhat.com/kb/7136928) 为选型依据。OCP 4.20 在 Hub 和受管集群版本列表内，阿里云未列入该矩阵的原生建群提供商。版本匹配不能证明自定义平台、Provider 或整套托管服务获得官方支持。实施前复核实际 OCP、ACM、MCE、AAP 版本、订阅、支持范围和离线依赖。两种云分别验收，现阶段不承诺生产 SLA。

## 管理职责

| 组件 | 计划承担的职责 | 边界 |
|---|---|---|
| ACM / MCE | 导入、集群清单、ManagedClusterSet、Placement、RBAC 和解除管理 | 集群名、标签和分组只用于筛选，不能授权云资源操作 |
| ACM Governance / Observability | 汇总策略结果、指标和告警 | 初期采用 `inform`。监控中断或证据过期时标记未知，禁止据此自动修复 |
| OpenShift GitOps | 版本化分发经评审的策略和配置 | 同一字段只指定一个写入方，避免与 Operator 同时修改底层资源 |
| Ansible Automation Platform（AAP）及本仓库 | 执行 Ansible 作业、审批、调度和留痕，继续负责 ROS、安装、云资源审计和受控销毁 | 保留独立运行方式。云 API 检查结果脱敏后再汇报给 ACM |
| [openshift-capi-alicloud](https://github.com/SammZhu/openshift-capi-alicloud) | 管理 Worker、ECS 归属和健康修复 | 首期维持现有部署位置。控制平面恢复另行设计 |
| [alibaba-cloud-csi-operator](https://github.com/SammZhu/alibaba-cloud-csi-operator) 与 [CCM](CCM.md) | 在受管集群内分别协调存储、节点初始化和负载均衡 | ACM 观察配置和运行状态，保留 CSI 停用、卸载及数据保护逻辑 |

公有云优先试点独立的中心 Hub。隔离的 Apsara 环境采用本地 Hub 和本地自动化执行环境，配套离线镜像、策略包和本地证据存储。按环境验证证书信任、代理和网络可达性、对象存储兼容性及数据出域限制。Hub 自身需要独立备份和恢复演练。

## 从安装到解除管理

1. **注册前核验。** 现有安装与[平台验收](PLATFORM-REGRESSION.md)完成后，按[归属校验](../ansible/tasks/ownership/target.yml)比对在线 `ClusterVersion.spec.clusterID`、登记的 ROS 栈、区域和目标环境。身份不符或不可验证时停止。由管理员明确选择 Hub 和客户分组。
2. **导入并验证。** 按 [MCE 集群导入流程](https://docs.redhat.com/en/documentation/red_hat_advanced_cluster_management_for_kubernetes/2.16/html-single/clusters/index)建立管理关系，验证 Klusterlet、集群可用状态、分组和访问边界。导入会在目标集群安装代理，需独立授权。禁止将导入清单中的凭据写入 Git、日志或验收报告。
3. **先观察再执行。** 先检查 CVO 覆盖项、OLM 安全基线、Worker 凭据期限、CAPI 和 CSI 状态。云侧归属、令牌期限等由 Ansible 检查并汇报带时间戳的结果。后续按白名单启用 [PolicyAutomation 与 AAP](https://docs.redhat.com/en/documentation/red_hat_advanced_cluster_management_for_kubernetes/2.16/html-single/governance/index)，先触发诊断。禁止由违规事件直接删除资源、批准 OLM 安装计划或移除 CVO 覆盖项。
4. **解除管理。** 先停止关联作业、撤销自动化访问并保留审计证据，再执行 Detach。管理命名空间可能被清理，不能作为持久状态的唯一副本。解除管理、Hub 失联或删除管理记录均不得触发 ROS、ECS、磁盘或快照销毁。重新导入时重新核验身份。实际销毁仍走[独立的归属校验和销毁流程](TEARDOWN.md)。

## 推进顺序和验收条件

| 阶段 | 工作 | 验收依据 |
|---|---|---|
| P0 · 离线准备 | 抽象[本地状态读取](../ansible/tasks/load_state.yml)，按集群隔离加密持久状态、凭据和操作锁。保留独立模式，集中模式下明确 AAP 调度与[本地续期定时器](../ansible/playbooks/platform-worker-timer.yml)的唯一执行方 | 模拟两个客户同名集群、错误身份、并发重试、作业中断和过期报告。错误目标零写入，凭据不进入输出，切换调度不重复续期 |
| P1 · 最小试点 | 导入两套隔离测试集群，验证分组、只报告策略和 AAP 只读巡检 | 重复导入幂等，跨客户访问被拒绝，人工制造的配置偏差能被识别。断开 Hub 后验证业务连续性，解除管理再导入前后对比云资源 ID 和卷数据 |
| P2 · 生产准备 | 验证[集中监控](https://docs.redhat.com/en/documentation/red_hat_advanced_cluster_management_for_kubernetes/2.16/html/observability/observing-environments-intro)、受控修复、分批升级、Hub 恢复和目标集群带外恢复 | 分别留存公有云和 Apsara 的测试版本、告警、操作记录和恢复结果。实测 API 不可用、凭据撤销、备份恢复及升级失败时的停止条件 |

### 升级与 CAPI 迁移单独验证

当前 Phase 08a 的 [CAPI CRD 与 CVO 所有权冲突](CAPI-UPGRADES.md)仍会影响升级和支持。导入 ACM 无法解除这一限制。首期试点不通过 ACM 强制升级，也不在 Hub 上覆盖 MCE 管理的 CRD。

并行评估兼容 OCP 原生 API 的方案和独立 CAPI 管理集群方案。采用 MCE 提供的 CAPI 前，核对第三方 Provider 支持范围、技术预览限制、CRD 存储版本与 Webhook。迁移前验证管理端与目标端客户端分离、远程 Node 和 CSR、Bootstrap Secret 隔离及每集群 RAM 身份。生产升级放行需要消除相关 unmanaged 覆盖依赖、确认 `Upgradeable=True`，并在可丢弃集群验证补丁和受支持的跨次版本升级，以及升级后的 Worker、CSI 和 CCM 行为。
