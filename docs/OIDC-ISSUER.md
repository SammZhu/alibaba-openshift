# P1.8 · Issuer 切换、验收与回滚

仅限独占的公有云 OpenShift 实验集群。[杭州 OSS 的 P1.7 验收](OIDC-RAM.md)已通过。[内置仓库构建及 P1.8 正式预检](OIDC-IMAGE.md)已通过。**[第五次窗口](#window-5)正反例均通过，随后已完成 [P1.9 退出](OIDC-EXIT.md)，恢复默认 Issuer。** 以下变更命令仅供预检通过且另行获批的窗口使用。严禁在生产集群、已有其他自定义 Issuer 的集群或共用命名空间运行。

**升级检查**　信任动作已与 [ACK RRSA](OIDC-RRSA-AUDIT.md) 对齐。旧角色先执行[定向迁移](OIDC-RAM.md#migrate-role)，再重新预检。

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

Srv-Down 的杭州 OSS 实测将输入文件分开保存。在已激活的独立环境 ansible 目录选择以下配置代替上面的单文件示例。preflight、switch、verify 沿用同一个 Bash 会话。rollback 只传 INPUT 与原窗口参数，不依赖镜像或 CA。

```bash
STATE="${P1_HOME:?}/state/p110"
INPUT="$STATE/oss.yml"
CA_ARGS=(-e @"$STATE/oss-ca.yml" -e @"$STATE/probe-image.yml")
```

选择一套输入后执行以下只读检查。

```bash
CLUSTER_ID=11111111-1111-1111-1111-111111111111
oc whoami --show-server
oc get clusterversion version -o jsonpath='{.spec.clusterID}{"\n"}'
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \
  -e @"${INPUT:?}" "${CA_ARGS[@]}" -e oidc_action=preflight \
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
printf '%s\n' "$SNAPSHOT"
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \
  -e @"${INPUT:?}" "${CA_ARGS[@]}" -e oidc_action=switch \
  -e "oidc_confirm=${CLUSTER_ID:?}" -e "oidc_snapshot=${SNAPSHOT:?}" \
  -e oidc_change_issuer=true
```

首次切换时在托管或云端写入之前，Ansible 检查路径并写入、回读 0600 快照，不覆盖已有文件。后续即使托管或 RAM 预检失败，快照也可能已保存。快照存在不能证明 Issuer 已切换。若失败后复跑，同一窗口只能复用与当前基线完全一致的快照。使用 resourceVersion 条件修改 serviceAccountIssuer。若发生并发冲突，停止并检查现场。目标已配置时不会再改 Issuer 或生成新基线。不要丢弃原始快照。SNO 可能短暂失去 API 连接。

## 3. 健康和换票验收

控制面检查要求 /readyz 返回 ok，kube-apiserver、kube-controller-manager、kube-scheduler、etcd、authentication、openshift-apiserver 同一次查询均为 Available=True、Progressing=False、Degraded=False。新变更前直接检查，切换和回滚后分别等待 Discovery、API 就绪和 Operator 健康，每项最多重试 90 次，间隔 10 秒，单次请求超时 15 秒。随后复查认证对象 UID、配置和实际 Issuer。切换和 verify 还要求实时 JWKS 与执行前一致。

- 正例须显示 probe VERIFIED。专用 SA 投射 audience 为 sts.aliyuncs.com 的令牌，匿名换取 900 秒会话，再用 GetCallerIdentity 核对账号、AssumedRoleUser、角色 ARN 和会话名。
- 反例须显示 denied DENIED。仅改变 SA 和对应会话名，明确的权限拒绝才通过。网络失败、未知错误和意外成功都判失败。可用 ActionTrail 辅助排查，匿名失败可能查不到，不能仅凭通用拒绝码判断是哪一条条件命中。
- 两项均通过且 failed=0、unreachable=0 才可验收。检查是否残留 oidc-p1- 开头的探针 Pod。不要保存 JWT、临时凭据或原始 SDK 响应。

目标已配置后独立复验，不带变更许可。临时 Pod 会计入 changed。

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \
  -e @"${INPUT:?}" "${CA_ARGS[@]}" -e oidc_action=verify \
  -e "oidc_confirm=${CLUSTER_ID:?}" -e oidc_change_issuer=false
```

## 4. 故障处置与单独授权回滚

探针失败不会自动二次修改控制面。先查实际 Issuer、Operator、事件和 Pod 状态。若仅镜像或网络失败，修复后可 verify。若反例意外成功，立即按授权隔离云端角色信任并检查已有会话。若控制面长期异常、关键工作负载受影响或无法完成验收，按变更窗口决策回滚。API 不可达时使用平台恢复入口，不能依靠本 Playbook 离线修复集群。

重新登录后恢复 INPUT、CLUSTER_ID 和**原窗口** SNAPSHOT 绝对路径，不要重新创建快照。回滚不依赖托管域名、RAM、STS 或探针可用。只使用正确目标的原始输入文件。切换与回滚均检查仓库外的规范路径、0700 目录、0600 普通文件、单一硬链接、文件和目录同属主及文件大小（1 至 16383 字节）。软链接、权限过宽、空文件或另一窗口的快照均不可用。保留受限的原始副本，不要把授权标记写入输入文件。核对当前集群和快照，得到单独回滚授权后执行。

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc-rollback.yml \
  -e @"${INPUT:?}" -e "oidc_confirm=${CLUSTER_ID:?}" \
  -e "oidc_snapshot=${SNAPSHOT:?}" -e oidc_action=rollback \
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

集群事件确认正例镜像已拉取，容器已启动。Pod 进入 Failed，未取得 probe VERIFIED。流程停止并删除正例 Pod，未运行 denied，不能判定反例通过。当时的探针在 Pod Failed 时停止，未取得区分 SDK 初始化、令牌读取、换票、GetCallerIdentity 和身份断言的诊断信息。不要从 Pod 失败推断未签发临时凭据。第二次窗口补充了以下脱敏诊断，禁止输出 Token、密钥或原始 SDK 响应。

回滚后复查 /readyz、全部 ClusterOperator、ClusterVersion 的 Failing 条件及残留探针 Pod。版本控制器可能在六个组件健康后仍报告重启期间的错误。专用 probe、denied SA 和 RAM 信任保留，回滚不撤销已签发的会话。到期前执行 [退出流程](OIDC-EXIT.md)。

本轮回滚任务在 13:19:14 UTC 结束。13:22:23 UTC 确认 ClusterVersion Failing=False，全部 34 个 ClusterOperator 健康，/readyz 正常，无残留探针 Pod。

## 探针脱敏诊断

探针随 Pod 命令下发，运行时需包含 SDK 依赖 cryptography。缺少依赖时停止，不能跳过验签。容器只输出一行。正例成功打印 VERIFIED，反例按预期被拒时打印 DENIED 和脱敏字段，失败时打印 P1_FAILED 和脱敏字段。Ansible 等待 Succeeded 或 Failed，在 no_log 下读取容器输出。仅 Succeeded 配合正确的完整成功标记才算通过。Failed 会在清理前报告经过第二次整行匹配的诊断，随后按原逻辑停止，always 仅清理该次创建的 Pod。

| stage | 排查位置 |
|---|---|
| sdk_import、config、token、request | SDK 导入、环境、投射令牌文件、请求构造 |
| jwt_format、jwt_kid、jwt_signature | 紧凑格式、唯一匹配的公钥、RS256 验签 |
| jwt_iss、jwt_aud、jwt_sub、jwt_time | 颁发者、受众、当前 SA、时间窗口 |
| sts_client、AssumeRoleWithOIDC | 匿名客户端初始化与换票请求 |
| unexpected_grant | 反例意外获得响应，立即检查信任、审计及可能签发的会话 |
| credentials、caller_client | 临时凭据完整性、身份查询客户端初始化 |
| GetCallerIdentity、identity | 身份查询及返回的账号、身份类型、角色和会话比对 |
| diagnostic、pod | 诊断生成失败或未获得安全可用的结果 |

### 本地验签和反例分类

本版已完成离线测试和第五次实机验证。Ansible 向 Pod 传入预期 Issuer 和与托管文档核对过的公开 JWKS。探针只使用这些公钥，要求唯一 kid、RSA 和 RS256，拒绝重复 JSON 字段。验签后精确比较 iss、aud（仅 sts.aliyuncs.com 字符串或单元素数组）和 sub。两个 Pod 分别检查自己的 system:serviceaccount:ocp-oidc-p1:probe 或 system:serviceaccount:ocp-oidc-p1:denied。iat 不得晚于当前时间，exp 必须在将来，有 nbf 时必须已生效。失败只输出固定阶段和脱敏诊断，不发起换票。成功进入换票阶段意味着本地检查已通过，不记录声明值。

[STS 错误码表](https://help.aliyun.com/zh/ram/developer-reference/api-sts-2015-04-01-errorcodes)为 HTTP 401 AuthenticationFail.NoPermission 列出两种消息。[ACK RRSA 排错指南](https://www.alibabacloud.com/help/en/ack/serverless-kubernetes/user-guide/use-rrsa-to-authorize-pods-to-access-different-cloud-services)将权限消息关联到角色信任策略。[ACK NAS 挂载指南](https://help.aliyun.com/zh/ack/ack-managed-and-ack-dedicated/user-guide/mount-a-nas-volume-by-using-rrsa-temporary-credentials)建议检查 sub 与 aud。以下消息是文档中的固定常量，仅在内存中逐字比较 SDK data 中唯一的 Message、message 或 ErrorMessage，不解析拼接的异常文本。

| 换票响应 | category | 判定 |
|---|---|---|
| 上述 401 及 `There is no permission` | TRUST_PERMISSION_DENIED | 只有正例身份验证已通过、denied 本地检查通过且返回有效 UUID RequestId 才接受 |
| 同码及 `No such OIDC Provider registered.` | PROVIDER_NOT_FOUND | 失败 |
| 401 AuthenticationFail.OIDCToken 或其点分子码 | TOKEN_INVALID | 失败 |
| 其余消息、缺失或冲突字段 | UNKNOWN | 401 失败。403 另按下方明确服务码判定 |

该分类表示受控正反例下的权限拒绝，不能证明服务端具体哪项条件失败。第四次窗口未采集分类，ActionTrail 未命中请求，不追认历史结果。仍需售后确认具体条件。

### 匿名请求与数据边界

按 [AssumeRoleWithOIDC 接口说明](https://help.aliyun.com/zh/ram/developer-reference/api-sts-2015-04-01-assumerolewithoidc)，第一步通过 OIDC 令牌认证。锁定版本的 SDK 使用 HTTPS POST，把 OIDCProviderArn、RoleArn、OIDCToken、DurationSeconds（900）和 RoleSessionName 放在查询参数中，未传可选 Policy。离线检查确认不含 AccessKeyId、Signature、SignatureMethod、SignatureVersion 或 SecurityToken。SDK 自动添加 SignatureNonce，它不等于 Signature。禁止打印请求 URL、查询参数或打开 HTTP 调试日志。

| OpenAPI 入参 | 必填 | Python SDK 字段 | P1 值或来源 |
|---|---|---|---|
| OIDCProviderArn | 是 | `oidcprovider_arn` | `p1_provider`，格式为 `acs:ram::<账号ID>:oidc-provider/ocp-<集群UUID>`。不要填 OSS Issuer URL |
| RoleArn | 是 | `role_arn` | `p1_role`，格式为 `acs:ram::<账号ID>:role/ocp-<集群UUID>-p1` |
| OIDCToken | 是 | `oidctoken` | Pod 从 `/var/run/oidc/token` 读取当前 SA 的投射令牌，受众为 `sts.aliyuncs.com`。禁止输出、截图或粘贴令牌 |
| Policy | 否 | `policy` | 不传。角色信任策略在 RAM 配置，不填入此项 |
| DurationSeconds | 否 | `duration_seconds` | 900 秒，指申请的 STS 会话时长。Pod 投射令牌另设 3600 秒 |
| RoleSessionName | 是 | `role_session_name` | 正例 `p1-probe`，反例 `p1-denied` |

只有正例换票成功后才在内存中使用临时凭据调用 GetCallerIdentity。反例意外获得成功响应时停止，不查询身份。两种情况都不打印 Credentials、OIDCTokenInfo、AssumedRoleUser 或 SourceIdentity。

### 诊断字段与失败判定

以下为合成的离线测试样例。示例码和 RequestId 不对应之前的实机请求。

```text
probe P1_FAILED stage=AssumeRoleWithOIDC code=NewService.Error_12-v2 http_status=403 RequestId=ABCDEF12-1234-5678-9ABC-0123456789AB category=UNKNOWN
denied DENIED stage=AssumeRoleWithOIDC code=AccessDenied http_status=403 RequestId=ABCDEF12-1234-5678-9ABC-0123456789AB category=UNKNOWN
```

| 字段 | 提取和保护 |
|---|---|
| code | 从 SDK 异常结构化字段读取，优先 code，其次 Code，兼容 data 中的对应键。原样保留大小写和标点，不要求预先认识该服务码。限 1 至 96 个 ASCII 字符，以字母开头，字母数字段之间可有单个点、下划线或连字符。不安全的值替换为 Redacted。没有服务码时使用本地异常分类或 Unknown |
| http_status | 优先使用 SDK 的 status_code，兼容 statusCode、StatusCode。仅接受 100 至 599 的整数或三位数字字符串。缺失或非法时显示 unavailable。收到成功响应后若本地断言失败，可以显示 200 |
| RequestId | 只接受当前调用的 request_id、RequestId 或 requestId 中符合 UUID 格式的值，缺失或异常时显示 unavailable。进入身份查询前清除换票调用的元数据 |

探针拦截凭据前缀、令牌特征和与本次持有的敏感值重合的字段。禁止打印异常消息、原始响应、环境变量、JWT、临时 AK/SK 或 SecurityToken。Ansible 用 no_log 读取结果并独立校验阶段、字段和整行格式，遇到多行、敏感特征、状态与标记不符时返回 NoSafeResult。可记录的服务码范围扩大不会放宽授权判定。除上述严格分类的 401 外，反例只接受 AssumeRoleWithOIDC 阶段的 HTTP 403 配合 AccessDenied、NoPermission、Forbidden.RAM 或 NoPermission.NotTrusted。

排查时在私有记录中保留调用时间、端点、阶段、错误码、HTTP 状态和 RequestId。缺少 RequestId 不能证明请求没有到达服务端。禁止根据历史 OtherServiceError 反推原始码或 HTTP 状态。下次实机前按 [离线回归](OIDC-P1.md#5-离线回归) 复核两层校验。增强代码提交前只做离线验证，第三次窗口再实测。9 项 SDK 单测、OSS 和 Route 两套模拟回归、ansible-lint 均通过。

## 2026-12-29 第二次窗口

Srv-Down 使用新的私有快照目录和原运行时镜像，探针代码对应 5ed9779。预检 ok=52 changed=0 failed=0。切换时 Authentication 从第 4 代变为第 5 代，杭州 OSS Issuer 生效，控制面及 JWKS 验收通过。正例在 AssumeRoleWithOIDC 调用阶段失败，未进入 GetCallerIdentity。错误码归为 OtherServiceError，完整 RequestId 仅保留在私有记录。该分类不是阿里云原始错误码，不能据此推断是信任策略、证书或 Token 问题。没有匹配的审计记录也不能作为反例证据。

switch 为 ok=95 changed=4 failed=1。正例 Pod 已清理，未执行反例。操作机立即调用原窗口的独立回滚入口，ok=22 changed=1 failed=0。代次到 6，原字段存在且为空，实际 Issuer 恢复 https://kubernetes.default.svc，Authentication UID、spec、JWKS 与窗口前一致。下次窗口前先按 RequestId 核对服务端错误，历史日志无法补回当时丢弃的字段。不要为获得反例结果把通用服务错误认作权限拒绝。

## 2026-12-29 第三次窗口

Srv-Down 独立副本 442e7c7，RHDP 4.20.51 单节点，杭州 OSS 托管，乌兰察布 STS。操作机通过 Ansible 编排，换票请求来自集群内的正例 Pod。预检前独立 SDK 测试 9 项通过。新窗口保存并回读独立快照，异地副本 SHA256 一致。

| 操作 | ok / changed / failed | 实测结果 |
|---|---|---|
| preflight | 52 / 0 / 0 | 通过 |
| switch | 95 / 4 / 1 | 配置和实时 Discovery 切至 OSS。六个控制面组件收敛，JWKS 一致。正例失败，已清理该 Pod |
| rollback | 22 / 1 / 0 | 窗口调度在失败后立即调用独立回滚入口，恢复原字段和值 |
| audit | 7 / 0 / 0 | Provider、信任策略及零附加策略符合预期 |

新版探针实际记录 stage=AssumeRoleWithOIDC、code=AuthenticationFail.NoPermission、http_status=401 和完整 RequestId。RequestId 只保存在私有窗口报告。没有进入 GetCallerIdentity，未运行 denied。此错误不能作为反例通过依据。[STS 错误码表](https://help.aliyun.com/zh/ram/developer-reference/api-sts-2015-04-01-errorcodes) 将其列为无权限，未指明哪项条件未满足。审计未发现配置漂移，仍需按 RequestId 核对服务端拒绝环节。没有扩大授权或更改拒绝判定。

代次 6 → 7 → 8。回滚后 Authentication UID 和完整 spec、实时 JWKS 与窗口前一致。默认 Issuer 恢复，/readyz 正常，全部 34 个 ClusterOperator 健康，ClusterVersion Failing=False，无残留探针 Pod。保留专用 SA、OSS 和 RAM 信任。下一窗口需另存新快照。

<a id="window-4"></a>
## 第四次窗口 · 2026-12-29

Srv-Down 独立环境使用 010593c，RHDP CNV 单节点 4.20.51，杭州 OSS，STS 仍为 sts.cn-wulanchabu.aliyuncs.com。工作负载运行在 OpenShift，操作机通过 Ansible 编排。没有为角色附加任何权限。

| 步骤 | ok / changed / failed | 观测 |
| --- | --- | --- |
| migrate_role 两次 | 56 / 1 / 0 和 55 / 0 / 0 | 只更新专用角色信任 Action，Provider 和 iss、aud、sub 不变 |
| RRSA 对照 | 8 / 0 / 0 | matches_ack 和 conditions_match 均为 true |
| preflight | 53 / 0 / 0 | 通过后在新目录创建 0600 快照，异机副本 SHA-256 相同 |
| switch | 102 / 6 / 1 | generation 8 → 9，杭州 OSS 生效，控制平面检查通过，正例 VERIFIED，反例未通过严格判定 |

正例通过 AssumeRoleWithOIDC 和 GetCallerIdentity 身份校验。紧接着使用同一端点、Provider、Role 和受众的 denied Pod 在 AssumeRoleWithOIDC 阶段收到 HTTP 401 AuthenticationFail.NoPermission。未获取反例临时凭据。两个 Pod 都已移除。RequestId 仅留私有记录。

第三次是正例收到该 401，第四次是反例。先成功后拒绝符合精确主体限制的预期，但此码也可能指向 Provider 查找问题。保留失败判定，不能仅凭 401 证明命中了 oidc:sub 条件。建议请阿里云用本次反例 RequestId 确认匹配失败项。不要放宽主体、增加业务策略或把通用 401 加入成功名单。

独立回滚 ok=22 changed=1 failed=0，generation 9 → 10。Authentication UID 和 spec 与第 8 代一致，字段存在且为空，实时 Issuer 为 https://kubernetes.default.svc。JWKS 未变，readyz 返回 ok，34 个 ClusterOperator 均可用、无升级或降级状态。ClusterVersion 的 Failing 可能滞后，需另行等待 `oc wait clusterversion/version --for=condition=Failing=False --timeout=5m`。保留已修正的专用角色，未执行撤信或资源清理。

## ActionTrail 只读复查

在 ansible 目录运行，使用实验账号的原配置和私有窗口报告中的反例请求 ID。只需现有的 GetCallerIdentity 和 LookupEvents 访问能力。查询失败时停止，不授予新权限。不要启用 CLI 调试或保存原始响应。

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc-trail.yml \
  -e @oidc-p1.yml -e "trail_request=${REQUEST_ID:?set incident request UUID}" \
  -e trail_start=2026-12-29T14:00:00Z -e trail_end=2026-12-29T15:00:00Z
```

按[阿里云请求 ID 查询指南](https://help.aliyun.com/zh/openapi/support/how-to-get-requestid)用 EventId 查询，再按 EventName 和无过滤时间窗独立检查[事件的 requestId](https://help.aliyun.com/zh/sls/actiontrail)。仅返回固定分类和计数，不输出请求参数、响应正文、身份或错误原文。每组最多 5 页，每页 50 条，未翻完则失败，缩短时间窗复查。complete 表示查询翻页完成，matches 为空表示未找到对应请求。mentions_sub 只说明错误中提到条件，不能据此断定原因。

Srv-Down 第四次窗口复查，先看 UTC 14:22–14:33，再扩大至 14:00–15:00。最终复跑校验账号成功，ok=5 changed=0 failed=0。乌兰察布 14 条中仅 1 条 AssumeRoleWithOIDC，请求 ID 不同且无顶层错误字段。杭州 124 条中无同名事件。两地三种查询均已翻完，未命中反例。不能断言未记录所有匿名失败，也不能确认 oidc:sub 拒绝。保留原验收判定，请售后按私有 RequestId 核对 STS 服务端记录。

<a id="window-5"></a>
## 第五次窗口 · 2026-12-30

UTC 01:55:42–02:00:14，Srv-Down 独立工作树运行 40620aa，RHDP CNV 单节点 OpenShift 4.20.51 内运行两个独立 Pod。继续使用杭州 OSS、乌兰察布公网 STS 和零附加策略的专用角色。未改 RAM。

| 环节 | 结果 |
|---|---|
| preflight | ok=53 changed=0 unreachable=0 failed=0 |
| 快照 | Authentication 第 10 代，原字段存在且为空。0600 私有快照与本地副本 SHA-256 一致 |
| switch | ok=103 changed=6 unreachable=0 failed=0。第 11 代只有 serviceAccountIssuer 变更，实时 Discovery 指向杭州 OSS |
| JWT | 两个 Pod 都进入了 STS 阶段，说明均通过本地 RS256 验签、唯一 kid、iss、单一 aud、各自的 sub 和时间检查 |
| probe | VERIFIED。匿名换票成功，GetCallerIdentity 核对账号、角色和会话通过 |
| denied | DENIED。AssumeRoleWithOIDC 返回 HTTP 401 AuthenticationFail.NoPermission，消息精确匹配 TRUST_PERMISSION_DENIED，RequestId 格式有效 |
| 收尾 | 两个探针 Pod 已删除。JWKS 和 Authentication UID 不变。readyz 正常，34 个组件全部可用且无 Progressing、Degraded，ClusterVersion Failing=False |

正反例通过当前工程验收，结果支持精确主体限制生效。分类只能区分权限拒绝和 Provider 未注册等情况，无法单独证明服务端具体拒绝条件。第四次历史判定不变。仅私有报告保留反例 RequestId。日志扫描未发现 JWT 或临时凭据特征。

本次验收未触发异常回滚。随后按 [P1.9](OIDC-EXIT.md) 撤信、用本次快照恢复并检查集群，再清理专用资源。
