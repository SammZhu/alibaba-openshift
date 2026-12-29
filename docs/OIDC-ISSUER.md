# P1.8 · Issuer 切换、验收与回滚

仅限独占的公有云 OpenShift 实验集群。[杭州 OSS 的 P1.7 验收](OIDC-RAM.md)已通过。[内置仓库构建及 P1.8 正式预检](OIDC-IMAGE.md)已通过。**两次切换均已回滚。第二次定位到 AssumeRoleWithOIDC 阶段失败，STS 正反例尚未通过。** 以下变更命令仅供预检通过且另行获批的窗口使用。严禁在生产集群、已有其他自定义 Issuer 的集群或共用命名空间运行。

**退出入口**　使用 [P1.9 撤信与清理指南](OIDC-EXIT.md)。即便集群已离线也应先从独立操作机核对 RAM 信任。

| 操作 | 执行范围 |
|---|---|
| plan | 只读核对目标。无须先创建 Provider |
| preflight | 只读检查控制面、托管、CA、身份归属和已有 RAM 信任。缺少托管文档或 RAM 信任时失败，允许探针 SA 尚未创建，不补建 |
| switch | 复核 P1.7，首次切换保存恢复快照，按需创建专用 Namespace 和两个 SA，修改 Issuer，等待控制面并运行双探针。不创建云资源或发布文档 |
| verify | 要求已有目标配置和专用 SA，检查托管、RAM、控制面和 JWKS，创建并清理两个短期 Pod |
| rollback | 独立 Playbook，使用本地快照仅恢复 Issuer 字段并检查控制面，不访问阿里云 |

原有 apply 是一次性联合入口，仍可能发布托管资源并创建 RAM 身份。首次切换同样要求快照路径。分阶段验收使用 switch。所有入口都在仓库 ansible 目录运行，禁止绕过前置任务。

## 1. 窗口前只读检查

先完成 [Route](OIDC-ROUTE.md) 或 [OSS](OIDC-P1.md) 托管、[独立 RAM 验收](OIDC-RAM.md)，确认复跑零变更。按 [Ansible 构建指南](OIDC-IMAGE.md) 或主指南准备探针镜像，将集群可拉取的摘要填入 oidc_image。核对操作机和 Pod 均可访问选定的 STS 接入点。核查能读写实验命名空间、SA 和 Pod 的人员范围。

保留不依赖本次工作负载身份的管理员 kubeconfig 和控制面恢复入口。操作机需能访问 /readyz、Discovery 和 JWKS，读取 ClusterVersion、Authentication、六个 ClusterOperator 及托管资源。切换和恢复另需 patch Authentication。切换需要在专用范围查询及创建 Namespace 和 SA。运行探针需要创建、读取、删除 Pod 和读取日志的权限。预检不试写、不拉取镜像，不代表拥有这些权限。

以下为 Bash 会话。Route 在 Srv-Down 登录后运行。下文 CLUSTER_ID 需手动替换为经 plan 核对的 UUID。

```bash
cd ~/work/alibabacloud/oidc-p1
. ./activate
cd "$P1_HOME/alibaba-openshift/ansible"
INPUT="$P1_HOME/state/route.yml"
CA_ARGS=(-e @"$P1_HOME/state/ram-ca.yml")
STATE="$P1_HOME/state"
```

OSS 使用下列替代配置，指纹已写入 oidc-p1.yml。在仓库 ansible 目录执行，KUBECONFIG 要与输入文件一致。

```bash
INPUT="$PWD/oidc-p1.yml"
CA_ARGS=()
STATE="$HOME/.ocp-oidc-p1"
```

两种模式均执行以下只读检查。

```bash
CLUSTER_ID=11111111-1111-1111-1111-111111111111
oc whoami --show-server
oc get clusterversion version -o jsonpath='{.spec.clusterID}{"\\n"}'
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \\
  -e @"${INPUT:?}" "${CA_ARGS[@]}" -e oidc_action=preflight \\
  -e oidc_change_issuer=false -e "oidc_confirm=${CLUSTER_ID:?}"
```

