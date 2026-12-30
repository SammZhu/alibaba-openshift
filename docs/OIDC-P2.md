# P2 · 多组件 RAM 身份与 CAPA 接入准备

> [P3.1 隔离实机验收方案及预检](OIDC-P3.md)　默认仅离线规划。初始环境和镜像分开核验，尚未实机验收。

> [P2.10 维护与卸载](OIDC-LIFECYCLE.md)　先恢复旧认证，核对残留 Pod，再逐组撤信并验收。在线 99 检查工作负载，P1 退出不得用于共享 Provider。仅离线验证。

> [P2.9 CCM 身份迁移](OIDC-CCM.md)　公有云已安装集群可离线规划节点、路由及负载均衡权限。默认仅节点查询，候选镜像未发布。切换包含停机窗口，原安装认证保持不变。

> [P2.8 CSI 身份迁移](OIDC-CSI.md)　Disk 与 NAS 的控制器和节点分别绑定角色。默认认证不变。候选 Operator 和新 CRD 尚未发布，仅离线验证。切换后须先回滚再运行原 08 或变更后端。

> [P2.7 Worker 身份指南](OIDC-WORKERS.md)　原 AK/SK 和 AssumeRole 命令保持默认。08 切换 OIDC 后，09、12 须带审批文件及 `-e capa_worker_identity=oidc`。此时 09 只读，11 停用，12 仅维护已登记的基础设施。仅离线验证。


独立分支基于 P1 提交 `4ccb6bc`。仅在本地模拟验证，未部署新资源。P1 实验已退出，先前的 Provider、OSS 公钥和 Issuer 均不能当成当前可用输入。组件身份入口不会部署控制器。默认 08、site 和 99 不自动切换身份。另见 [08 独立切换与回滚](OIDC-CAPA-08.md) 和[开发项清单](OIDC-ROADMAP.md)。

## 离线计划

从仓库根目录进入 ansible。使用 ansible-core 2.18。默认 plan 不调用 oc、aliyun、curl 或 openssl。输出是包含账号、角色和主体的审阅材料，只在受控环境保留。

```bash
cd ansible
ansible-playbook -i inventory.yml playbooks/identity-oidc-components.yml -e @oidc-p2.example.yml
```

复制示例到已忽略的 oidc-p2.yml，替换所有占位符。每次传入完整的已审核组件集合，不要叠加多份同名字典。示例中 CCM、CSI 的命名空间与 SA 是虚构值。可只保留 capa。下面是单组件 Worker 离线输入示例，替换文件中的整个 p2_components 后重新运行 plan。保留原示例的其他顶层键。

```yaml
p2_components:
  capa:
    namespace: capa-system
    service_account: capa-controller-manager
    profile: worker-v2
    cluster_uid: "22222222-2222-2222-2222-222222222222"
    vpc_id: vpc-reviewed123
    machine_namespace: capa-workers
    instance_types: [ecs.g7.large]
    # post_boot_metadata: true
    # worker_role: dedicated-node
    # worker_role_id: "1234567890123456789"
```

oidc_cluster_id 是管理集群的 OpenShift UUID，cluster_uid 是目标 AlibabaCloudCluster.metadata.uid，禁止混用。p2_region 是 ECS 区域，oidc_sts_region 控制独立 STS 端点，IMS 固定杭州公网。一个管理集群的这套 CAPA 角色只覆盖一个目标基础设施集群。多集群管理、专有云、离线云和安装侧凭据均不在本阶段范围。

## 授权边界

每组件一个 ocp-UUID-p2-COMPONENT 角色和同名加 -access 的 Custom 策略。信任只允许指定 Provider 的 sts:AssumeRole，并用 StringEquals 精确约束 iss、aud=sts.aliyuncs.com、sub=system:serviceaccount:命名空间:服务账号。拒绝默认 SA、重复主体、P1 探针命名空间及未声明的权限选项。所有角色均独立于 P1 的零权限验证角色。

| 组件与档位 | 授权 | 限制 |
|---|---|---|
| CAPA、CCM observe | ecs:DescribeInstances | 指定区域和账号的实例，可能看到该范围其他实例 |
| CSI observe | ecs:DescribeDisks | 指定区域和账号的磁盘，不允许创建或挂载 |
| CAPA worker | 保留原策略及可选 worker_role | 兼容旧输入，按原 UID 单标签管理，含元数据修改。原创建条件使用裸 VPC ID，可能导致拒绝，不建议新部署使用 |
| CAPA worker-v2 | 观察权限、规格查询、RunInstances、StopInstance、DeleteInstance | 创建限定专用 VPC ARN、按量计费、规格列表和两个请求标签。停机和删除限定本账号本区域实例及两个资源标签 |
| worker-v2 可选项 | post_boot_metadata 增加 ModifyInstanceMetadataOptions，worker_role 与 worker_role_id 成对开启 ram:PassRole | 两项默认关闭，分别审查 |

