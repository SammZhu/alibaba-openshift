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

## 3. 轮换和故障恢复

**没有自动续期。** 在实际失效时间前完成轮换并监控 CAPI 连通性。过期会中断节点关联和维护。
在 all.yml 中将 worker_token_file 改为新的私有文件名，保留旧文件直到验证完成。
用同一操作机、原 state 和重新核实的 ID 执行

```bash
read -r -p 'OpenShift Cluster ID ' TARGET_ID
ansible-playbook -i inventory.yml playbooks/platform-worker-client.yml -e worker_client_action=rotate -e "worker_confirm_cluster=${TARGET_ID:?}"
ansible-playbook -i inventory.yml playbooks/platform-health.yml
```

轮换不扩缩池。检查新令牌生效、旧权限撤销或到期、nodeRef 以及节点状态，按凭据流程销毁旧文件。
已配置有效令牌的后续公有云整套重跑可用 `site-post.yml`，会重新协调池和网络。
发现遗留 default 池或旧 Secret 时停止。不要跨命名空间搬运对象、修改 UID 标签或伪造归属。
先限制访问、排查曾接触安装凭据的主体，按集群凭据泄露流程撤换旧凭据。
登记原命名空间并安排受控排空、重建和验证。自动化不会删除旧对象或接管它们。
部分创建失败时保留现场，人工核对服务账号、角色、绑定、Secret 归属及 API 操作记录。

## 4. 离线和实机验证

安装 ansible-core 与 PyYAML 后运行 `python3 ../scripts/security_test.py`。
模拟检查不证明目标版本的 oc、SA 令牌期限、CAPI 客户端所需权限或云端路由接口兼容性。
公有云和 Apsara 都要验证初装、轮换、过期拒绝、租户隔离、节点关联、驱逐和删除，
再按[组合验收指南](PLATFORM-REGRESSION.md)完成扩缩容与存储回归。当前均待实机验收。