须满足 changed=0、failed=0、unreachable=0。核对 account、cluster_id、issuer、角色 ARN、地域与信任条件。首次变更前确认 current 为空或默认值，active_issuer 为 https://kubernetes.default.svc。若不一致，先查明是否已有滚动变更。不要与升级、证书轮换或另一位操作者的认证配置变更并行。

### 2026-12-29 杭州 OSS 只读记录

首次因缺少 oidc_image 停止。随后在 Srv-Down 通过 Ansible 构建内置仓库镜像并核对摘要，复跑原版 preflight 得到 ok=52、changed=0、failed=0、unreachable=0。API、六个控制面 Operator、Namespace 与 SA 冲突检查、公开文档、CA、RAM 信任及零附加策略均通过。Authentication UID、spec、generation 2 未变，生效 Issuer 仍为默认值。仅构建过程运行了构建 Pod，未启动 STS 探针。

使用分离输入文件时按 [实测入口](OIDC-IMAGE.md) 同时加载 oss-ca.yml 与 probe-image.yml。变更窗口开始前须重新核对当前状态，不能以历史通过记录代替。

## 2. 仅在单独批准的切换窗口执行

为每次窗口创建独立的 0700 私有目录，记录输出路径并保留至回滚和退出完成。路径使用仓库外绝对路径，限字母、数字、点、下划线、短横线和斜线。快照只含集群 ID、目标、Authentication UID、generation、原字段存在性和值。另按站点流程保留完整恢复资料。

```bash
umask 077
mkdir -p "${STATE:?}"
WINDOW=$(mktemp -d "$STATE/issuer.XXXXXXXX")
SNAPSHOT="${WINDOW:?}/baseline.json"
printf '%s\\n' "$SNAPSHOT"
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \\
  -e @"${INPUT:?}" "${CA_ARGS[@]}" -e oidc_action=switch \\
  -e "oidc_confirm=${CLUSTER_ID:?}" -e "oidc_snapshot=${SNAPSHOT:?}" \\
  -e oidc_change_issuer=true
```

首次切换时在托管或云端写入之前，Ansible 检查路径并写入、回读 0600 快照，不覆盖已有文件。后续即使托管或 RAM 预检失败，快照也可能已保存。快照存在不能证明 Issuer 已切换。若失败后复跑，同一窗口只能复用与当前基线完全一致的快照。使用 resourceVersion 条件修改 serviceAccountIssuer。若发生并发冲突，停止并检查现场。目标已配置时不会再改 Issuer 或生成新基线。不要丢弃原始快照。SNO 可能短暂失去 API 连接。

## 3. 健康和换票验收

控制面检查要求 /readyz 返回 ok，kube-apiserver、kube-controller-manager、kube-scheduler、etcd、authentication、openshift-apiserver 同一次查询均为 Available=True、Progressing=False、Degraded=False。新变更前直接检查，切换和回滚后分别等待 Discovery、API 就绪和 Operator 健康，每项最多重试 90 次，间隔 10 秒，单次请求超时 15 秒。随后复查认证对象 UID、配置和实际 Issuer。切换和 verify 还要求实时 JWKS 与执行前一致。

- 正例须显示 probe VERIFIED。专用 SA 投射 audience 为 sts.aliyuncs.com 的令牌，匿名换取 900 秒会话，再用 GetCallerIdentity 核对账号、AssumedRoleUser、角色 ARN 和会话名。
- 反例须显示 denied DENIED。仅改变 SA 和对应会话名，明确的权限拒绝才通过。网络失败、未知错误和意外成功都判失败。结合 ActionTrail 确认拒绝原因，不能仅凭通用拒绝码判断是哪一条条件命中。
- 两项均通过且 failed=0、unreachable=0 才可验收。检查是否残留 oidc-p1- 开头的探针 Pod。不要保存 JWT、临时凭据或原始 SDK 响应。

