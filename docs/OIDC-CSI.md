# P2.8 · CSI 控制器与节点身份迁移

> [P2.10 维护与卸载](OIDC-LIFECYCLE.md)　先恢复旧认证，核对残留 Pod，再逐组撤信并验收。在线 99 检查工作负载，P1 退出不得用于共享 Provider。仅离线验证。

仅离线模拟通过，未发布镜像，未验证真实 STS、Pod 准入或卷操作。面向已登记、公有云、非 OLM 的 OpenShift 安装。先读 [Operator 源码契约](https://github.com/SammZhu/alibaba-cloud-csi-operator/blob/87c9f465594e6daa4aad4d65aff90a8addf05cfc/docs/OIDC.md)、[安全检查](PLATFORM-SECURITY.md)和 [P2 权限管理](OIDC-P2.md)。

## 实际凭据入口

原 08 默认保留。公有云 CSI 通常通过 ramToken v2 走实例角色，Apsara 可从 Secret 注入 AK/SK。操作员已有的 AK/SK、AssumeRole 和 CAPA 认证方式不变。CSI Operator 只协调 Kubernetes 对象。独立入口切换 csi-plugin 的凭据来源，不负责给历史 AK/SK 配置新增 AssumeRole 代理。现有 extraEnv、自定义私有云端点、OSS、未知插件版本均不进入该迁移。不能在旧版 Operator 或 CRD 上直接应用新字段。

参考[阿里云 RRSA 手工投射](https://help.aliyun.com/zh/landing-zone/solution-241)与上游 [v1.35.3 provider](https://github.com/kubernetes-sigs/alibaba-cloud-csi-driver/blob/v1.35.3/pkg/credentials/credential.go)。上游优先尝试 ACK 托管令牌，随后进入 credentials-go v1.4.10 默认链。Active 屏蔽托管令牌和配置文件路径，禁用 CLI 与实例角色凭据，拒绝 extraEnv。只把 audience 为 sts.aliyuncs.com 的一小时令牌挂至插件容器。SDK 用 STS_REGION 和 VPC_ENDPOINT_ENABLED 构造公网或 VPC 接入点，在使用凭据且剩余时间不超过 180 秒时重新读取投射文件。不要向镜像或准入 Webhook 注入密钥、其他凭据 URI 或环境变量。节点插件具有主机特权，SA 分离无法抵御节点失陷。限制 kube-system 中创建 Pod、签发令牌和修改驱动 CR 的权限。

## 四个独立的 kube-system 身份

按实际启用的后端成对选取组件。Role 名为 ocp-&lt;ClusterID&gt;-p2-&lt;组件&gt;。信任条件精确匹配 Provider、Issuer、aud 和对应 SA 的 sub。全部使用 sts:AssumeRole，禁止任意 Action、PassRole 和共享 SA。

| 组件及 SA | 候选授权边界 |
| --- | --- |
| csi-disk-controller | 按区域账号限制磁盘创建、删除、扩容、标签和实例挂卸。按 snapshots 显式增加普通快照和恢复。DescribeInstanceHistoryEvents 按 API 要求使用全部资源 |
| csi-disk-node | 只读查询磁盘和实例。OIDC 模式在 Disk 两端启用 DISK_AD_CONTROLLER，挂卸由控制器执行 |
| csi-nas-controller | 文件系统与挂载点的查询、创建、删除及标签。创建挂载点还要求与登记状态一致的精确 vSwitch ARN |
| csi-nas-node | 仅 DescribeFileSystems。禁止修改文件系统、挂载点和磁盘 |

按 [ECS 授权表](https://help.aliyun.com/zh/ecs/developer-reference/api-ecs-2014-05-26-ram)、[NAS 授权表](https://help.aliyun.com/zh/nas/developer-reference/api-nas-2017-06-26-ram)及 [上游策略](https://github.com/kubernetes-sigs/alibaba-cloud-csi-driver/tree/v1.35.3/docs/ram-policies)收敛。**风险边界**　控制器可操作该账号地域内匹配类型的其他资源，包括删除。策略尚无按 PVC 或集群标签隔离的保证。仅在隔离测试账号评审，禁止直接用于共享生产账号。未覆盖快照组、特殊实例、配额、AccessPoint 或额外 NAS 功能。现有节点实例角色的授权不会自动撤销。

## 离线验证

在仓库根目录执行，使用带 ansible-core 2.18 的 Python。示例两文件按顺序加载，第二份完整替换 p2_components。plan 不访问集群和云。权限计划含角色与主体，按内部资料保管。

```sh
python3 -B ansible/tests/p2/test_csi.py
cd ansible
ansible-playbook -i inventory.yml playbooks/identity-oidc-components.yml -e @oidc-p2.example.yml -e @oidc-csi.example.yml
ansible-playbook -i inventory.yml playbooks/identity-oidc-csi.yml -e @oidc-p2.example.yml -e @oidc-csi.example.yml
```

## 现场操作顺序（待独立批准）

1. 先验证现有卷可用、原凭据回退能力、健康基线、备份和维护窗口。冻结原 08、后端开关、GitOps 和凭据轮换。需另行构建、扫描并部署已审核的候选 Operator 与配套 CRD，保证 v1.35.3 插件摘要可拉取。这里的部署入口只对已升级的 Operator 下发驱动身份并监督调谐，不负责发布或升级 Operator。
2. 在受保护的 INPUT 文件合并真实的 P2 和 CSI 输入。核对已登记的 ClusterID、账号、Issuer、公钥、CA、oidc_kubeconfig、oidc_profile、region、p2_region、STS 地域和端点。仅选择已启用后端，快照开关匹配 CR，vswitch_id 匹配 mirror_private_vsw_1。输入真实 csi_oidc_operator_digest 和 csi_oidc_plugin_digest。不要写入任何密钥和令牌。
3. 每个写步骤独立使用批准文件。CSI 文件含 csi_identity_reviewed 为 true 和 csi_identity_confirm，值为 操作/账号/ClusterID/Operator摘要/插件摘要。摘要包含 sha256 前缀。RAM 文件按 [P2 指南](OIDC-P2.md) 设置 p2_confirm，值为 操作/账号/ClusterID/按字典序逗号连接的组件名。授权使用 p2_reviewed，撤销使用 p2_consumers_stopped。禁止提前确认消费者已停止。

以下各步从 ansible 目录逐项执行，检查结果后才可继续。确认文件只存相应步骤的批准字段。

```sh
INPUT=/secure/csi-input.yml
ansible-playbook -i inventory.yml playbooks/identity-oidc-csi.yml -e @"$INPUT" -e csi_identity_action=prepare -e @/secure/csi-prepare.yml
ansible-playbook -i inventory.yml playbooks/identity-oidc-components.yml -e @"$INPUT" -e p2_action=apply -e @/secure/ram-apply.yml
ansible-playbook -i inventory.yml playbooks/identity-oidc-csi.yml -e @"$INPUT" -e csi_identity_action=preflight
ansible-playbook -i inventory.yml playbooks/identity-oidc-csi.yml -e @"$INPUT" -e csi_identity_action=apply -e @/secure/csi-apply.yml
```

prepare 创建受 CR 控制的 SA，保留旧凭据。RAM apply 读取归属并核对现有授权。preflight 和 apply 复查安装登记、OLM 与 RBAC、当前 Operator 摘要、Provider、JWKS、精确信任和策略。切换用 UID 和 resourceVersion 保护的 JSON Patch，只改 spec.auth.oidc。等待指定 generation 就绪并校验 Deployment、DaemonSet 模板。重复执行相同目标不会再次改写 CR。现场仍须核对实际 Pod、滚动完成、拒绝跨身份请求、卷创建、挂卸、扩容、快照恢复、删除及跨刷新周期持续 I/O。不得打印原始环境、JWT、临时凭据或包含响应体的 SDK 错误。

## 回滚与撤信

失败即停止，写入后的失败需要显式回滚。若所有权、摘要或配置漂移，先核对现场，禁止强制覆盖。用原 INPUT 执行以下第一条，确认旧身份、所有 Pod 和已有卷恢复，且无其他消费者后才批准第二条。回滚不依赖 RAM 或 STS 可用性。

```sh
INPUT=/secure/csi-input.yml
ansible-playbook -i inventory.yml playbooks/identity-oidc-csi.yml -e @"$INPUT" -e csi_identity_action=rollback -e @/secure/csi-rollback.yml
ansible-playbook -i inventory.yml playbooks/identity-oidc-components.yml -e @"$INPUT" -e p2_action=revoke -e @/secure/ram-revoke.yml
ansible-playbook -i inventory.yml playbooks/identity-oidc-components.yml -e @"$INPUT" -e p2_action=verify_exit
```

回滚恢复原模板并撤去新 SA 的绑定。专用 SA 保留至驱动 CR 正常卸载。撤销专用 RAM 角色和策略后复核，无需删除共享 Provider、修改 Issuer 或删除存储资源。已发放的会话需考虑剩余寿命。
