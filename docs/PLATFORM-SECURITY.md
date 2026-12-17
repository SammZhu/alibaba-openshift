# OLM Classic 安全基线与 Worker 凭据

适用于公有云和 Apsara 的 split 安装。以下命令从安装仓库的 `ansible/` 执行。
保留原 inventory、安装目录与 state.yml，旧环境先按[归属指南](TEARDOWN.md)核对并登记。
使用固定版本的同级仓库。无实机时只运行文末的模拟测试。

## 1. 安装前和升级后

本工程目前只放行 4.20 的正式补丁，从 [4.20.50](https://access.redhat.com/errata/RHSA-2026:113687) 起。
其他分支尚未审核。旧锁中的 4.20.22 仅为历史记录。安装前核对发布通道、镜像站、
安装程序和 RHCOS 启动镜像。更新配置不会升级运行中的集群。控制器正式版本未变。
完成 Phase 07 后执行

```sh
ansible-playbook -i inventory.yml playbooks/platform-security-audit.yml
```

此入口只对已登记集群执行 oc get，不取 Secret、不改 OLMConfig、RBAC、订阅或安装状态。
需读取 ClusterVersion、OLMConfig、全局 CSV、Subscription、OperatorGroup、CRD 和两级角色及绑定。
仅在操作机保存 `security-audit.json`，权限 0600，含 UTC、计数和问题代码。
身份错误、读取失败或分页不全会中止，旧报告可能仍在，必须同时检查退出状态和时间。
单独盘点时可加 `-e security_report_only=true`，它仅允许完整报告中的发现，不能绕过部署门禁。

按 [RHSB-2026-022](https://access.redhat.com/security/vulnerabilities/RHSB-2026-022) 处理。
确认 ClusterVersion 最新历史是 Completed 且匹配目标。升级后检查管理员是否已明确设置
`OLMConfig/cluster.spec.features.roleAggregation.disable=true`。本地策略即使在新装上也要求显式值。
若缺失，先评估既有授权和业务依赖，由平台管理员按公告变更并等待收敛。
逐个复核 enableAPIs 例外，清理不必要的聚合标签、admin/edit/view 写权限及遗留绑定。
检查前后同时确认合法租户仍能使用被授权的 API。审计不会自动移除任何权限。

在已核实的部署机使用对应 kubeconfig 进一步定位。避免外传绑定主体。

```sh
oc get olmconfigs.operators.coreos.com cluster -o yaml
oc get subscriptions.operators.coreos.com,operatorgroups.operators.coreos.com,clusterserviceversions.operators.coreos.com -A
oc get clusterrole admin edit view -o yaml
oc get clusterrolebindings
oc get rolebindings -A
```

默认 Phase 08 直接部署 CAPA 和 CSI。不要分发 CAPA 的准备版 CSV 或同时启用另一套管理器。
可选 OADP 通过 OLM Classic 安装，默认关闭，启用前强制审计，安装后再次检查。
统计 Automatic 订阅和全局 OperatorGroup 以便人工复核。CSI 的 AlibabaCloudCSIDriver
属于集群级 CRD，命名空间 RoleBinding 不授予该权限。CAPA 五项 CRD 是命名空间级。
检查全部 ClusterRoleBinding 和 Worker 命名空间有效权限，包括 Secret、Pod、工作负载、
角色转授及机器写入。计数包含合法系统授权，按绑定与 API 计，不等同于用户数。
静态检查无法解析外部组成员、所有间接提权路径或完整授权器链。
已发布的 CAPA v0.1.26 仍跨命名空间监听，须限制集群内所有 CAPA 写权限。
CSI v0.1.16 的无属主资源风险仍按[部署指南](POST-INSTALL.md)核对。

## 2. 首次创建 Worker 客户端

先完成 08a、08 和 10。公有云可按下面的顺序分步执行，Apsara 则按
[专有云指南](apsara/QUICKSTART.md)先运行至 10。不要让非管理员写入 capa-system、
capi-system 或 Worker 命名空间。检查 [RBAC 清单](../custom_manifests/worker-client-rbac.yaml)
并确认服务账号和同名集群角色、绑定均不存在。

```sh
ansible-playbook -i inventory.yml playbooks/08a-capi-core.yml
ansible-playbook -i inventory.yml playbooks/08-deploy-post-install.yml
ansible-playbook -i inventory.yml playbooks/10-prepare-worker-bootimage.yml
```

在操作机创建私有目录，在 `group_vars/all.yml` 中设置如下变量。文件由 Playbook 首次创建，
不要预建文件。仅使用当前用户拥有的私有目录，禁止共享路径、链接和仓库内路径。

```sh
install -d -m 0700 "$HOME/.alibaba-openshift"
```

```yaml
worker_namespace: capa-workers
worker_token_file: "{{ lookup('env', 'HOME') }}/.alibaba-openshift/worker-01.token"
```

从独立记录核实 OpenShift Cluster ID。以下操作会创建专用服务账号、集群角色和绑定，
申请有效期 24 小时的短期令牌。实际期限以 API 服务器签发值为准。
客户端可以管理节点、驱逐和删除 Pod，仍是高权限凭据。不要发给租户或写入变量、日志和 Git。
只使用受信任的操作机和跳板机，不要开启 Ansible debug 或保留远端模块文件。

```bash
read -r -p 'OpenShift Cluster ID ' TARGET_ID
ansible-playbook -i inventory.yml playbooks/platform-worker-client.yml -e worker_client_action=create -e "worker_confirm_cluster=${TARGET_ID:?}"
```

仅在上一步成功后继续。公有云执行以下命令，Apsara 则使用 `site-apsara.yml -e apsara_from=12` 恢复。
Phase 12 会创建带集群标记的专用命名空间、验证 SA 身份和部分允许及拒绝权限。
只用 API 地址、CA 与专用令牌组装工作负载 kubeconfig。引导数据和凭据通过标准输入写入，
不写固定临时文件。已有 Secret 必须有匹配的集群标记和标签，替换时保留 UID 和 resourceVersion。
旧 Phase 11 已停用。

```sh
ansible-playbook -i inventory.yml playbooks/12-capa-machinedeployment.yml
```

## 3. 到期巡检和自动续期

Phase 12 成功登记后，从原操作机执行。公有云走已登记跳板机，Apsara 使用原跳板机或
安装目录的直连 kubeconfig。操作机、API 和跳板机须同步时钟。首次安装用的私有文件不会随自动续期更新。
Phase 12 重跑会校验集群中的现用凭据，不会把旧文件写回。不要从磁盘副本恢复令牌。

```sh
ansible-playbook -i inventory.yml playbooks/platform-worker-client.yml
```

默认 inspect 不签发令牌、不修改集群对象，会读取管理 Secret 并执行身份和授权查询。
它检查安装、OLM、基础设施 UID、父 Cluster、命名空间、Secret 标记、API 与 CA，
核对 ServiceAccount UID、专用角色及绑定。逐项验证节点和 Pod 管理、驱逐、卷挂载查询，
拒绝 Secret 读取、Pod 创建和 exec、签发令牌、转授、模拟身份、CSR 审批及 CAPI/CSI 写入等权限。
`worker_client_extra_grants` 表示直接或内置组绑定引入高风险权限或引用无法解析，需核查所有命名空间。
权限探测是抽样检查。JWT 字段仅用于检查身份约束和期限，未过期的令牌还必须通过 API 认证。
CAPA v0.1.26 自身仍依赖 Secret 监听，不能直接换用未发布版本的单 Secret 读取权限。

| 状态 | 默认剩余时间 | renew 行为 |
|---|---|---|
| healthy | 大于 30 分钟 | 不签发 |
| warning | 大于 15 分钟且不超过 30 分钟 | 预警，不签发 |
| due | 大于 0 且不超过 15 分钟 | 仅在所有检查通过后续期 |
| expired | 已到期 | 停止，人工恢复 |
| failed | 无法安全完成 | 核对现场，禁止强制覆盖 |

在 `group_vars/all.yml` 设置整数秒，要求 `300 <= worker_renew_before_seconds < worker_warn_before_seconds <= 43200`。
为执行耗时、时钟差和重试预留充足时间。申请 24 小时，以 TokenRequest 实际到期时间为准。
若新令牌已进入预警期、距续期窗口不足 120 秒或到期时间与 JWT 不符，拒绝写入。
最终状态非 healthy 时返回非零。检查退出码、日志和 0600 的 `worker-client-status.json`
中的 UTC、state、updated、expires_utc 与 remaining_seconds。失败可能无期限字段。
进程被终止、主机不可达或无法写文件时报告可能过期。监控应同时关注报告缺失或长时间未刷新。
未配置消息推送，需将这些信号接入现有告警系统。

从独立记录核实 Cluster ID，并在使用对应安装 kubeconfig 的部署机核实 Secret UID。
下例为默认命名空间，定制时替换为已登记的值。不要输出 Secret 内容。

```sh
oc get clusterversion version -o jsonpath='{.spec.clusterID}{"\n"}'
oc -n capa-workers get secret caworkers-kubeconfig -o jsonpath='{.metadata.uid}{"\n"}'
```

回到操作机的 `ansible/` 目录，用 Bash 在同一会话中执行。先检查一次，再预览定时任务。

```bash
read -r -p 'OpenShift Cluster ID ' TARGET_ID
read -r -p 'Worker Secret UID ' SECRET_UID
confirm=(-e "worker_confirm_cluster=${TARGET_ID:?}" -e "worker_confirm_secret=${SECRET_UID:?}")
ansible-playbook -i inventory.yml playbooks/platform-worker-client.yml -e worker_client_action=renew "${confirm[@]}"
ansible-playbook -i inventory.yml playbooks/platform-worker-timer.yml "${confirm[@]}"
```

renew 仅在 due 窗口执行签发，验证新令牌后带原 UID 和 resourceVersion 更新
`caworkers-kubeconfig` 并回读。遇到冲突或回读失败先重新 inspect，结果未知时不要盲目重试。
不更新引导 Secret、池、ECS、安装状态或本地令牌。**定时任务默认关闭**。
仅在持续在线、受控的 Linux 操作机使用同一用户的 systemd 用户管理器和默认配置目录。
确认退出登录后服务仍可运行，SSH 主机指纹已核实，密钥和 oc 可在非交互会话使用，
当前仓库及配置只允许受信任管理员修改。路径不得有空格，如需补充 PATH，在 all.yml 指定
`worker_timer_path`，仅列出可信绝对目录。预览会显示具体命令和按安装路径生成的单元名。
确认一次检查成功、耗时小于 4 分钟，且没有其他调度器管理这个集群后再启用。

```bash
ansible-playbook -i inventory.yml playbooks/platform-worker-timer.yml -e worker_timer_action=enable "${confirm[@]}"
systemctl --user list-timers --all 'alibaba-worker-*.timer'
```

首次约 30 秒后执行，此后每轮结束约 2 分钟后执行，单次上限 4 分钟。
检查用户 journal 及报告是否刷新，预警窗口的非零退出也应触发监控，后续周期继续检查。
其他环境可由现有调度器串行调用以上 renew 命令。不要在定时任务中传令牌或云密钥。
移动目录、人工轮换、升级或销毁前，从原路径停用并等待在途调用结束。停用保留用户单元文件。

```sh
ansible-playbook -i inventory.yml playbooks/platform-worker-timer.yml -e worker_timer_action=disable
```

## 4. 人工轮换和故障恢复

过期会中断节点关联和维护。保持原集群和 Secret，停止定时任务，重新核对两个 ID。
在 all.yml 中将 worker_token_file 改为新的私有文件名。旧令牌过期时会跳过旧令牌在线认证，
仍需通过归属、格式、账号 UID 和新令牌的全部检查。损坏的 Secret 或变更的 UID 不会自动接管。

```bash
read -r -p 'OpenShift Cluster ID ' TARGET_ID
read -r -p 'Worker Secret UID ' SECRET_UID
ansible-playbook -i inventory.yml playbooks/platform-worker-client.yml -e worker_client_action=rotate \
  -e "worker_confirm_cluster=${TARGET_ID:?}" -e "worker_confirm_secret=${SECRET_UID:?}"
ansible-playbook -i inventory.yml playbooks/platform-worker-client.yml
ansible-playbook -i inventory.yml playbooks/platform-health.yml
```

更新 Secret 不会立即撤销旧令牌。核查控制器是否重新建立连接，确认新令牌生效后恢复调度。
轮换不扩缩池。检查新令牌生效、旧权限撤销或到期、nodeRef 以及节点状态，按凭据流程销毁旧文件。
已配置有效令牌的后续公有云整套重跑可用 `site-post.yml`，会重新协调池和网络。
发现遗留 default 池或旧 Secret 时停止。不要跨命名空间搬运对象、修改 UID 标签或伪造归属。
先限制访问、排查曾接触安装凭据的主体，按集群凭据泄露流程撤换旧凭据。
登记原命名空间并安排受控排空、重建和验证。自动化不会删除旧对象或接管它们。
部分创建失败时保留现场，人工核对服务账号、角色、绑定、Secret 归属及 API 操作记录。

## 5. 离线和实机验证

安装 ansible-core 与 PyYAML 后运行 `python3 ../scripts/security_test.py`。
测试分别可加参数 `baseline` 或 `renewal`，模拟定时任务仅预览，不安装单元。
模拟检查不证明目标版本的 oc、SA 令牌期限、CAPI 客户端所需权限或云端路由接口兼容性。
公有云和 Apsara 都要验证初装、轮换、过期拒绝、租户隔离、节点关联、驱逐和删除，
再按[组合验收指南](PLATFORM-REGRESSION.md)完成扩缩容与存储回归。当前均待实机验收。
