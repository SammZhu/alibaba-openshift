# P1.8 · 杭州 OSS 与 ACK RRSA 只读对照

**结论**　2026-12-29 在 Srv-Down 回读的 RAM 角色信任语句与 ACK 的单一 ServiceAccount 模板仅有一处差异。ACK 的信任策略 Action 是 `sts:AssumeRole`，当前 P1 和云端角色为 `sts:AssumeRoleWithOIDC`。客户端应继续调用 `AssumeRoleWithOIDC`。这是当前优先排查项，尚未通过变更后换票确认因果。本次没有修改信任、业务权限或 Issuer。

[阿里云 ACK RRSA 指南](https://help.aliyun.com/zh/ack/ack-managed-and-ack-dedicated/user-guide/use-rrsa-to-authorize-pods-to-access-different-cloud-services)与 [RAM 角色配置说明](https://help.aliyun.com/zh/ram/user-guide/create-a-ram-role-for-a-trusted-idp)区分了信任策略和客户端操作。对照 ack-ram-tool 提交 `e1845d6` 的 [角色关联入口](https://github.com/AliyunContainerService/ack-ram-tool/blob/e1845d680c711c6ed7643d53fba01576573f9b1b/pkg/ctl/rrsa/associaterole/associaterole.go#L82-L111)、[策略生成器](https://github.com/AliyunContainerService/ack-ram-tool/blob/e1845d680c711c6ed7643d53fba01576573f9b1b/pkg/types/ram.go#L88-L119) 和 [实际 STS 调用](https://github.com/AliyunContainerService/ack-ram-tool/blob/e1845d680c711c6ed7643d53fba01576573f9b1b/pkg/credentials/oidctoken/oidctoken.go#L140-L166)。此处使用精确主体分支，不使用通配符。

## 地域与受众

- [IMS 接入点](https://help.aliyun.com/zh/ram/developer-reference/api-ims-2019-08-15-endpoint)为杭州。杭州 OSS 是发布 Discovery 和 JWKS 的位置。Provider ARN 和角色 ARN 的地域段为空，两者及操作机身份经核对属于同一账号。
- [STS 接入点](https://help.aliyun.com/zh/ram/developer-reference/api-sts-2015-04-01-endpoint)列有杭州和乌兰察布。ACK 明确区分令牌受众和 STS 服务域名。不要将 `oidc:aud`、ClientIds 或投射 audience 改成区域域名。没有发现必须与注册接入点同地域的要求。
- [ack-ram-tool 命令行](https://github.com/AliyunContainerService/ack-ram-tool/blob/e1845d680c711c6ed7643d53fba01576573f9b1b/pkg/ctl/rrsa/assumerole/assumerole.go#L53-L60)对中国内地公网默认走[通用 STS 域名](https://github.com/AliyunContainerService/ack-ram-tool/blob/e1845d680c711c6ed7643d53fba01576573f9b1b/pkg/openapi/client.go#L20)。这与 P1 指定区域端点有区别，不能据此推断区域端点无效。
- 本次仅以操作机命名 Profile 分别调用两地 GetCallerIdentity，均确认同一账号。两次读取同一杭州 IMS Provider 和同一角色。未从 Pod 发起跨地域换票，不能排除特定端点或当时的服务端问题。

## 只读复验

仅适用于当前杭州 OSS 专用域名和两个专用 SA 均已存在的实验环境。使用 Ansible 2.18、oc、curl 和已配置的命名 Profile。只需读取集群身份、Authentication、公开 Discovery、指定 SA 元数据、调用者身份、指定 Provider 和 Role。使用与实际部署相同的私有 OSS 输入。从 Srv-Down 的 Bash 会话执行。

```bash
cd ~/work/alibabacloud/oidc-p1
. ./activate
cd "$P1_HOME/alibaba-openshift/ansible"
INPUT="$P1_HOME/state/p110/oss.yml"
for region in cn-wulanchabu cn-hangzhou; do
  ansible-playbook -i inventory.yml playbooks/identity-oidc-rrsa-audit.yml \
    -e @"${INPUT:?}" -e "oidc_sts_region=$region" \
    -e "oidc_sts_endpoint=sts.$region.aliyuncs.com" || break
done
```

这是诊断报告。failed=0 表示读取和比对成功，须另看 matches_ack。该入口不使用 p1_trust 生成 ACK 参考值，不调用 TokenRequest、TokenReview、换票或写接口。它读取仓库探针模板的接线和真实 SA 元数据，不读 Secret 或已删除 Pod 的令牌。

## 实测与证据边界

两地对照各 ok=8 changed=0 failed=0。既有 P1.9 audit 为 ok=7，P1.8 preflight 为 ok=52，均无变更。这两个入口以同一份 P1 策略为基准，可发现配置漂移，不能证明策略与 RRSA 一致。对照报告为 matches_ack=false、matches_except_action=true。后者只在内存中比较。

| 核对点 | 证据 |
|---|---|
| Effect、Principal | Allow，Federated 仅指定当前 Provider ARN，两个 ARN 与探针引用一致 |
| oidc:iss | StringEquals 精确匹配 OSS Discovery 的 issuer 与 Provider.IssuerUrl。回滚后当前默认 Issuer 与其不符，符合回滚预期，generation=8 |
| oidc:aud | ClientIds、投射请求、StringEquals 条件同为 sts.aliyuncs.com。按 [Kubernetes 投射令牌示例](https://kubernetes.io/docs/tasks/configure-pod-container/configure-service-account/#serviceaccount-token-volume-projection)，JWT aud 可为数组，预期包含该值。ACK 模板仍使用标量字符串条件 |
| oidc:sub | 由实际 SA 的命名空间和名称推导。system:serviceaccount:ocp-oidc-p1:probe 匹配，denied 不匹配。没有执行拒绝换票 |
| 历史 Claims | 上次 Pod 已删除，未保存 JWT。无法还原当次实际 iss、aud、sub、iat、exp、kid，不能声称完成逐字段令牌验证 |

[STS 错误码表](https://help.aliyun.com/zh/ram/developer-reference/api-sts-2015-04-01-errorcodes)为 HTTP 401 AuthenticationFail.NoPermission 同时列出无权限和找不到对应 OIDC Provider 两种含义。当前 Provider 存在不能证明历史请求的解析结果。可向售后提供私有报告中的 RequestId，并请其确认 Provider 解析、实际授权动作及条件匹配结果。不要提交令牌、凭据、请求 URL 或原始响应。

下一次单独授权后，建议仅替换专用角色信任语句的 Action，同步调整 P1 模板、模拟断言、审计及撤信的旧策略兼容处理。保留原 Principal、三项精确条件、零附加策略和乌兰察布端点，避免同时改变多个变量。不能直接更改共享模板后假设已有角色会自动更新。当前流程遇到策略漂移会停止。不得将该 401 当作反例验收通过。
