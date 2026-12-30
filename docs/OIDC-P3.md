# P3.1 · 隔离实机验收方案及预检

本阶段只交付方案、只读入口和离线模拟。尚未发布镜像、准备云资源或完成任何实机验收。P1 已退出的实验资源不能复用。先确定撤信责任人、恢复责任人、预算和结束时间，再申请环境。下文的时间和容量是演练建议，按实际配额、费用审批与会话寿命调整。

## 选择环境

推荐独立阿里云测试账号，业务区域 cn-wulanchabu，IMS 在杭州，STS 显式指定 sts.cn-wulanchabu.aliyuncs.com。沿用 P1 的杭州 OSS 托管方式。已有 RHDP CNV 可演练投射和信任，但无法覆盖这里要求的 ECS providerID、VPC、云盘和负载均衡。不要接入生产集群或仅用命名空间隔离。

| 提前准备 | 初始状态与核对人 |
|---|---|
| 账号和成本 | 账号负责人确认无生产资产、余额及预算告警。为 ECS、磁盘、快照、NAS、LB、流量和 OSS 逐项留配额并指定清理人。预检不会创建告警、读取余额或自动续期 |
| 集群 | 原安装流程完成并登记归属的公有云 split 集群，linux/amd64，按 [版本门槛](../ansible/tasks/olm_floor.yml) 使用 4.20.50 或更高的受支持 4.20 补丁。建议三控制平面、至少两台已有 Worker，另留两台按量 Worker 容量。全体 Ready，数量不超过 100 |
| 网络及计算 | 独占 VPC、私网交换机、可用区、安全组、已审核 RHCOS 镜像、引导网络、DNS、NTP、镜像源和出站 HTTPS。核对 ECS 可选规格、可用 IP、系统盘、地域库存和 CAPI 基础设施 UID。默认 OVN 禁用云路由 |
| 原控制器 | 普通 08 安装、非 OLM CSI、已有 AlibabaCloudCluster、Disk 与 NAS 和快照能力、原 CCM。保存 state.yml、原镜像、Secret 修订及旧身份可用性证明。原 AK/SK 或 AssumeRole 配置不变。未使用 P2 的默认安装不需执行本流程 |
| 身份与公钥 | 已单独完成 [P1 托管](OIDC-OSS.md)、[RAM 准备](OIDC-RAM.md) 与 [Issuer 验收](OIDC-ISSUER.md)。同一 UUID、HTTPS 域名、CA、Discovery 与 JWKS。保留原始 P1 恢复 JSON。只公开发现文档与公钥。不要提前创建 P2 角色或执行 CSI prepare |
| 恢复材料 | 平台负责人独立保存可恢复的控制面备份、时间戳及演练证据。P1 JSON 只恢复 Issuer 字段，不能恢复 etcd。备份及原认证需人工确认。冻结 GitOps、自动扩缩和凭据轮换 |
| 后续专项 | 存储组准备专用测试 StorageClass、快照类、NAS 网络和测试数据。CCM 组准备独立交换机及 LB 配额。仅另行批准的已有路由集群可测指定表。可选 Ignition 使用另一只私有 Bucket，按照 [P2 规则](OIDC-P2.md) 审核生命周期，不能与 IdP 共桶 |
| 操作机 | 例如 Srv-Down 的独立环境。准备 ansible-core 2.18、oc、aliyun、curl、openssl、读镜像用的 skopeo、受保护 CLI Profile、安装路由及独立绝对路径 kubeconfig。需能从操作机和集群分别访问相关端点 |

## 权限分工

