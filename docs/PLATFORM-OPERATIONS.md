# 公有云和 Apsara 巡检

> [P3.1 隔离实机验收方案及预检](OIDC-P3.md)　默认仅离线规划。初始环境和镜像分开核验，尚未实机验收。

> [P2.10 维护与卸载](OIDC-LIFECYCLE.md)　先恢复旧认证，核对残留 Pod，再逐组撤信并验收。在线 99 检查工作负载，P1 退出不得用于共享 Provider。仅离线验证。

> [P2.9 CCM 身份迁移](OIDC-CCM.md)　公有云已安装集群可离线规划节点、路由及负载均衡权限。默认仅节点查询，候选镜像未发布。切换包含停机窗口，原安装认证保持不变。

> [P2.8 CSI 身份迁移](OIDC-CSI.md)　Disk 与 NAS 的控制器和节点分别绑定角色。默认认证不变。候选 Operator 和新 CRD 尚未发布，仅离线验证。切换后须先回滚再运行原 08 或变更后端。

## AEVP Worker

在仓库根目录用 ansible-core 2.18 验证单区、跨区及拒绝用例。

```sh
ansible-playbook -i localhost, ansible/playbooks/verify-worker-peak.yml
```

同一命令还覆盖两域接入、混用拒绝、初次创建和登记后巡检。试点签名包由 AEVP 的 `delivery.yml` 恢复三个平级 Git 目录。接收方使用 AEVP 执行离线版本检查和 `platform-pilot.yml`，后者只读取 ReviewOnly 投影，绝不创建资源。不得将解压的普通源码目录或两个组件的开发分支替代锁定的 Git 检出。正式镜像不变。

公有云新建 VPC 选择 jump，启用跳板机。Apsara 选择 helper 时需要已有 VPC 与交换机，选择 peering 时只给出操作机 VPC 并复核路由。现场还需验证 SSH、DNS 和网络连通性。Worker 系统盘按模板的 40 GiB 核价。首次使用[身份初始化指南](PLATFORM-SECURITY.md)单独核实 Cluster ID，10 后审批 create 并安全交接短期令牌，12 登记 CAPA 后才可 inspect。已经登记时不得重新 create。禁止将 ReviewOnly 手改为 Approved。

03 拒绝 AEVP ReviewOnly 和缺少 ROS 第二区槽的输入。12 在创建 Worker 网络前验证实际选区、每区副本和第一个池临时扩容一台的预留。单物理区在 ROS 槽位可重复，Worker 只计算一次。选区变化时停止，重新询价和审批。未使用 AEVP 的原入口不变。aevp_mode 和 aevp_worker_peak 仅用于参数一致性检查，不能替代授权验签。当前不开放实机执行。

> **ACM P0 可选模式**　已登记的独立安装可按[加密状态与 Worker 调度交接](ACM-OFFLINE.md)运行离线验证。交接后由集中入口巡检和续期，暂停下文的本地 Worker 客户端与定时器。ACM 注册和双云实测仍待开展。

> **首次部署** 请先阅读[OLM 安全基线和 Worker 凭据操作指南](PLATFORM-SECURITY.md)。
> 目前仅放行 OCP 4.20.50 及以上的 4.20 正式补丁。07 后从 `ansible/` 执行
> `ansible-playbook -i inventory.yml playbooks/platform-security-audit.yml`。08 会复查安全基线，避免 CSI 重复部署。
> 若启用 OADP，请在 08 前准备订阅、人工批准计划并验证安装。
> 完成 10 后按指南创建专用服务账号，再执行 12。新池使用 `capa-workers`。登记后从 `ansible/` 执行
> `ansible-playbook -i inventory.yml playbooks/platform-worker-client.yml` 检查期限和权限。
> 默认提前 30 分钟告警，`platform-worker-timer.yml` 需显式启用，剩余 15 分钟内才自动续期。
> 旧池不自动迁移，Phase 11 已停用。两种云均待实机验收。