目标已配置后独立复验，不带变更许可。临时 Pod 会计入 changed。

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \\
  -e @"${INPUT:?}" "${CA_ARGS[@]}" -e oidc_action=verify \\
  -e "oidc_confirm=${CLUSTER_ID:?}" -e oidc_change_issuer=false
```

## 4. 故障处置与单独授权回滚

探针失败不会自动二次修改控制面。先查实际 Issuer、Operator、事件和 Pod 状态。若仅镜像或网络失败，修复后可 verify。若反例意外成功，立即按授权隔离云端角色信任并检查已有会话。若控制面长期异常、关键工作负载受影响或无法完成验收，按变更窗口决策回滚。API 不可达时使用平台恢复入口，不能依靠本 Playbook 离线修复集群。

重新登录后恢复 INPUT、CLUSTER_ID 和**原窗口** SNAPSHOT 绝对路径，不要重新创建快照。回滚不依赖托管域名、RAM、STS 或探针可用。只使用正确目标的原始输入文件。切换与回滚均检查仓库外的规范路径、0700 目录、0600 普通文件、单一硬链接、文件和目录同属主及文件大小（1 至 16383 字节）。软链接、权限过宽、空文件或另一窗口的快照均不可用。保留受限的原始副本，不要把授权标记写入输入文件。核对当前集群和快照，得到单独回滚授权后执行。

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc-rollback.yml \\
  -e @"${INPUT:?}" -e "oidc_confirm=${CLUSTER_ID:?}" \\
  -e "oidc_snapshot=${SNAPSHOT:?}" -e oidc_action=rollback \\
  -e oidc_change_issuer=false -e oidc_rollback_issuer=true
```

校验 UUID、目标 URL、Authentication UID。当前为目标时 generation 必须等于原值加一，否则停止排查，禁止修改快照绕过。原字段缺失时用 merge patch 的 null 删除，原来显式配置时恢复其值。已恢复时不重复写入。要求 Original issuer restored and healthy，复跑 changed=0。检查关键工作负载和残余授权。

