# P2.10 · 维护与卸载

> [P3.1 隔离实机验收方案及预检](OIDC-P3.md)　默认仅离线规划。初始环境和镜像分开核验，尚未实机验收。

适用于已登记的公有云集群，当前只跑过离线模拟。原 AK/SK、AssumeRole 和 Apsara 安装继续走原入口。未使用 P2 的集群无需创建 OIDC 配置。以下流程保留 Issuer、共享 Provider、Discovery、JWKS、原始凭据和节点角色。不要把 P1 实验退出作为卸载步骤。

## 离线验收

在仓库根目录使用已安装 ansible-core 2.18 的 Python 环境。以下测试自行创建临时目录及模拟命令，不要把测试配置用到集群。

```bash
python3 -B ansible/tests/p2/test_lifecycle.py
python3 -B ansible/tests/p2/test_deploy.py
python3 -B ansible/tests/p2/test_csi.py
python3 -B ansible/tests/p2/test_ccm.py
env -i PATH="$PATH" HOME="$(mktemp -d)" ANSIBLE_PIPELINING=True ansible-playbook -i localhost, ansible/tests/p2.yml
```

## 维护窗口

以下均为需要另行批准的实机操作。冻结自动扩缩容、发布、凭据轮换和其他写入。先保留上一版本镜像、原配置、审核记录及恢复材料，验证旧身份能继续管理资源。逐组操作。只做维护时执行到恢复旧认证及复查即可，保留 RAM 授权需要继续保护对应 ServiceAccount 的使用和 token 签发权限。

| 组 | INPUT 与停止条件 | 恢复后的验收 |
|---|---|---|
| capa | [08 身份输入](OIDC-CAPA-08.md)，只保留 capa。等待机器扩缩容、回收和 Ignition 下载完成，保留候选证明及原 Secret 版本 | 原镜像和 Secret 引用恢复，控制器 rollout 成功，机器状态稳定 |
| csi | [CSI 输入](OIDC-CSI.md)，包含全部启用的 Disk、NAS 控制器和节点。暂停卷创建、扩容、挂载和快照 | Operator 已协调回原认证，无 Prepare 或 Active，核对 DaemonSet、挂载、读写及历史卷 |
| ccm | [CCM 输入](OIDC-CCM.md)，只保留 ccm。暂停新节点、路由和负载均衡变更 | 核对原副本、领导选举、节点 Ready、地址、路由与 Service 后端 |

在 ansible 目录的 Bash 中，为每组单独配置 GROUP、INPUT、APPROVAL_FILE。INPUT 是原受保护的完整配置，不包含动作或审批变量。APPROVAL_FILE 只含所选组的身份回滚审批。禁止混用多组审批。操作机需能读取集群 UUID、所有命名空间的 Deployment、DaemonSet、Pod，CSI 还要读驱动 CR。按原组件指南配置其余权限。

```bash
RAM=(ansible-playbook -i inventory.yml playbooks/identity-oidc-components.yml -e "@${INPUT:?}")
"${RAM[@]}" -e p2_action=inventory
```

inventory 回报所选角色、策略、挂接和阻塞组件，允许报告正在使用的身份。仅能访问 RAM 时可使用 audit，不能以此作为退出验收。停止入口调用原组件回滚任务，保留控制器服务。它不会自动撤销角色。

| GROUP | APPROVAL_FILE 中置为 true 的键 | 确认键及其字符串格式 |
|---|---|---|
| capa | capa_identity_reviewed | capa_identity_confirm 为 `rollback/<账号>/<集群UUID>/<候选摘要>` |
| csi | csi_identity_reviewed | csi_identity_confirm 为 `rollback/<账号>/<集群UUID>/<Operator摘要>/<插件摘要>` |
| ccm | ccm_identity_reviewed | ccm_identity_confirm 为 `rollback/<已审核的CCM计划approval值>` |

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc-stop.yml -e "@${INPUT:?}" -e "p2_stop=${GROUP:?}" -e "@${APPROVAL_FILE:?}"
"${RAM[@]}" -e p2_action=inventory
```

等待终止中的旧 Pod 消失。CSI 回滚后 Operator 保留空闲专用 ServiceAccount 供重试，随驱动 CR 生命周期管理。不要为清身份删除 CR、PV、PVC 或 StorageClass。若仍有阻塞项或恢复失败，保持授权，核查所有权、指纹、镜像、Secret 版本和 Operator 事件。勿强制删除 Pod、卷保护 finalizer 或身份注解。临时维护后重新启用时，按原组件指南走 preflight 及切换流程，CSI 从 prepare 开始，CCM 从 stage 开始。

## 永久退出

先确认旧身份能够完成后续回收，或在原控制器仍健康时完成依赖清理。核对保留卷与快照、LB 和路由归属、Worker 实例及 Ignition 对象。保留受保护的 OSS 过期规则，独立检查到期结果。禁止直接清桶、移除共享规则或删除节点角色。确认不再有外部签发、定时任务和其他消费者，已导出的令牌不能通过扫描集群发现。

分别核对 ACCOUNT、CLUSTER_ID 和 COMPONENTS。后者是当前 INPUT 中按字母排序、逗号分隔的组件键，CSI 使用具体组件名，如 `csi-disk-controller,csi-disk-node`。必须与 inventory 一致。

```bash
"${RAM[@]}" -e p2_action=revoke -e p2_consumers_stopped=true -e "p2_confirm=revoke/${ACCOUNT:?}/${CLUSTER_ID:?}/${COMPONENTS:?}"
"${RAM[@]}" -e p2_action=verify_exit
```

撤信先核对所有目标的归属、信任、策略和引用计数，再解绑、删除角色、删除专用策略，逐步回读。重复 revoke 应为零变更。中断后保持输入不变，重新 inventory 并复跑。verify_exit 遇到角色、挂接、策略或受管消费者残留即失败。已撤信后要恢复 OIDC，须重新审核并通过原 RAM apply 创建，再走组件切换。等待历史会话到期，不假设删除角色立即使全部旧凭据失效。

全部组验收后再按 [99 卸载指南](TEARDOWN.md) 预览和执行。在线公有云 cluster 或 both 在计划及确认后复核模板、Pod 和 CSI 期望状态。原资源回收仍由 99 按已确认的 UID 与保留策略执行。99 不查询 RAM 剩余角色，离线灾备路径无法证明消费者已退出。不要用离线参数绕过检查。无法访问集群时暂停自动撤信，按独立事故流程核实。

## 共享边界

P2 的入口没有删除 Provider 或托管对象的步骤。P1 的 revoke 与 cleanup 另查本集群七个保留角色名，包括 observe 兼容角色。任一存在、拒绝访问或错误不明确都停止。该检查不能枚举自定义名称的外部信任或跨集群使用者。即使检查通过，仍须独立证明 Provider 和托管资源专用，无法证明时保留。检查与云写入不是事务，窗口期间禁止并发操作。日志只保留组件名、是否存在和验收结果，不上传原始配置、JWT、临时凭据或调试输出。