公有云与 Apsara 的统一巡检和断连处理见[混合云架构提案](ACM-MANAGED-SERVICE.md#混合云架构)。当前仍按下文逐集群执行，无需部署 Hub。两侧使用各自的安装目录、状态和凭据，分别留存巡检结果。

未来试点须单独执行[混合云应用验收](PLATFORM-REGRESSION.md#混合云应用验收)，核对 GitOps 状态和两侧应用实际访问结果。当前平台巡检不覆盖应用交付。

## OLM 巡检

从 `ansible/` 执行 `ansible-playbook -i inventory.yml playbooks/platform-security-audit.yml`。
发现 `audit_incomplete`、超时或旧报告时，先排查权限、API 与本地文件状态。
按[安全指南](PLATFORM-SECURITY.md)复核待审批和失败计划，启用 OADP 时再执行
`ansible-playbook -i inventory.yml playbooks/platform-oadp.yml`，检查当前安装是否可用于备份。

## Worker 凭据监控

单独监控 `worker-client-status.json` 的 UTC 和 state，确认每轮结束后刷新。
warning、due、expired、failed 或报告过旧都要处理。定时续期、停用和过期恢复按
[操作指南](PLATFORM-SECURITY.md)执行。平台健康检查不能代替令牌巡检。

## 安装前验证

从安装仓库的 `ansible/` 目录执行。联网时先按[版本指南](PLATFORM-VERSIONS.md)同步
干净的同级仓库。准备好 Git、Ansible、oc、Python 3、PyYAML 和 jsonschema。
离线交付时同时带上同级仓库的 Git 元数据、`custom_manifests/`、`scripts/check_combination.py`
和 `ansible/` 全目录。验证机不要混用生产配置。建议使用全新检出，保留默认 inventory。

```sh
ansible-playbook -i inventory.yml playbooks/platform-compatibility.yml -e cloud_platform=public
ansible-playbook -i inventory.yml playbooks/platform-compatibility.yml -e cloud_platform=apsara
```

两套平台锁定的提交相同时可以共用检出。若将来不同，分别在对应的工作目录同步。
仅有 kubectl 时加 `-e compatibility_cli=kubectl`。CI 通过 Ansible 检出固定源码，
从两个 config/default 渲染控制器并检查镜像、ServiceAccount 与绑定的核心权限。
每个平台跑五组配置，覆盖单区和三区 Worker、Disk 与 NAS 同开、NAS 不可用、显式关闭 NAS 和双停用。
与 Phase 08 共用管理器最终镜像替换任务，核对公开固定摘要和模拟 Apsara 私有摘要。
同时验证 Worker 区域映射、CSI 与 CCM、凭据引用与 Apsara 修订号切换及回滚、手动 CatalogSource 的锁定摘要。
三区仅验证渲染，不代表专有云支持三区实装。
报告输出版本、提交、公开摘要及验收状态。不会运行 webhook 或查询镜像站。
两平台的 `pending` 需要[实机记录](PLATFORM-REGRESSION.md)才能调整。

## 入口与归属边界

| 操作 | 前置条件与核对范围 |
|---|---|
| 首次 split 安装，含 00 至 07 | 无需预先登记。07 在安装后记录 OpenShift Cluster ID 和栈信息。08b、08c、08d 只依赖源码、构建环境和已准备的镜像站 |
| site-post、08a、08、08e、09 至 15、CVO 恢复、CSI 生命周期 | 先核验登记的 ID、栈、VPC 和端点。集群写入口再核对实际部署机的 kubeconfig。10 上传云镜像时复用部署机前置核验。CI 仅处理本地启动盘的 `skip_upload_until_gate=true` 模式无需登记 |
| 巡检、诊断、资源审计、组合验收 | 使用已登记集群。12 成功后记录池 UID 和实例映射。旧安装或 Worker 正常替换后先按[归属指南](TEARDOWN.md)独立复核、登记或刷新 |
| 预览与 99 | cluster 和 both 核对登记的集群与 Worker。mirror 仅允许集群栈和归属均已清空。单独的预览入口不会进入删除流程 |

使用与执行一致的目标和选项预览。在线执行重新核验，涉及**全群** LoadBalancer 服务、PVC 和直接使用它们的 Pod，
再缩容已登记池并删除目标 ROS 栈。非 Delete 的 PV 或遗留快照内容会阻断。直接回收云资源须有对应记录，
包括导入镜像、12 创建的网络项和显式选择的 05 数据盘快照。孤儿盘、CSI 快照、NAS、共享私有域和未登记网络项
交由人工审计。具体保留模式和离线故障限制见[销毁手册](TEARDOWN.md)。

## 安装后的只读入口

回到对应安装目录的 `ansible/`。使用原 inventory、group_vars、state.yml 和云身份。
先按[归属指南](TEARDOWN.md)核查登记。通过跳板机读取 /root/kubeconfig，
本地直连读取 output_dir/auth/kubeconfig。所有入口都不会写集群或云端。
查询权限不足、API 不可达或目标不符时，先排查错误，不能据此判定资源不存在。

```sh
ansible-playbook -i inventory.yml playbooks/platform-health.yml
ansible-playbook -i inventory.yml playbooks/platform-diagnostics.yml
ansible-playbook -i inventory.yml playbooks/platform-resource-audit.yml
ansible-playbook -i inventory.yml playbooks/platform-teardown-plan.yml -e teardown_target=cluster
```

- 健康检查面向启用了 CSI 的完整安装。检查 CAPI Core、CAPA、CSI Operator 的最新副本
  与 CSI 当前代的 Enabled、保护 finalizer 及 conditions。停用或未安装时该门禁不通过。
- 诊断在能读取对象时即使状态异常也会生成本地 `platform-health-*.json`，权限 0600。
  仅保存 UTC 时间、布尔值与计数。登记池逐一核对目标副本、Machine、Ready Node、ProviderID 与 ECS 归属。
  检查 Disk 和 NAS 控制器、节点插件及配置，按 CCM 开关核对部署，比较 CAPA、CSI Operator、启用的 CCM
  的镜像引用与 Pod imageID。CAPI Core 核对副本，CSI 插件核对标签。需允许读取相关工作负载、节点、全群 PVC、
  PV、VolumeAttachment 和云实例。默认统计超过 1800 秒的 Machine 或基础设施删除、全群 Pending PVC，
  以及阿里云超时删除、未挂接或缺失 PV、节点的卷附件。可通过 `-e platform_stale_seconds=3600` 调整阈值。
  巡检不清理资源。归属未证实或有异常计数时健康门禁失败。读取失败时可能无完整报告。不要上传原始日志、状态文件或 kubeconfig。
- 资源审计核对已登记 Worker、属主链、地域、VPC 和 ECS 身份标签。按阿里云盘 PV 与
  VolumeSnapshotContent 的句柄，在配置的账号和地域逐个查询磁盘与快照。
  需要快照 API 及 DescribeInstances、DescribeDisks 和 DescribeSnapshots 权限。
  未就绪、非标准或重复句柄需要人工复核。结果只证明被引用对象存在，无法证明存储独占归属，
  不覆盖未被引用的资源、NAS 文件系统或全账号孤儿扫描。不可作为删除授权。
- 销毁预览仅包含只读任务，复用 99 的 ROS、VPC、集群及 Worker 检查。
  另可选择 mirror 或 both。输出含真实标识，请留在本地。集合变化需重新核对。
  在线预览列出 PVC、直接引用的 Pod、LoadBalancer 服务、PV 和快照内容，以及目标范围内的已登记云资源。具体限制见[销毁手册](TEARDOWN.md)。

## 离线故障测试

从仓库根目录在已安装 ansible-core 和 PyYAML 的环境运行。模拟客户端对写操作做断言。

```sh
python3 scripts/image_provenance_test.py
python3 scripts/platform_versions_test.py
python3 scripts/ownership_test.py health degraded diagnostics preview audit audit-mismatch foreign
python3 scripts/ownership_test.py health-ecs_ownership health-workers health-capa_digest health-disk health-nas health-ccm
python3 scripts/scope_test.py interrupted error
python3 scripts/platform_regression_test.py recover-worker recover-swapped restore-disk restore-changed
python3 scripts/platform_regression_test.py replace-node partial next-page api-timeout mirror-drift new-cr nas
python3 scripts/platform_versions_test.py
```