[OpenShift 4.20 Authentication API](https://docs.redhat.com/en/documentation/openshift_container_platform/4.20/pdf/config_apis/OpenShift_Container_Platform-4.20-Config_APIs-en-US.pdf#page=47) 指出集群对旧 Issuer 的信任有过渡期（当前为 24 小时）。回滚不会撤销云端信任或已发出的 STS 会话。计划退出时优先按 P1.9 撤信，回滚后再确认会话过期、无外部依赖，最后清理专用对象。RHDP 到期前务必解除外部信任。

## 2026-12-29 首次实际切换与恢复

RHDP CNV SNO 4.20.51，Srv-Down 执行 e9bd5a5，杭州 OSS 托管，STS 目标为乌兰察布。此次窗口已授权异常回滚，操作机在 switch 失败后单独调用回滚 Playbook。仓库的 switch 本身没有自动回滚逻辑。

| 操作 | ok / changed / failed | 结果 |
|---|---|---|
| preflight | 52 / 0 / 0 | 再次通过 |
| switch | 94 / 6 / 1 | 快照保存并回读，配置和实时 Issuer 均指向 OSS，控制面收敛，JWKS 未变。正例 Pod 失败 |
| rollback | 22 / 1 / 0 | 原字段存在性、值和实际 Issuer 已恢复，六个控制面组件健康 |

三次 unreachable 均为 0。单节点重建 API Server 时实际发生短暂拒绝连接、超时和认证服务不可用。Authentication generation 经历 2 → 3 → 4。回滚后 UID、完整 spec 和 JWKS 与基线一致，实际 Issuer 为 https://kubernetes.default.svc。下次使用新目录和新快照。

集群事件确认正例镜像已拉取，容器已启动。Pod 进入 Failed，未取得 probe VERIFIED。流程停止并删除正例 Pod，未运行 denied，不能判定反例通过。当前任务在 Pod Failed 时停止，未取得区分 SDK 初始化、令牌读取、换票、GetCallerIdentity 和身份断言的诊断信息。不要从 Pod 失败推断未签发临时凭据。第二次窗口补充了以下脱敏诊断，禁止输出 Token、密钥或原始 SDK 响应。

回滚后复查 /readyz、全部 ClusterOperator、ClusterVersion 的 Failing 条件及残留探针 Pod。版本控制器可能在六个组件健康后仍报告重启期间的错误。专用 probe、denied SA 和 RAM 信任保留，回滚不撤销已签发的会话。到期前执行 [退出流程](OIDC-EXIT.md)。

本轮回滚任务在 13:19:14 UTC 结束。13:22:23 UTC 确认 ClusterVersion Failing=False，全部 34 个 ClusterOperator 健康，/readyz 正常，无残留探针 Pod。

## 探针脱敏诊断

探针随 Pod 命令下发，不需要因本次诊断变更重建 SDK 镜像。容器只打印 VERIFIED、DENIED 或一行受限的失败标记。Ansible 等待 Succeeded 或 Failed，在 no_log 下读取容器输出。仅 Succeeded 配合正确的完整成功标记才算通过。Failed 会在清理前报告经过第二次整行匹配的诊断，随后按原逻辑停止，always 仅清理该次创建的 Pod。

| stage | 排查位置 |
|---|---|
| sdk_import、config、token、request | SDK 导入、环境、投射令牌文件、请求构造 |
| sts_client、AssumeRoleWithOIDC | 匿名客户端初始化与换票请求 |
| unexpected_grant | 反例意外获得响应，立即检查信任、审计及可能签发的会话 |
| credentials、caller_client | 临时凭据完整性、身份查询客户端初始化 |
| GetCallerIdentity、identity | 身份查询及返回的账号、身份类型、角色和会话比对 |
| diagnostic、pod | 诊断生成失败或未获得安全可用的结果 |

code 仅允许预定义服务错误码和本地异常分类。其他服务错误统一为 OtherServiceError。RequestId 仅取当前调用的结构化 UUID，缺失或格式不符时记 unavailable。未知、多行或混入额外内容的输出统一记为 NoSafeResult。不要通过放开 no_log、打印环境、JWT、凭据、完整异常或响应来排错。没有 RequestId 不能证明服务端未收到请求。Pod 未进入终态时仍按调度、拉取和等待超时处理。

修改允许列表后同步核对 files/oidc/probe.py 和 tasks/oidc/pod.yml，运行 tests/oidc/test_probe.py 及 tests/oidc.yml 的隔离场景，包括带额外内容的失败输出。只在可信构建和独占命名空间内使用。正例失败即停止，不推断反例结果。

## 2026-12-29 第二次窗口

Srv-Down 使用新的私有快照目录和原运行时镜像，探针代码对应 5ed9779。预检 ok=52 changed=0 failed=0。切换时 Authentication 从第 4 代变为第 5 代，杭州 OSS Issuer 生效，控制面及 JWKS 验收通过。正例在 AssumeRoleWithOIDC 调用阶段失败，未进入 GetCallerIdentity。错误码归为 OtherServiceError，完整 RequestId 仅保留在私有记录。该分类不是阿里云原始错误码，不能据此推断是信任策略、证书或 Token 问题。没有匹配的审计记录也不能作为反例证据。

switch 为 ok=95 changed=4 failed=1。正例 Pod 已清理，未执行反例。操作机立即调用原窗口的独立回滚入口，ok=22 changed=1 failed=0。代次到 6，原字段存在且为空，实际 Issuer 恢复 https://kubernetes.default.svc，Authentication UID、spec、JWKS 与窗口前一致。下次窗口前先按 RequestId 核对服务端错误，确认精确错误码后再评估是否扩充允许列表。不要为获得反例结果把通用服务错误认作权限拒绝。
