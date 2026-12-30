# P2.9 · 公有云 CCM 身份迁移

> [P2.10 维护与卸载](OIDC-LIFECYCLE.md)　先恢复旧认证，核对残留 Pod，再逐组撤信并验收。在线 99 检查工作负载，P1 退出不得用于共享 Provider。仅离线验证。

仅离线验证。原安装和 Apsara 保持原逻辑。没有发布镜像，没有执行云上授权或部署。旧 P1 实验已退出。使用独立受控测试账号重新准备 Issuer、Provider、公钥和集群后才能演练。禁止将示例当实机输入。

## 从安装入口追到签名

[安装模板](../custom_manifests/01-alibaba-ccm.yaml.j2) 的公有云版本使用 v2.14.0 摘要和实例角色。08d 的 Apsara 构建固定在 2d9b5dc04，不能从主线 RRSA 支持推断当前二进制支持 OIDC。候选基于该提交，保留已有补丁。参见 [ClientMgr](https://github.com/SammZhu/cloud-provider-alibaba-cloud/blob/a1843192b/pkg/provider/alibaba/base/clientMgr.go) 和 [OIDC provider](https://github.com/SammZhu/cloud-provider-alibaba-cloud/blob/a1843192b/pkg/provider/alibaba/base/oidc.go)。

未选择 OIDC 时保留 Addon、带 UID 的 ServiceToken 角色路径、AK/SK 和实例角色。安装端原 AssumeRole 仍用于操作身份。迁移入口只接受现有公有云标准模板，不代管带静态 Secret 的自定义部署。OIDC 模式启动时先请求 AssumeRoleWithOIDC，旧 SDK 与 OpenAPI 客户端共享同步缓存，临近过期时按需重读投射文件。配置残缺、混用密钥或交换失败均停止该凭据路径。资源元数据读取仍可能发生。禁止记录原始请求、JWT、STS 响应或启用 SDK 调试日志。

## 离线复核

从安装仓库根目录使用 ansible-core 2.18。第二份文件完整替换组件字典。策略计划含标识符，只能在受控环境审阅。

```bash
python3 -B ansible/tests/p2/test_ccm.py
cd ansible
ansible-playbook -i inventory.yml playbooks/identity-oidc-components.yml -e @oidc-p2.example.yml -e @oidc-ccm.example.yml
ansible-playbook -i inventory.yml playbooks/identity-oidc-ccm.yml -e @oidc-p2.example.yml -e @oidc-ccm.example.yml
```

在 CCM 源码仓库根目录单独运行 [Ansible 并发刷新测试及编译](https://github.com/SammZhu/cloud-provider-alibaba-cloud/blob/a1843192b/docs/OIDC-OPENSHIFT.md)。安装模拟从真实 Jinja 模板生成 Deployment，用本地替身验证创建、挂接、预检、阶段顺序、节点漂移恢复、重复操作及撤销。路由和负载均衡覆盖策略与模板分支，未演练真实云 API。

## 权限审查

单进程、单 ServiceAccount 共用一个角色。信任条件固定为本集群 Provider、精确 iss、aud 为 sts.aliyuncs.com、sub 为 system:serviceaccount:alibaba-cloud-controller-manager:cloud-controller-manager，Action 为 sts:AssumeRole。参考 [RRSA](https://help.aliyun.com/zh/landing-zone/solution-241)。[策略生成器](../ansible/playbooks/filter_plugins/p2_identity.py) 只接受 ccm-v1 的预设功能。原 observe 仍可单独使用，同名角色漂移会拒绝覆盖。

| 选择 | 启用的控制器与授权边界 |
|---|---|
| 默认 | node 只读 ecs:DescribeInstances，跳过修改 ENI 源宿检查。预先确保网络满足要求。仅普通 ECS，最多 100 个 Ready 节点。查不到实例且 Ready 为 Unknown 时源码可能删除 Kubernetes Node |
| route_table_ids | 已配置云路由的单 IPv4 网络才能追加 route。要求原命令已有相同 cluster-cidr、cloud.conf 的 routeTableIDs 按序一致。最多 8 张指定表，允许查询及单条、批量增删。拒绝 OVN 和 OpenShiftSDN。原安装不启用 |
| load_balancers | 空列表关闭两个 Service 控制器。有现存 LoadBalancer 时必须选择对应类型。clb 启用 service，nlb 启用 nlb，组合按 clb、nlb 排列。另需 vswitch_ids 包含默认交换机，最多 8 个。按需追加 VPC、ENI 查询和对应实例、监听、后端组、标签操作 |

核对 [VPC 授权](https://help.aliyun.com/zh/vpc/developer-reference/api-vpc-2016-04-28-ram)、[批量创建](https://help.aliyun.com/zh/vpc/developer-reference/api-vpc-2016-04-28-createrouteentries)、[批量删除](https://help.aliyun.com/zh/vpc/developer-reference/api-vpc-2016-04-28-deleterouteentries)、[CLB](https://help.aliyun.com/zh/slb/classic-load-balancer/developer-reference/api-slb-2014-05-15-ram) 和 [NLB](https://help.aliyun.com/zh/slb/network-load-balancer/developer-reference/api-nlb-2022-04-30-ram)。仅基础场景。排除证书、私有 DNS、安全组管理、扩缩容、PassRole 及任意自定义授权。部分查询使用全资源，负载均衡写权限可能覆盖同账号同地域其他集群，交换机列表不能隔离所有写入。仅限隔离环境。人工审查所有 Service 注解和准入策略，禁止复用外部实例或启用未审核功能。未选择的控制器不会处理后续新增 Service。

## 待批准的实机流程

继续使用 ansible 目录及 Bash。沿用 [P2 管理指南](OIDC-P2.md) 的本地 oidc-p2.yml，仅保留 ccm-v1 组件并合入候选镜像。核对登记状态、cluster_name、base_domain、版本、区域、VPC、原始镜像及回滚拉取能力。另行构建、扫描和核实来源后填写 quay.io/samzhu/cloud-provider-alibaba-cloud 的不可变摘要。入口校验格式和变更绑定，不能证明镜像来源。操作 Profile 还需查询 ECS 实例及所选交换机和路由表。冻结变更，独立核对 ACCOUNT、CLUSTER_ID。

```bash
RAM=(ansible-playbook -i inventory.yml playbooks/identity-oidc-components.yml -e @oidc-p2.yml)
CCM=(ansible-playbook -i inventory.yml playbooks/identity-oidc-ccm.yml -e @oidc-p2.yml)
"${RAM[@]}" -e p2_action=plan
"${CCM[@]}" -e ccm_identity_action=plan
"${RAM[@]}" -e p2_action=audit
"${RAM[@]}" -e p2_action=apply -e p2_reviewed=true -e "p2_confirm=apply/${ACCOUNT:?}/${CLUSTER_ID:?}/ccm"
"${CCM[@]}" -e ccm_identity_action=preflight
```

将审核过的 CCM plan 输出 approval 值赋给 APPROVAL。预检比对集群、IAM、节点、网络及部署。stage 会停止全部 CCM 副本，期间节点及负载均衡协调中断。在维护窗口单独执行并复核零副本和投射配置。

```bash
"${CCM[@]}" -e ccm_identity_action=stage -e ccm_identity_reviewed=true -e "ccm_identity_confirm=stage/${APPROVAL:?}"
```

另行批准恢复原副本数。重复执行当前阶段应无变更。

```bash
"${CCM[@]}" -e ccm_identity_action=activate -e ccm_identity_reviewed=true -e "ccm_identity_confirm=activate/${APPROVAL:?}"
```

确认领导选举、节点地址与污点、刷新跨过期及拒绝越权。按选项检查专用测试路由和 Service 创建、后端变化和回收。Deployment 可用不能证明 RAM 权限足够。变更后检查失败时仅在原指纹和目标状态匹配时自动恢复，进程中断、漂移或 API 不可用须人工核实。恢复不会撤销已发生的云写入。

## 退出

先处理专用测试资源，核实旧身份仍可用。保留同一份输入。rollback 不依赖 RAM 查询，恢复原镜像、命令、环境、挂载和副本数。确认旧控制器健康及所有 OIDC 消费者停止后再撤信。08e 拒绝覆盖切换中的部署。99 不代办退出，勿删除共享 Provider。

```bash
"${CCM[@]}" -e ccm_identity_action=rollback -e ccm_identity_reviewed=true -e "ccm_identity_confirm=rollback/${APPROVAL:?}"
```

```bash
"${RAM[@]}" -e p2_action=revoke -e p2_consumers_stopped=true -e "p2_confirm=revoke/${ACCOUNT:?}/${CLUSTER_ID:?}/ccm"
"${RAM[@]}" -e p2_action=verify_exit
```

复核角色、策略及挂接均不存在。等待已签发会话到期。
