# P1.7 · 单独准备 RAM OIDC 信任

适用于已经发布的 [OpenShift Route](OIDC-ROUTE.md) 或预置好两个对象的 [OSS](OIDC-P1.md)。使用同一个 Ansible 入口，显式选择 `oidc_action=prepare_ram`。本阶段创建云端信任关系，不修改 OpenShift Issuer、Namespace、Route 或 OSS，不创建 SA、Pod，不触发换票。若发布资源缺失，先返回托管阶段。禁止用 apply 代替本步骤。

<a id="endpoints"></a>
## IMS 与 STS 接入点

Route 和 OSS 共用以下设置。将四项写入同一个输入文件。旧文件省略时也使用下列默认值，STS 域名未设置时按所选地域生成公网地址。切换地域时同步更新显式填写的域名。先运行 plan 核对输出。plan 会通过 STS 核对账号，只显示 IMS 配置，不测试 IMS 连通性。

```yaml
oidc_ims_region: cn-hangzhou
oidc_ims_endpoint: ims.aliyuncs.com
oidc_sts_region: cn-wulanchabu
oidc_sts_endpoint: sts.cn-wulanchabu.aliyuncs.com
```

- [IMS](https://help.aliyun.com/zh/ram/developer-reference/api-ims-2019-08-15-endpoint) 固定杭州。控制机读写 OIDC Provider 时使用 HTTPS。仅在控制机能访问对应私网时选用 ims.vpc-proxy.aliyuncs.com。
- [STS](https://help.aliyun.com/zh/ram/developer-reference/api-sts-2015-04-01-endpoint) 用于控制机 GetCallerIdentity 及探针的换票和身份回查。按官方列表选择地域。乌兰察布私网地址为 sts-vpc.cn-wulanchabu.aliyuncs.com。控制机与探针共用该地址，两侧均需可达。RHDP 跨云实验优先使用公网。域名不带协议、端口或路径，私网失败不自动回退公网。
- OSS 的 oidc_region 仅用于 Bucket。RAM Role 仍由 ram 命令管理。JWT audience、ClientIds 和角色信任条件始终使用 sts.aliyuncs.com。

在控制机检查私网 DNS 和 HTTPS。NXDOMAIN 表示当前解析器找不到域名，应先核实 VPC 网络和 DNS。匿名请求收到 HTTP 400 只能说明 HTTP 服务有响应。不要跳过证书校验或写死解析地址。

```bash
getent ahosts ims.vpc-proxy.aliyuncs.com
curl --noproxy '*' --connect-timeout 5 --max-time 10 -sS -o /dev/null -w '%{http_code}\n' https://ims.vpc-proxy.aliyuncs.com/
```

## 资源范围和风险

- 每个集群使用一个专用 Provider `ocp-<UUID>` 和一个角色 `ocp-<UUID>-p1`。操作机命名 Profile 需有 ram:GetOIDCProvider、ram:CreateOIDCProvider、ram:GetRole、ram:CreateRole、ram:ListPoliciesForRole。OSS 模式还要读对应对象。仅允许指定账号和 Issuer，限制 RAM 角色资源范围。
- Provider 只接受该集群 HTTPS 地址和 sts.aliyuncs.com。角色只信任此 Provider，以 StringEquals 同时限制 oidc:iss、oidc:aud 和 oidc:sub。唯一主体为 system:serviceaccount:ocp-oidc-p1:probe，唯一操作为 sts:AssumeRoleWithOIDC。角色不得附加任何业务策略。
- 发布路径的写权限是信任边界。限制修改 Route、后端 Service、工作负载、ConfigMap、DNS、证书及专用 SA 的权限。在使用临时域名前明确回收人和到期时间。RAM 信任不会随 RHDP 自动到期。**到期或释放域名前须先解除 RAM 信任。**

## 准备 CA 文件

按 [阿里云 OpenSSL 指南](https://help.aliyun.com/zh/ram/obtain-oidc-idp-fingerprints-through-openssl) 核对 HTTPS 证书链及末张 CA 证书，在可信渠道独立复核指纹。不要把叶证书、JWT 公钥或未核对的网络结果直接作为信任输入。工具使用 OpenSSL 的 SNI、系统信任根和主机名校验，比较返回链中最后一张 PEM 的 SHA-1 指纹。证书链变更时停下复核，不自动更新云端配置。

在 Srv-Down 的新会话中进入独立环境，先从 route.yml 确认主机和 UUID，设置 OIDC_HOST 和 CLUSTER_ID。替换下面示例值。

```bash
cd ~/work/alibabacloud/oidc-p1
. ./activate
cd "$P1_HOME/alibaba-openshift/ansible"
OIDC_HOST=oidc-p1.apps.cluster.example.org
CLUSTER_ID=11111111-1111-1111-1111-111111111111
oc whoami --show-server
oc get clusterversion version -o jsonpath='{.spec.clusterID}{"\n"}'
oc get --raw /.well-known/openid-configuration | jq -r .issuer
openssl s_client -connect "$OIDC_HOST:443" -servername "$OIDC_HOST" \
  -verify_hostname "$OIDC_HOST" -verify_return_error -showcerts </dev/null
```

在 `$P1_HOME/state/ram-ca.yml` 保存一项 `oidc_ca_sha1`，值为带引号的 40 位十六进制字符串，不含冒号。不要写入凭据、变更许可或其他配置。保持 route.yml 的发布器镜像摘要与已部署值一致。本阶段无需探针镜像。OSS 模式将下面的 route.yml 参数替换成已核对的 OSS 输入文件。

## 执行及验收

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \
  -e @"$P1_HOME/state/route.yml" -e @"$P1_HOME/state/ram-ca.yml" \
  -e oidc_action=prepare_ram -e oidc_change_issuer=false \
  -e "oidc_confirm=${CLUSTER_ID:?set reviewed cluster UUID}"
```

首次运行在两者均不存在时预期 changed=2。重复相同命令应为 changed=0。两次均须 failed=0、unreachable=0，且报告 RAM trust verified。Playbook 检查已发布文档、证书、账号和集群，再依次创建并回读 Provider 与角色，核对完整策略、零附加策略、集群认证配置代次和实际 Issuer。身份准备通过不表示外部 JWT 已经签发，也不表示 STS 端到端验证成功。

只读复查可使用以下命令。将 PROFILE 设为与输入文件完全相同的 Profile 名称。输出含账号标识，仅保留在受限目录。

```bash
PROFILE=ocp-identity-admin
IMS_ENDPOINT=ims.aliyuncs.com  # 与输入文件保持一致
aliyun ims GetOIDCProvider --OIDCProviderName "ocp-$CLUSTER_ID" \
  --region cn-hangzhou --endpoint "$IMS_ENDPOINT" --secure --profile "$PROFILE"
aliyun ram GetRole --RoleName "ocp-$CLUSTER_ID-p1" --profile "$PROFILE"
aliyun ram ListPoliciesForRole --RoleName "ocp-$CLUSTER_ID-p1" --profile "$PROFILE"
oc get --raw /.well-known/openid-configuration | jq -r .issuer
```

同名漂移、孤立角色、额外信任主体或权限、未知错误均会阻止继续。已创建的云资源不会自动删除。部分完成时，先检查实际资源和归属再重跑。P1.7 到此停止。切换 Issuer 需要单独的变更窗口，不能仅为测试而切换。退出时先撤销专用角色信任并移除无其他依赖的 Provider，再释放发布端点。不要删除共享资源。
