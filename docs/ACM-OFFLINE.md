# ACM P0 — 混合云 Worker 状态隔离和调度交接

[架构提案](ACM-MANAGED-SERVICE.md)的第一步。对已完成 Phase 12 归属登记的公有云和 Apsara 集群，可选用 [platform-managed.yml](../ansible/playbooks/platform-managed.yml) 管理加密登记、OLM/RBAC 只读审计、Worker 客户端巡检和续期。原安装、云资源操作和 CSI 生命周期仍在独立安装目录执行。这里没有创建 ACM Hub、注册集群、调用 AAP API 或部署应用。真实环境验证与[混合云试点](PLATFORM-REGRESSION.md#混合云试点验收矩阵)仍待进行。

## 没有集群时

从仓库根目录使用装有 ansible-core 2.18.x 和 PyYAML 的 Python 环境。测试在临时目录创建两套同名安装，使用模拟 oc、随机临时路径和测试凭据，无需配置 Vault、云账号或 kubeconfig。

```sh
python3 scripts/managed_state_test.py
python3 scripts/security_test.py renewal
```

确认跨客户密文互换、明文替换、账号或凭据错配、错误的在线集群 ID 均被拒绝。测试会中断自己启动的模拟作业，检查竞争者无法接管，另一集群仍能验证。核对续期窗口内只有一次替换，重试不再签发，过期报告失败，退回后旧调度无法再次写入。GitHub Actions 的 security-boundaries 分别执行 managed 和 renewal。模拟结果不能登记为实机验收。

## 为每个目标准备独立输入

以下是有登记记录时的操作。从对应仓库的 `ansible/` 执行。维持原模式的安装无需任何新增配置。集中模式需要以下条件。

1. 在每个客户和云域内，为受信任的执行账号预置仓库外的持久目录 `managed_root`，使用真实绝对路径、权限 0700。所有操作同一集群的作业必须挂载同一份存储，支持原子创建目录和重命名。多份克隆、异步同步目录或各自独立的执行容器不能提供互斥。每个集群只保留一个原安装目录。隔离两侧的存储访问、凭据和作业权限。
2. 将[目标示例](../ansible/vars/managed-target.example.yml)复制到仓库外的受控文件，设置环境变量 `TARGET` 为该文件的绝对路径。替换全部示例值。保留本仓库的 local Inventory，锁定作业模板和变量，禁止调用方传入任意 extra vars、任务起点或跳过任务。每次交接使用全新的 `generation`。
3. 从安装登记核对 `ownership.stack` 的七个字段及 `ownership.capa.namespace`、`ownership.capa.uid`。从独立记录核对 ClusterVersion 的 clusterID 和管理 Secret UID，参照[安全指南](PLATFORM-SECURITY.md)。客户和账号由审批清单提供，离线任务不查询 RAM。在线操作使用目标云内可直达 API 的执行环境，注入经审核、独立且自包含的最小权限 kubeconfig 文件，权限 0400 或 0600。核准其 SHA-256 小写十六进制摘要。禁用外部凭据插件，禁止复用安装管理员凭据、符号链接或多份硬链接。此路径不回退到跳板机或默认上下文。
4. 由凭据服务给每个集群的作业单独注入高熵环境变量 `AO_VAULT_SECRET`（至少 32 字符）。勿写入命令行、Git 或目标文件。仅在原安装目录允许 handoff 和 return。集中调度作业只授权已批准的操作。各次作业使用独立的临时文件和日志目录，禁用事实缓存及敏感调试输出。

## 从本地转入集中调度

先按[本地续期指南](PLATFORM-SECURITY.md)停用已有定时器并等候作业结束。若从未启用，无需运行 disable。停止其他操作机的旧任务，核对当前集群健康、令牌有效期和归属，交接期间暂停变更。确认调度已排空后才传入下面的布尔值。此确认由操作者负责，Playbook 无法查询其他机器的定时器或 AAP 队列。

```sh
ansible-playbook -i inventory.yml playbooks/platform-managed.yml -e "@${TARGET:?}" -e managed_action=handoff -e '{"managed_scheduler_drained":true}'
ansible-playbook -i inventory.yml playbooks/platform-managed.yml -e "@${TARGET:?}" -e managed_action=verify
```

上述两个操作不访问集群。handoff 从本地 state.yml 只提取路由、栈和 Worker 归属字段，不会提升为全局变量或复制凭据。按 Cluster ID 的 SHA-256 建立目录，用 Ansible Vault 加密保存 state.vault。原始 state.yml 保持原样，继续按安装规范保护。交接标记 `ansible/.worker-managed` 会阻止原目录再次启用本地定时器或运行本地 Worker 客户端。verify 默认仅验证密文、目标绑定和交接记录，不能证明线上可用。

## 运行与监控

先在目标云的执行环境进行在线审计和巡检。下列操作要求真实 API，只有 renew 可请求新令牌并更新现有 Worker Secret。继续验证集群 ID、OLM 基线、CAPI 归属、服务账号、权限、Secret UID 与 resourceVersion。禁止并行人工轮换。

```sh
ansible-playbook -i inventory.yml playbooks/platform-managed.yml -e "@${TARGET:?}" -e managed_action=audit
ansible-playbook -i inventory.yml playbooks/platform-managed.yml -e "@${TARGET:?}" -e managed_action=inspect
ansible-playbook -i inventory.yml playbooks/platform-managed.yml -e "@${TARGET:?}" -e managed_action=renew
ansible-playbook -i inventory.yml playbooks/platform-managed.yml -e "@${TARGET:?}" -e managed_action=status
```

通过巡检后仅在一个受控 AAP 模板安排 renew，建议每两分钟执行，避免作业重叠，按原有阈值告警。status 离线检查本次交接的 worker-client-status.json，要求 healthy、报告不超过 300 秒且令牌未过期。缺失、未来时间、错误归属、未完成或旧报告均失败。审计报告 security-audit.json 另存于同一集群目录。两份报告为 0600 的脱敏明文，保护目录完整性，监控作业退出码和刷新时间。状态报告不能授权写入。凭据、栈、归属或版本发生变化时停止调度，重新核实并交接。

## 退回与故障恢复

先停用集中调度，排空队列和运行中作业。在原安装目录使用原目标文件和 Vault 凭据退回。return 将该次交接标为已退役，移除集中密文后才释放本地标记。保留原安装状态与审计记录。重新启用本地调度前先按[安全指南](PLATFORM-SECURITY.md)巡检，过期时按人工轮换流程恢复。

```sh
ansible-playbook -i inventory.yml playbooks/platform-managed.yml -e "@${TARGET:?}" -e managed_action=return -e '{"managed_scheduler_drained":true}'
ansible-playbook -i inventory.yml playbooks/platform-worker-client.yml
```

正常失败由 always 释放锁。进程被强制中断会保留 `.worker-operation.lock` 或集群目录的 `operation.lock`。禁止按时间自动抢锁。先停止两端作业并核对存储挂载、作业记录和在线 Secret UID、resourceVersion，确认无持锁进程后仅移除相应空锁目录。先 verify 再 inspect，禁止回放旧令牌。若交接在写入本地标记后中断，先核实集中密文和代次目录。仍有有效登记时走 return。缺失或已退役时保持两端停止，核实集中入口已失效并留存证据后，才可由安装管理员解除对应的本地标记。不得删除代次历史或恢复旧状态快照来绕过检查。