### P2.2 源码与授权核对

- [CAPA 创建请求](https://github.com/SammZhu/openshift-capi-alicloud/blob/v0.1.26/pkg/client/capi.go#L560-L685)传递交换机、规格、镜像、标签和可选 RamRoleName，省略计费类型。按 [RunInstances](https://help.aliyun.com/zh/ecs/developer-reference/api-ecs-2014-05-26-runinstances) 默认 PostPaid 建模。[ECS 授权表](https://www.alibabacloud.com/help/en/ecs/developer-reference/api-ecs-2014-05-26-ram/)对创建列出资源 *。新版用 vpc:VPC 完整 ARN 绑定地域、账号和 VPC，另限 ecs:InstanceChargeType 和 ecs:InstanceType（1 至 16 个精确规格）。不依赖 acs:Region。未限制台数、镜像、交换机或磁盘成本。
- [控制器](https://github.com/SammZhu/openshift-capi-alicloud/blob/v0.1.26/internal/controller/alibabacloudmachine_controller.go#L565-L590)传入基础设施 UID 和机器命名空间。machine_namespace 填同一命名空间中的 AlibabaCloudCluster 和 AlibabaCloudMachine 所在位置，按实际 smoke 输入核对，不照抄控制器命名空间。对 k8s.io/cluster-api-cluster-uid、k8s.io/cluster-api-namespace，创建使用 acs:RequestTag，既有实例使用 acs:ResourceTag。参考[标签授权](https://help.aliyun.com/zh/resource-management/tag/use-cases/use-tags-to-control-access-to-ecs-resources-1)及[创建请求标签示例](https://help.aliyun.com/zh/ram/developer-reference/aliyunservicerolepolicyforsasagentless)。机器 UID 随对象变化，未逐台绑定。能改标签的主体可改变匹配范围，应单独管控。缺标签的旧实例可能无法回收。
- 仅在[启动后设置](https://github.com/SammZhu/openshift-capi-alicloud/blob/v0.1.26/internal/controller/alibabacloudmachine_controller.go#L438-L462) spec.metadataOptions.httpTokensAfterBoot 时开启 post_boot_metadata。保留[规格查询](https://github.com/SammZhu/openshift-capi-alicloud/blob/v0.1.26/pkg/client/capi.go#L409-L426)，[该 API](https://help.aliyun.com/zh/ecs/developer-reference/api-ecs-2014-05-26-describeinstancetypes) 未披露独立授权细节，资源 * 待验证。默认未授予磁盘和网卡查询补标、TagResources、镜像导入或 Ignition OSS 权限。子资源补标可能失败。
- 未传 spec.ramRoleName 时省略两个角色字段。否则按实际模板（含 smoke_ram_role）核对小写节点角色名和独立取得的字符串 RoleId。参照[阿里云策略示例](https://help.aliyun.com/zh/ram/developer-reference/aliyunemrrolepolicy)，PassRole 只指向同账号单个节点角色 ARN，要求 acs:Service 云服务为 ecs.aliyuncs.com。没有额外授予 [AttachInstanceRamRole](https://help.aliyun.com/zh/ecs/user-guide/attach-an-instance-ram-role-to-an-ecs-instance)。apply 写前由操作员 GetRole 检查 ARN、RoleId 和仅信任 ECS 的单条声明。RoleId 仅在预检比对，运行时仍按 ARN 授权。必须另审节点角色权限、信任附加条件和同名重建风险。
- 离线测试只核对策略结构。后续独立授权窗口应逐项验证正确创建、错误 VPC、规格、计费或任一标签、错误角色和服务、无标签停删拒绝，并确认条件上下文及附加动作。拒绝时保留条件并调查。

### 兼容与迁移

三个自研工程升级时均需保持已有入口、默认行为和旧输入可用。AEVP 保留云端只读发现的 RAM AK/SK 与外部 STS 双认证。CAPA 原有凭据和新增 OIDC 工作负载身份应独立选择、按能力校验、分别审批及回归，不得静默回退。只读发现授权不等于安装授权，尚未接入的模式不开放。

原 worker 继续接受 cluster_uid、vpc_id 和可选 worker_role，沿用全集群 UID 查询和原策略，未增加 RoleId 依赖。新字段只允许 worker-v2，缺项不降级。两版共享名称，不能同时部署。切换前按下文用原输入停用、撤销并核对残留，再审阅新版计划。回退同理。不得对运行中的控制器直接替换策略。observe、08 和原 Secret 流程保持不变。

## P2.4 可选 Ignition OSS

只在上面 worker-v2 示例的 capa 下追加这段配置。所有值为离线样例。默认输入、旧 worker、CCM 和 CSI 不增加 OSS 权限。启用、修改或停用前，按上文迁移流程处理已有角色。

```yaml
    ignition_oss:
      cluster_name: demo
      bucket: ocp-ignition-22222222-2222-2222-2222-222222222222
```

仍使用原 plan 入口。Bucket 必须是 ocp-ignition- 加目标 AlibabaCloudCluster.metadata.uid。cluster_name 使用该对象的 metadata.name，当前限定单个 DNS 标签。apply 还核对同一对象的 UID、名字、命名空间、VPC 和区域。按 [OSS 授权语法](https://help.aliyun.com/zh/oss/user-guide/authorization-syntax-and-elements)，仅向 CAPA 追加 oss:PutObject、oss:GetObject、oss:DeleteObject，资源限定本账号、该 Bucket 及 capi-ignition/demo/capa-workers/*.ign。运行角色没有 Bucket 管理、枚举或生命周期权限。

**只使用事先准备的专用私有 Bucket**。禁止复用公开的 OIDC 元数据 Bucket。操作员另需读取 Bucket 信息、版本、策略和生命周期，并在首次创建规则时有 PutBucketLifecycle 权限。要求同账号、p2_region、private、阻止公共访问、未开启过版本控制且无 Bucket Policy。audit 显示规则是否存在，不写入。apply 需要在下文原有所有确认之外追加以下参数，示例仅适用于本页虚构输入。

```text
-e p2_expire_confirm=ocp-ignition-22222222-2222-2222-2222-222222222222/capi-ignition/demo/capa-workers/
```

确认前应核对前缀内所有对象均可自动过期，**包括已存在的对象和非 .ign 文件**。[put-bucket-lifecycle](https://help.aliyun.com/zh/oss/developer-reference/put-bucket-lifecycle) 会整体覆盖规则集。操作窗口必须独占，禁止并发修改。只有明确缺失生命周期时才创建前缀规则，按最后修改时间设置 1 天过期，实际清除是异步的。相同规则复用，额外规则、漂移、拒绝访问或无法解析均停止。挂接 RAM 权限前回读确认。后续 RAM 步骤失败不会撤销已创建规则。revoke 独立撤信，不依赖 OSS 可达，不删 Bucket、对象或规则，便于回收孤立数据。退出后核实对象过期再单独处置 Bucket。

[P2.4 CAPA 源码配置](https://github.com/SammZhu/openshift-capi-alicloud/blob/57cc35fe10e1982f7b528547320d232883c7e8d4/docs/OIDC.md)需要将计划中的 CAPA_IGNITION_BUCKET、CAPA_IGNITION_REGION、CAPA_IGNITION_PREFIX 交给 manager，同时配置 spec.ignitionStorage.ossBucket。保留默认内网 HTTPS 端点，确认控制器及节点均能访问。建议 expirySeconds 为 1800，STS 会话为 3600 秒，预留 300 秒。新凭据也不足时拒绝签名。严禁记录 URL、令牌和 UserData。[08 独立入口](OIDC-CAPA-08.md) 可注入这些环境变量。

## CAPA 实际接入边界

以 [v0.1.26 部署清单](https://github.com/SammZhu/openshift-capi-alicloud/blob/v0.1.26/config/manager/deployment.yaml)、[客户端实现](https://github.com/SammZhu/openshift-capi-alicloud/blob/v0.1.26/pkg/client/capi.go)、[机器标签](https://github.com/SammZhu/openshift-capi-alicloud/blob/v0.1.26/internal/controller/alibabacloudmachine_controller.go)和 [RAM 指南](https://github.com/SammZhu/openshift-capi-alicloud/blob/v0.1.26/docs/RAM-POLICY.md)为依据。已发布的 v0.1.26 部署仍要求 alibaba-creds，该版本的 Go 客户端没有接入 OIDC。不可直接删除 Secret 或将新角色 ARN 混入旧的 AK AssumeRole 配置。

plan 给出独立的 Role ARN、Provider ARN、ALIBABA_CLOUD_OIDC_TOKEN_FILE、投射受众、SA 和 STS Endpoint。独立的 openshift-capi-alicloud 源码分支已增加可刷新凭据提供器，仍需用审核过的新镜像按计划挂载只读投射令牌，保留 Kubernetes API 认证。08 仅在显式选择独立入口时替换控制器的 Secret 引用。验收包含 09、11、12 的 Worker 创建、加入、扩缩和回收，跨会话续期、错误 SA、错误 VPC 和不同 UID 的拒绝。不要将此计划作为实际 Deployment 覆盖文件。

## 后续授权窗口

以下是待实机验证的独立入口。当前仅执行上面的 plan 和下面的模拟测试。云操作前须先准备可信身份、已生效的 P1 兼容 Issuer 和同名 Provider。使用已有受保护的管理员 kubeconfig、命名 CLI Profile、原始 CA 指纹及独立操作权限。操作身份需能查询账号、Provider、Role、GetPolicy 及 ListPoliciesForRole，写操作另需对应的创建、挂接、解绑和删除权限。运行角色不需要这些管理权限。

在 ansible 目录的 Bash 会话配置，ACCOUNT、CLUSTER_ID 和 COMPONENTS 须独立核对。COMPONENTS 是按字母排序并用半角逗号分隔的选择集，如 capa 或 capa,ccm,csi。确认值只绑定选择集，不绑定策略哈希，审核后要冻结输入和提交，禁止并发写入。

```bash
P2=(ansible-playbook -i inventory.yml playbooks/identity-oidc-components.yml -e @oidc-p2.yml)
"${P2[@]}" -e p2_action=plan
"${P2[@]}" -e p2_action=audit
```

audit 查询操作账号、完整角色信任、策略文档与挂接计数。缺失显示 false，不能仅据 changed=0 判断已就绪。apply 另核对集群 UUID、Discovery、JWKS、CA、Provider、SA，worker-v2 额外限制查询命名空间，两版 Worker 均核对 AlibabaCloudCluster UID、VPC 和区域。所有选中项通过盘点后，逐个创建缺失策略和角色，最后挂接。只允许精确匹配的 v1 自定义策略，任何漂移、额外策略或共享引用均停止。每步写入后回读，出现延迟或失败时先 audit 再重跑，无跨资源事务。

```bash
"${P2[@]}" -e p2_action=apply -e p2_reviewed=true \
  -e "p2_confirm=apply/${ACCOUNT:?}/${CLUSTER_ID:?}/${COMPONENTS:?}"
```

## 退出与变更

从输入中移除组件不会自动删除角色。修改权限或主体前保留原输入，先清理依赖、停止组件和签发来源，确认无其他消费者。用原配置定向 revoke，逐项解绑、删除角色和策略，再按新计划重建。禁止对在线组件直接执行。revoke 需要可访问的集群核对实际消费者，不依赖 Provider 可用，不修改共享资源。先用 inventory 检查，再按组件组退出。

```bash
"${P2[@]}" -e p2_action=revoke -e p2_consumers_stopped=true \
  -e "p2_confirm=revoke/${ACCOUNT:?}/${CLUSTER_ID:?}/${COMPONENTS:?}"
"${P2[@]}" -e p2_action=verify_exit
```

复跑应 changed=0，三个标记均为 false。核对原完整清单与共享依赖，确认旧会话过期。只有全部消费者退出，才能按 [P1.9](OIDC-EXIT.md) 处理实验 Provider、Issuer 和托管。不得将实验退出脚本直接用于生产共享身份。

## 本地回归

仓库根目录运行，使用含 ansible-core 2.18 的同一 Python 环境。测试替换所有云和集群命令，不读取真实凭据。

```bash
python3 -B ansible/tests/p2/test_catalog.py
env -i PATH="$PATH" HOME="$(mktemp -d)" ANSIBLE_PIPELINING=True ansible-playbook -i localhost, ansible/tests/p2.yml
```

已与 b1e7caa 直接对比，默认 observe、原 worker 带及不带 worker_role 的完整计划分别一致。11 项策略单测通过。Ansible 模拟使用 CAPA worker、CCM observe 和 CSI observe，29 个场景全部通过。创建与挂接 changed=9，复跑 0，撤销 changed=9，复跑 0，最终无模拟 RAM 残留。覆盖两版 Worker 的创建、复跑、审计、撤销及跨版本漂移拒绝，覆盖节点角色同名重建、账号和 VPC 错误、读取拒绝、共享引用、列表截断、主体漂移及未确认停用时阻止撤销。可选 OSS 覆盖缺失审计、拒绝公共桶和外来规则、读取失败、缺少确认、首次创建与复跑、撤信保留生命周期。另以全 observe 输入验证默认计划 changed=0。模拟器只验证 CLI 契约与控制流程，不能代替真实 RAM 授权判定。

参考 [RAM GetPolicy 返回结构](https://help.aliyun.com/en/ram/developer-reference/api-ram-2015-05-01-getpolicy)及[资源标签与请求标签授权](https://help.aliyun.com/zh/resource-management/tag/use-cases/use-tags-to-control-access-to-ecs-resources-1)。尤其需要在独占账号验证 RunInstances 的条件组合和可选 PassRole 限制。若服务端不支持，保留拒绝并修订模板，不用全权限策略代替。
