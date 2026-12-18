# 阿里云 OpenShift 混合云架构提案 — ACM 多集群管理与应用交付

**需求已确认，方案待验证。** 托管架构必须覆盖阿里云公有云、Apsara 专有云（私有云）以及两者组成的混合云。当前安装无需 ACM 或 AAP，仓库尚未实现下述注册和集中运维流程。现有用户继续使用 [Ansible 安装指南](../ansible/README.md)和[平台巡检指南](PLATFORM-OPERATIONS.md)。

## 决策与理由

优先复用 Red Hat Advanced Cluster Management for Kubernetes（ACM）及其 multicluster engine（MCE）。保留现有 Ansible + ROS 建群路径，在集群验收后按需导入 ACM。首期试点设两项独立的通过条件，一是集群统一管理与巡检，二是通过 ACM 应用管理和 OpenShift GitOps 将同一应用交付到公有云与 Apsara。暂缓自研第四个通用多集群管理平台。

导入存量集群无需等待 CAPI 迁移、Hosted Control Plane 或阿里云原生建群插件。先验证只读巡检，再向专用测试命名空间授权应用部署。云资源写入另行审批。按[试点验收矩阵](PLATFORM-REGRESSION.md#混合云试点验收矩阵)分别报告互通和隔离模式的结果。

**支持边界**　以 [ACM 2.16 支持矩阵](https://access.redhat.com/kb/7136928) 为选型依据。OCP 4.20 在 Hub 和受管集群版本列表内，阿里云未列入该矩阵的原生建群提供商。版本匹配不能证明自定义平台、Provider 或整套托管服务获得官方支持。实施前复核实际 OCP、ACM、MCE、AAP 和 OpenShift GitOps 版本、订阅、支持范围和离线依赖。两种云分别验收，现阶段不承诺生产 SLA。

## 管理职责

| 组件 | 计划承担的职责 | 边界 |
|---|---|---|
| ACM / MCE | 导入、集群清单、ManagedClusterSet、Placement、RBAC 和解除管理 | 集群名、标签和分组只用于筛选，不能授权云资源操作 |
| ACM Governance / Observability | 汇总策略结果、指标和告警 | 初期采用 `inform`。监控中断或证据过期时标记未知，禁止据此自动修复 |
| ACM 应用管理与 OpenShift GitOps | 按 Placement 选择集群，以 ApplicationSet 分发应用并跟踪各集群的版本与健康状态 | 同一字段只指定一个写入方，避免与 Ansible 或 Operator 同时修改底层资源 |
| Ansible Automation Platform（AAP）及本仓库 | 执行 Ansible 作业、审批、调度和留痕，继续负责 ROS、安装、云资源审计和受控销毁 | 保留独立运行方式。云 API 检查结果脱敏后再汇报给 ACM |
| [openshift-capi-alicloud](https://github.com/SammZhu/openshift-capi-alicloud) | 管理 Worker、ECS 归属和健康修复 | 首期维持现有部署位置。控制平面恢复另行设计 |
| [alibaba-cloud-csi-operator](https://github.com/SammZhu/alibaba-cloud-csi-operator) 与 [CCM](CCM.md) | 在受管集群内分别协调存储、节点初始化和负载均衡 | ACM 观察配置和运行状态，保留 CSI 停用、卸载及数据保护逻辑 |

## 混合云架构

首期按同一客户在两侧各运行独立 OpenShift 集群设计。统一集群清单、策略基线和变更审批，两侧分别维护控制平面、Worker 池、CCM、CSI 和持久数据。单集群跨云拉伸、跨云卷复制和应用自动故障切换需要另行设计与验收。

下图展示受控互通模式的管理与应用交付路径。隔离模式在每个域内独立部署管理组件，按发布编号核对结果。

```mermaid
flowchart TB
    Git["经审批的应用版本与环境配置"] --> Apps["OpenShift GitOps · ApplicationSet"]
    Hub["ACM Hub · MCE"] -->|Placement| Apps
    Hub -->|治理与巡检| Public["公有云 OpenShift"]
    Hub -->|治理与巡检| Private["Apsara OpenShift"]
    Apps -->|应用定义| Public
    Apps -->|应用定义| Private
    AAP["AAP · Ansible"] -->|公有云执行环境| Public
    AAP -->|专有云执行环境| Private
```

| 场景 | 管理方式 | 作业与数据边界 |
|---|---|---|
| 公有云与 Apsara 受控互通 | 在双方认可的管理域部署独立 ACM Hub，两侧集群分别导入。按客户和云环境分组，共享基线并保留环境差异 | AAP 作业在目标云的执行环境运行。只汇聚获准的状态、指标和审计摘要 |
| Apsara 隔离或限制数据出域 | 两侧各设 Hub，各自管理本域集群。通过获批的离线流程分发同版本策略包与镜像，分别记录应用结果 | 专有云本地执行、告警和留存证据。完全离线时仅按批准范围交换脱敏报告，无实时统一视图 |

**跨云操作边界。** 一个集群只指定一个主管 Hub。Ansible 每次操作前核对客户、云环境、账号、API 端点、集群 ID 和 ROS 栈。两侧分别配置 Inventory、RAM 身份、凭据、状态和操作锁。仅凭同名集群或标签不得选择写入目标。禁止因一侧不可达而切换至另一侧云 API。

**断连与恢复。** 设计时分别核对管理链路的 DNS、路由、网段重叠、证书信任、代理、对象存储和数据出域限制。跨云链路中断时保留本地业务与已授权的本地运维，中心将失联状态标为未知，暂停对失联侧的新写入。重连后先核对身份、策略版本和作业结果，重新审批过期变更，禁止盲目重放。Hub 自身需要独立备份和恢复演练。

## 混合云应用交付

以一个能返回版本号的无状态 HTTP 应用为首个样例。客户可以选择仅公有云、仅 Apsara 或两侧同时部署。共用一份 Git 应用基线和固定的镜像摘要。两侧分别配置镜像仓库地址、Route 域名、容量和本地 Secret 引用，禁止把密钥写进应用仓库。将每个环境的目标版本单独固定，支持先升级一侧、验证后再推广，或只回退失败侧。

按 [Red Hat ACM 2.16 GitOps 指南](https://docs.redhat.com/en/documentation/red_hat_advanced_cluster_management_for_kubernetes/2.16/html-single/gitops/gitops)设计。每个客户使用获授权的集群集合，ACM `Placement` 选择目标，Argo CD `ApplicationSet` 根据选择结果为每个目标生成 `Application`。发布前比对实际集群 ID 与批准清单，通过 Argo CD 项目限制源仓库、目标集群和命名空间。Ansible 负责环境准备和验收探测，应用资源由 GitOps 协调。

| 拓扑 | 交付方案 | 试点前提 |
|---|---|---|
| 受控互通 | 优先评估 Pull 模式，由 Hub 分发应用定义，目标集群的 Argo CD 从获准的 Git 源同步 | Hub 和目标集群均部署兼容版本的 OpenShift GitOps，核对 GitOpsCluster 注册、管理通道、Git 及镜像仓库可达性 |
| 隔离双 Hub | 同一发布清单随应用源码和镜像通过批准的离线流程进入各域，再由各自的 ACM 和 GitOps 在本域部署 | 核对源提交、镜像摘要及本地配置版本，按发布编号汇总两域证据。完全隔离时无法由中心 Hub 实时下发 |

**发布保护。** 集群失联、标签变化或解除管理可能改变选中的集群。试点前验证 ApplicationSet 删除行为、应用保留策略和资源清理权限。上述事件不得自动卸载应用或删除数据。只有完成[混合云应用验收](PLATFORM-REGRESSION.md#混合云应用验收)才能报告应用交付通过，跨云流量切换和有状态数据复制另行验收。

## 从安装到解除管理

1. **注册前核验。** 两侧各自完成安装和[单云平台验收](PLATFORM-REGRESSION.md)后，按[归属校验](../ansible/tasks/ownership/target.yml)比对在线 `ClusterVersion.spec.clusterID`、登记的 ROS 栈、区域和目标环境。身份不符或不可验证时停止。由管理员明确选择 Hub 和客户分组。
2. **导入并验证。** 按 [MCE 集群导入流程](https://docs.redhat.com/en/documentation/red_hat_advanced_cluster_management_for_kubernetes/2.16/html-single/clusters/index)建立管理关系，验证 Klusterlet、集群可用状态、分组和访问边界。导入会在目标集群安装代理，需独立授权。禁止将导入清单中的凭据写入 Git、日志或验收报告。
3. **先观察再执行。** 先检查 CVO 覆盖项、OLM 安全基线、Worker 凭据期限、CAPI 和 CSI 状态。云侧归属、令牌期限等由 Ansible 检查并汇报带时间戳的结果。后续按白名单启用 [PolicyAutomation 与 AAP](https://docs.redhat.com/en/documentation/red_hat_advanced_cluster_management_for_kubernetes/2.16/html-single/governance/index)，先触发诊断。禁止由违规事件直接删除资源、批准 OLM 安装计划或移除 CVO 覆盖项。
4. **解除管理。** 先停止关联作业、撤销自动化访问并保留审计证据，再执行 Detach。管理命名空间可能被清理，不能作为持久状态的唯一副本。解除管理、Hub 失联或删除管理记录均不得触发 ROS、ECS、磁盘或快照销毁。重新导入时重新核验身份。实际销毁仍走[独立的归属校验和销毁流程](TEARDOWN.md)。

## 推进顺序和验收条件

| 阶段 | 工作 | 验收依据 |
|---|---|---|
| [P0 · 离线准备](ACM-OFFLINE.md) | 抽象[本地状态读取](../ansible/tasks/load_state.yml)，按集群隔离加密持久状态、凭据和操作锁。保留独立模式，集中模式下明确 AAP 调度与[本地续期定时器](../ansible/playbooks/platform-worker-timer.yml)的唯一执行方 | 模拟两个客户同名集群、错误身份、并发重试、作业中断和过期报告。错误目标零写入，凭据不进入输出，切换调度不重复续期 |
| P1 · 最小试点 | 同一客户在公有云和 Apsara 各导入一个测试集群，验证分组、只报告策略和 AAP 只读巡检 | 重复导入幂等，跨客户访问被拒绝，人工制造的配置偏差能被识别。按[混合云专项验收](PLATFORM-REGRESSION.md#混合云专项验收)验证跨云隔离、断连重连和解除管理 |
| P1 · 应用交付 | 用同一应用验证单侧选址、双侧部署、分批升级和回退 | 按[混合云应用验收](PLATFORM-REGRESSION.md#混合云应用验收)分别记录部署命中范围、版本、实际访问结果和恢复耗时 |
| P2 · 生产准备 | 验证[集中监控](https://docs.redhat.com/en/documentation/red_hat_advanced_cluster_management_for_kubernetes/2.16/html/observability/observing-environments-intro)、受控修复、分批升级、Hub 恢复和目标集群带外恢复 | 分别留存公有云和 Apsara 的测试版本、告警、操作记录和恢复结果。实测 API 不可用、凭据撤销、备份恢复及升级失败时的停止条件 |

### 升级与 CAPI 迁移单独验证

当前 Phase 08a 的 [CAPI CRD 与 CVO 所有权冲突](CAPI-UPGRADES.md)仍会影响升级和支持。导入 ACM 无法解除这一限制。首期试点不通过 ACM 强制升级，也不在 Hub 上覆盖 MCE 管理的 CRD。

并行评估兼容 OCP 原生 API 的方案和独立 CAPI 管理集群方案。采用 MCE 提供的 CAPI 前，核对第三方 Provider 支持范围、技术预览限制、CRD 存储版本与 Webhook。迁移前验证管理端与目标端客户端分离、远程 Node 和 CSR、Bootstrap Secret 隔离及每集群 RAM 身份。生产升级放行需要消除相关 unmanaged 覆盖依赖、确认 `Upgradeable=True`，并在可丢弃集群验证补丁和受支持的跨次版本升级，以及升级后的 Worker、CSI 和 CCM 行为。