**P3.1 操作身份**使用已有命名 Profile。调用 STS GetCallerIdentity 核对账号，读取 [ram:GetOIDCProvider](https://help.aliyun.com/zh/ram/developer-reference/api-ims-2019-08-15-getoidcprovider)、ram:GetRole、ram:GetPolicy、ecs:DescribeInstances、vpc:DescribeVSwitchAttributes。选用指定路由表时还需 vpc:DescribeRouteTableList。限定为测试账号的 Provider、保留角色及策略、可选节点角色和指定网络资源，按服务支持的粒度授权。必须能区分不存在与无权查询。无需 RAM、ECS、VPC、OSS 或集群写权限。

OpenShift 需 get ClusterVersion、Authentication、CSI CR、指定 SA 和 CCM ConfigMap，读取 /readyz、OIDC Discovery、JWKS，查询六个 ClusterOperator，列出节点、全命名空间 Service、Deployment、DaemonSet、Pod 及目标命名空间 AlibabaCloudCluster。访问工作负载清单可能触及敏感字段，使用受控操作机，禁止保存原始输出。预检不读取 Secret 内容或申请令牌。

**后续授权管理员**另行审批。按 [组件身份指南](OIDC-P2.md) 对六组精确名称授予 ram:GetRole、ram:GetPolicy、ram:ListPoliciesForRole、ram:CreateRole、ram:CreatePolicy、ram:AttachPolicyToRole、ram:DetachPolicyFromRole、ram:DeleteRole、ram:DeletePolicy。P1 的 Provider 创建、托管写入与 Issuer 变更使用单独窗口及审批。不要向组件授予这些管理权限。

**运行身份**由 P2 目录生成，信任只允许指定 Provider、iss、aud 和精确 SA 主体，Action 为 sts:AssumeRole。CAPA 用 worker-v2，约束 VPC、按量、规格及两个所有权标签，确有节点角色需求才加限定的 PassRole。CSI Disk 与 NAS 各分控制器和节点角色，快照按开关授权。CCM 一个角色默认仅查节点，按批准范围增加 CLB、NLB 或路由。部分动作覆盖同账号同地域资源，因此要求隔离账号。详见 [策略源码](../ansible/playbooks/filter_plugins/p2_identity.py)。

## 四个候选引用与恢复镜像

| 引用 | 来源及交付要求 |
|---|---|
| quay.io/samzhu/openshift-capi-alicloud | [CAPA 候选](OIDC-CANDIDATE.md)，交付本地 image/、candidate.json、独立审核的源码提交、证据 SHA256 和 manifest 摘要 |
| quay.io/samzhu/alibaba-cloud-csi-operator | [CSI 适配](OIDC-CSI.md)，审核 87c9f465 的能力及对应 CRD。升级 Operator 和 CRD 是预检后的单独审批步骤 |
| registry.cn-hangzhou.aliyuncs.com/acs/csi-plugin | 原 v1.35.3 兼容驱动的实测摘要，核对 OIDC 凭据链和节点插件。不能只换 Operator |
| quay.io/samzhu/cloud-provider-alibaba-cloud | [CCM 候选](OIDC-CCM.md)，以 a1843192b 的双 SDK 适配为审核起点，不能用原发行镜像替代 |

每个引用使用 @sha256 摘要。另从 [images.yml](../ansible/vars/images.yml) 核对 CAPA、CSI Operator、CCM 三个原发行摘要。保留旧 CSI 插件、sidecar、CRD 和镜像源。人工审核来源、签名或构建证据、扫描结论、镜像访问权限及节点镜像映射。正式预检在操作机用 [skopeo inspect](https://github.com/containers/skopeo/blob/main/docs/skopeo-inspect.1.md) 读取七个摘要及 linux/amd64 信息，另核对 CAPA 本地证据。不证明节点实际拉取、其余镜像来源、签名或准入。

## Ansible 主入口

从仓库根目录执行。默认 plan 只检查六个组件、策略、候选引用格式及窗口结构，不调用集群、云端或仓库。模拟测试在临时目录替换所有外部客户端。

```bash
python3 -B ansible/tests/p2/test_p3.py
cd ansible
ansible-playbook -i inventory.yml playbooks/identity-oidc-p3.yml -e @oidc-p2.example.yml -e @oidc-p3.example.yml
```

以下仅供获得实机只读授权后使用。在 ansible 目录的 Bash 会话中，将两份示例合成一份仓库外的 0600 文件，P3 的整个 p2_components 替换原示例字典。设置 INPUT 为绝对路径，从独立登记信息核对 ACCOUNT、CLUSTER_ID。使用安装时的 region、cluster_name、openshift_version、output_dir 和安装登记状态。切勿将两份示例直接用于实机。

- 替换全部身份、主机、CA、VPC、交换机、命名空间、真实基础设施 UID 和规格。oidc_snapshot 指向仓库外 0700 目录中的 0600 原始 JSON。不要将 AK、JWT、临时凭据、仓库密码或 kubeconfig 内容填入变量文件。
- p3_window 的 expires_utc 取集群到期、费用截止与维护窗口截止中最早的 UTC 时间。填写正整数预算 budget_cny、exit_owner，以及 exercise_minutes、rollback_minutes、session_drain_minutes。剩余时间必须大于三者之和。按最大会话寿命加缓冲，不照抄示例。负责人确认后才设置 isolated、legacy_verified、backup_verified 为 true。
- baseline 可保留候选占位摘要，只检查环境。preflight 还需替换所有候选摘要与 CAPA 证据字段，审核后设置 p3_images_reviewed 为 true。下述两步分别授权。没有自动补齐、发布、授权或修复操作。

```bash
P3=(ansible-playbook -i inventory.yml playbooks/identity-oidc-p3.yml -e "@${INPUT:?}")
"${P3[@]}" -e p3_action=baseline -e "p3_confirm=baseline/${ACCOUNT:?}/${CLUSTER_ID:?}"
```

```bash
"${P3[@]}" -e p3_action=preflight -e "p3_confirm=preflight/${ACCOUNT:?}/${CLUSTER_ID:?}"
```

两种实机模式都核对登记集群与操作身份、恢复 JSON 的 UID 和代次、控制面、公钥与 CA、节点 ECS 归属、交换机余量、原部署及 CSI 状态，拒绝残留 P2 消费者、七个保留角色及六份目标策略。安装路由的动态 inventory 可能计入 changed，不写云资源。失败时记录任务名和 UTC 时间，不导出完整响应。若已开始 P2，切换到 [维护盘点](OIDC-LIFECYCLE.md)，不要为了通过预检删除现场。此入口只适用于首次验收起点，不替代分组部署前的安全审计、配额确认或实际权限测试。

## 后续执行顺序和停止条件

全部实机写操作均待重新授权。P3 总清单不直接传给各组件写入口。每次仅保留对应组的 p2_components，冻结原配置和审批文件。每组单独切换、验证、回退并验收，使用原控制器作为其他组的对照。

1. **CAPA**。先按 [08](OIDC-CAPA-08.md) 切换，保持原 CSI、CCM。核对运行 Pod 的正确 SA、投射和无静态回退。先只读，再按 [Worker 指南](OIDC-WORKERS.md) 创建一台、加入、扩至两台、缩容及删除。先内联，再独立验证私有 OSS、过期链接和对象清理。用隔离反例验证错误身份、规格或标签被拒绝。保留原 Secret 版本。
2. **CSI**。仅在 Worker 稳定后升级测试 Operator 和配套 CRD。按 [CSI 指南](OIDC-CSI.md) prepare、创建四份角色、preflight、apply。Disk 验证写读、重挂、扩容、快照及恢复，NAS 验证多节点共享和回收。使用专用数据，核对旧卷仍可读。回退身份后再考虑 Operator 或 CRD 降级。
3. **CCM**。先用 [节点只读范围](OIDC-CCM.md) 验证领导选举、节点 Ready、地址与污点，再在独立窗口按需演练 CLB、NLB 创建、后端变化及回收。stage 会短暂停止全部 CCM 副本。拒绝遗漏已有 Service 对应的控制器。不要在 OVN 上启用云路由。
4. **各组共同验收**。在批准窗口内观察跨至少两个 STS 会话的轮换、控制面健康、预期拒绝及重复执行无额外资源。记录脱敏结果、HTTP 状态、错误码及 RequestId。无权限拒绝不能单凭错误码推断具体 claim。出现越权成功、身份回退、节点或存储异常、控制面退化、预算或时间不足时立即停止新增操作。

## 恢复与清理

异常先冻结写入，保留控制器回收资源所需的权限。若当前身份失效，先按组恢复可用旧身份。若同时存在多个组件变更，通常按 CCM、CSI、CAPA 恢复，确保存储和 LB 回收先于对应 Worker 释放。控制器不可用时先恢复协调能力，禁止强删 finalizer 或提前撤信。

按 [P2.10](OIDC-LIFECYCLE.md) 对每组 inventory、停止 OIDC、确认旧副本和所有终止中 Pod 已退出、revoke、verify_exit。重复撤信确认零变更。核对专用 LB、路由、测试卷、快照、挂载点、机器、磁盘、OSS 对象及费用，保留有意留存的资产清单。等待历史会话到期。保留共享 Provider、Issuer、Discovery、JWKS 及节点角色。仅在独占性另行证明并获批准后，按 [P1.9](OIDC-EXIT.md) 撤销实验信任、回滚 Issuer、验证控制面并清理托管。最后再单独审批 [99 卸载](TEARDOWN.md)。
