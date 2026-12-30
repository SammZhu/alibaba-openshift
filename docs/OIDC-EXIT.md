# P1.9 · RHDP 到期前撤信与退出

> [P2.10 维护与卸载](OIDC-LIFECYCLE.md)　先恢复旧认证，核对残留 Pod，再逐组撤信并验收。在线 99 检查工作负载，P1 退出不得用于共享 Provider。仅离线验证。

[退出 Playbook](../ansible/playbooks/identity-oidc-exit.yml) 独立于安装、99 和 [P1.8 回滚](OIDC-ISSUER.md)。默认只读。它不会修改 Issuer、自动续租、安排定时任务或释放 RHDP。以下写操作仅供获批的退出窗口使用，本次 RHDP 撤信、回滚、两种托管清理及零变更复跑均已通过，详见文末实测记录。

**共享 Provider**　P1.9 不枚举 P2 或第三方角色。若 Provider 被复用，先按 [P2 退出顺序](OIDC-P2.md#退出与变更) 处理全部消费者。未核清前禁止确认 oidc_exclusive_trust 或移除托管。

**首要验收是域名释放前云端信任已撤销。** 在建立信任前登记 RHDP 到期时间、时区、操作人和备份联系人。建议至少提前一天复核，短租期应在实验开始时就预留退出时间。根据最长会话、回滚和故障处理时间倒排，时间不足时先延期，不能把关停集群当作撤信。停止自动部署、发布、换票及并发写入，不要在退出期间重跑 prepare_ram、apply 或 switch。

| 入口 | 影响和依赖 |
|---|---|
| audit（默认） | 只读核对云账号、专用角色和 Provider，集群离线也能运行 |
| inventory | 在 audit 基础上读取集群和发布资源，列出拟清理对象，不删除 |
| revoke | 显式授权后删除专用 Role，确认消失后删除独占 Provider，再查两者。无需 oc、集群或发布域名可达 |
| cleanup | 复查两项云资源均不存在、API 健康、配置和生效 Issuer 均已恢复，再清理专用对象。必须可访问原集群 |

## 1. 保留输入并盘点

在到期前将经过核对的账号、集群 UUID、主机、原始 CA 指纹、地域和接入点、托管方式及镜像摘要保存在独立操作机。备份 P1.8 快照和独立管理入口。不要在域名失效或转手后重新抓取指纹作为历史依据。使用原命名 Profile，禁止把 AK、SK、JWT 写进报告。

控制机需要 STS 身份查询、ram:GetRole、ram:ListPoliciesForRole、ram:GetOIDCProvider。撤信另需仅针对专用资源的 [ram:DeleteRole](https://help.aliyun.com/zh/ram/developer-reference/api-ram-2015-05-01-deleterole) 和 [ram:DeleteOIDCProvider](https://help.aliyun.com/zh/ram/developer-reference/api-ims-2019-08-15-deleteoidcprovider)。不会自动解绑策略。清理集群需要 P1.8 读取权限、读取 Namespace、列出 Pod、读取和删除专用对象。OSS 另需两个具体对象的 GetObject 和 DeleteObject 权限。

在 Bash 中选择与实际部署一致的输入。Route 使用 Srv-Down 独立环境。若从未创建 Provider 且没有 ram-ca.yml，可省略该文件。若 Provider 存在，则必须使用已审核的原指纹。

```bash
cd ~/work/alibabacloud/oidc-p1
. ./activate
cd "$P1_HOME/alibaba-openshift/ansible"
INPUT="$P1_HOME/state/route.yml"
CA_ARGS=(-e @"$P1_HOME/state/ram-ca.yml")
```

OSS 在仓库 ansible 目录使用已核对的非版本化专用 Bucket 输入，指纹来自同一个文件。

```bash
INPUT="$PWD/oidc-p1.yml"
CA_ARGS=()
```

Srv-Down 的杭州 OSS 分离文件模式，在已激活环境的 ansible 目录改用以下配置。退出不要沿用切换时加载镜像的 CA_ARGS。

```bash
STATE="${P1_HOME:?}/state/p110"
INPUT="$STATE/oss.yml"
CA_ARGS=(-e @"$STATE/oss-ca.yml")
IMAGE_FILE="$STATE/probe-image.yml"
```

选择一套输入后执行以下命令。切换托管方式后必须重新定义 EX 数组，不能只修改 INPUT。双托管时以实际创建信任的配置撤信，确认两项均不存在后分别清理。不要传 oidc_action、切换或回滚许可。确保 EX 和各变量位于同一个 Bash 会话。

```bash
EX=(ansible-playbook -i inventory.yml playbooks/identity-oidc-exit.yml -e @"${INPUT:?}" "${CA_ARGS[@]}")
"${EX[@]}" -e oidc_exit=audit
"${EX[@]}" -e oidc_exit=inventory
```

对照预先保存的记录检查 issuer、角色和 Provider 的完整 ARN，核对托管目标与账号。集群失联时跳过 inventory，仍应优先处理云端。两个只读命令应为 changed=0。若只完成 P1.6，audit 确认两者均不存在后无需创建身份或切换 Issuer，可直接按第 3 节核对退出条件。

## 2. 独立撤销 RAM 信任（删除操作）

审批前确认两个名称确属本次实验，无其他角色依赖该 Provider。Playbook 仅检查专用名称，**不会扫描全账号的其他信任关系**。若存在共享、策略漂移、额外权限或未知查询错误，停止并立即联系账号管理员排查、隔离信任或延长租期。不要通过更改输入、补标签或清空策略强行通过。核对后手工替换以下两个示例值。删除角色和 Provider 无自动恢复。

```bash
ACCOUNT=1234567890123456
CLUSTER_ID=11111111-1111-1111-1111-111111111111
"${EX[@]}" -e oidc_exit=revoke -e "oidc_confirm=${CLUSTER_ID:?}" \
  -e "oidc_exit_confirm=revoke/${ACCOUNT:?}/ocp-$CLUSTER_ID" -e oidc_exclusive_trust=true
"${EX[@]}" -e oidc_exit=audit
```

只有 role_present 和 provider_present 都为 false 才算云端退出。原本两者都在时首次预期 changed=2，只剩一个时 changed=1。复跑 revoke 应为 changed=0，均要求 failed=0、unreachable=0。若 Role 已删但 Provider 删除失败，停止后续清理，排障后重新 audit 和 revoke。不要恢复 Role 来重跑退出流程。账号不一致或无权限不能等同于资源不存在。只有明确的缺失错误码才能作为资源不存在的依据。诊断信息提到缺失码、返回多个冲突码或未识别的 CLI 输出时停止，核查原始错误与 CLI 版本。

## 3. 恢复集群并等待旧会话结束

- 若切换过 Issuer，按 [独立回滚指南](OIDC-ISSUER.md) 使用原快照和单独授权恢复，检查工作负载。未切换时跳过回滚。退出 Playbook 没有 patch 操作。
- 停止所有签发来源后，核对审计记录和最后可能的凭据过期时间。探针请求 900 秒，不能据此假定其他会话也只有 900 秒。确认旧会话全部过期，且没有其他组件、缓存或外部服务依赖此发布地址。脚本无法自动证明这两项事实。
- RHDP 已失联或到期时，只执行云端核对和撤信，保留证据并请平台管理员确认集群、域名回收状态。不得对新集群沿用旧的 kubeconfig 或 UUID。OSS 若仍保留，另行核验历史归属后再安排处理。

## 4. 清理专用对象（删除操作）

重新 inventory，核对 ACCOUNT、CLUSTER_ID、托管方式和每个目标。使用支持带 DeleteOptions 请求体的 oc。盘点后、开始清理前会再次检查两个 RAM 名称、Authentication UID、generation、spec 和生效 Issuer。此检查不构成跨系统锁。仅在原集群健康、无活动探针、已停止并发写入且确认专用托管可回收时执行。

```bash
"${EX[@]}" -e oidc_exit=inventory
"${EX[@]}" -e oidc_exit=cleanup -e "oidc_confirm=${CLUSTER_ID:?}" \
  -e "oidc_exit_confirm=cleanup/${ACCOUNT:?}/ocp-$CLUSTER_ID" \
  -e oidc_sessions_expired=true -e oidc_exclusive_hosting=true
"${EX[@]}" -e oidc_exit=inventory
```

- 集群仅处理 ocp-oidc-p1 内匹配标签的残余探针 Pod、probe 和 denied SA。Route 模式另处理 p1-issuer 的 Route、Service、Deployment 和 ConfigMap。按 UID 和 resourceVersion 有条件删除。外来对象、异常引用或并发冲突需先调查。Deployment 的受控子资源由集群回收。
- OSS 模式仅处理 ocp-UUID 下的 .well-known/openid-configuration 和 openid/v1/jwks。先对照目标 Discovery 与集群当前公钥，删除每个对象前还会重新读取其内容并与本轮盘点比较。密钥已轮换或内容不符时停止。RAM 与 OSS 的按名操作不提供本流程的 Kubernetes 版本保护，窗口内禁止并发变更。
- 保留 Namespace、Bucket、DNS、证书、其他对象、操作机、凭据和恢复材料。不要批量删除命名空间、前缀或共用域名。输入文件和敏感材料按站点流程归档或销毁。
- 每个对象单独删除并确认消失后才处理下一个。冲突或回读失败时停止，已完成的删除不会自动恢复。先重新 audit、inventory，核对仍存在的目标、排除并发写入后再继续。首次 changed 取决于实际残留数量。
- 再执行相同 cleanup，要求 changed=0、failed=0、unreachable=0。最终 inventory 的云端标记均为 false，kubernetes_targets 为空，OSS 模式 keys 也为空。保存时间、账号、UUID、提交、结果和例外项，再交由 RHDP 管理员完成释放。

## 5. 离线演练

从仓库根目录执行。所有创建、回滚和删除都使用临时目录中的模拟 CLI，测试同时覆盖中断续跑、拒绝越权和二次零变更。

```bash
env -i PATH="$PATH" HOME="$(mktemp -d)" ANSIBLE_REMOTE_TEMP="$(mktemp -d)" ANSIBLE_PIPELINING=True ansible-playbook -i localhost, ansible/tests/oidc.yml -e exit_test=true -e route_test=true
env -i PATH="$PATH" HOME="$(mktemp -d)" ANSIBLE_REMOTE_TEMP="$(mktemp -d)" ANSIBLE_PIPELINING=True ansible-playbook -i localhost, ansible/tests/oidc.yml -e exit_test=true -e route_test=false
```

## 内置镜像仓库的额外资源

默认保留镜像。使用[探针构建入口](OIDC-IMAGE.md)的独占实验环境，可在上述 Bash 会话中额外指定原 Build 全名与构建时保存的摘要文件。先检查没有其他工作负载或构建依赖此镜像。需要专用命名空间的 builds.build.openshift.io 和 imagestreams.image.openshift.io 的 get、delete 权限。下例中的 BUILD_NAME 和 IMAGE_FILE 分别为已复核的实际构建名与 probe-image.yml 路径。

```bash
IMG=(-e "oidc_exit_build=${BUILD_NAME:?}" -e @"${IMAGE_FILE:?}")
"${EX[@]}" -e oidc_exit=inventory "${IMG[@]}"
```

确认只涉及本次实验的专用 Build 和单标签 ImageStream。撤信、恢复、会话到期及上文所有清理前提成立后，运行以下命令两次，第二次要求 changed=0。

```bash
"${EX[@]}" -e oidc_exit=cleanup -e "oidc_confirm=${CLUSTER_ID:?}" \
  -e "oidc_exit_confirm=cleanup/${ACCOUNT:?}/ocp-$CLUSTER_ID" \
  -e oidc_sessions_expired=true -e oidc_exclusive_hosting=true "${IMG[@]}"
"${EX[@]}" -e oidc_exit=inventory "${IMG[@]}"
```

该选项是在原 cleanup 范围上额外清理镜像。指定镜像时，在本轮任何资源删除前先验证集群标签、输出目标、构建状态和摘要，再按 UID、resourceVersion 删除 Build 及 ImageStream。构建 Pod 由所属 Build 级联回收。最终要求 image_targets=0，并用 `oc -n ocp-oidc-p1 get builds,imagestreams,pods` 检查残留。不对镜像仓库执行全局垃圾回收。若同时部署 Route 和 OSS，两种配置分别盘点和清理，镜像选项只需随一种配置传入。

## 2026-12-30 RHDP 实机退出

北京时间 10:09–10:19，Srv-Down 使用第五次窗口的恢复快照。基础提交 3178edd，清理时另加载当时的内置构建退出任务。后续审查将镜像检查前移至清理前，该顺序另用离线场景验证。先撤信后回滚，清理前后均核对默认 Discovery、Authentication、JWKS、readyz 和控制平面。

| Ansible 阶段 | 首次 ok / changed | 复跑 ok / changed |
|---|---|---|
| OSS 专用角色和 Provider 撤信 | 16 / 2 | 5 / 0 |
| 第五次快照回滚 | 22 / 1 | 21 / 0 |
| OSS、两个 SA、专用 Build 与 ImageStream 清理 | 53 / 6 | 31 / 0 |
| Route、Service、Deployment、ConfigMap 清理 | 35 / 4 | 23 / 0 |

表中 failed 和 unreachable 均为 0。撤信前只读检查确认信任策略和零附加权限。撤信后首轮一小时 ActionTrail 查询的杭州全量结果达到分页上限，改为三个 20 分钟窗口后均翻完。两地仅观察到一次同名换票，核对专用角色、正例会话名、时间和 900 秒请求时长均一致。等到 10:16 后再清理。该判断仅适用于本次独占实验，不能据此推断其他环境的会话时长或审计完整性。

最终 audit 和两套 inventory 均为零变更。Role 和 Provider 不存在，专用 Kubernetes 目标和两个 OSS 键为空，image_targets=0，构建 Pod 和发布副本已回收。Authentication 11 → 12，UID、spec 与第 10 代基线一致。默认 Issuer 为 https://kubernetes.default.svc，JWKS 未变，34 个组件正常，ClusterVersion Failing=False。保留命名空间及默认 SA、Bucket、DNS 和私有恢复材料。未释放 RHDP 租约。
