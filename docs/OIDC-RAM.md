# P1.7 · 单独准备 RAM OIDC 信任

适用于已经发布的 [OpenShift Route](OIDC-ROUTE.md) 或已发布两个对象的 [OSS](OIDC-OSS.md)。使用同一个 Ansible 入口，显式选择 `oidc_action=prepare_ram`。本阶段创建云端信任关系，不修改 OpenShift Issuer、Namespace、Route 或 OSS，不创建 SA、Pod，不触发换票。若发布资源缺失，先返回托管阶段。禁止用 apply 代替本步骤。

**升级检查**　信任动作已与 [ACK RRSA](OIDC-RRSA-AUDIT.md) 对齐。旧角色先执行[定向迁移](OIDC-RAM.md#migrate-role)，再重新预检。

**退出入口**　使用 [P1.9 撤信与清理指南](OIDC-EXIT.md)。即便集群已离线也应先从独立操作机核对 RAM 信任。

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
- Provider 只接受该集群 HTTPS 地址和 sts.aliyuncs.com。角色只信任此 Provider，以 StringEquals 同时限制 oidc:iss、oidc:aud 和 oidc:sub。唯一主体为 system:serviceaccount:ocp-oidc-p1:probe，信任动作仅为 sts:AssumeRole，客户端调用 AssumeRoleWithOIDC。角色不得附加任何业务策略。
- 发布路径的写权限是信任边界。限制修改 Route、后端 Service、工作负载、ConfigMap、DNS、证书及专用 SA 的权限。在使用临时域名前明确回收人和到期时间。RAM 信任不会随 RHDP 自动到期。**到期或释放域名前须先解除 RAM 信任。**

## 先核对集群身份

prepare_ram、preflight、switch、apply 和 verify 均需要读取专用 Namespace 和 probe、denied 两个 ServiceAccount 的权限。已有对象必须带有与集群 UUID 匹配的 oidc-p1-cluster 标签，且未在删除中。prepare_ram 允许 SA 缺失，OSS 路径也允许命名空间缺失。此阶段不会创建它们。verify 要求三者已存在。不要通过给未知资源补标签来绕过检查。

## 准备 CA 文件

按 [阿里云 OpenSSL 指南](https://help.aliyun.com/zh/ram/obtain-oidc-idp-fingerprints-through-openssl) 核对 HTTPS 证书链及末张 CA 证书，在可信渠道独立复核指纹。不要把叶证书、JWT 公钥或未核对的网络结果直接作为信任输入。工具使用 OpenSSL 的 SNI、系统信任根和主机名校验，要求最后一张 PEM 的 Basic Constraints 包含 CA:TRUE 并核对 SHA-1 指纹。prepare_ram、preflight、switch、apply 和 verify 均执行此检查。操作机的 OpenSSL 需支持 x509 -ext basicConstraints。证书链变更时停下复核，不自动更新云端配置。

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

在 `$P1_HOME/state/ram-ca.yml` 保存一项 `oidc_ca_sha1`，值为带引号的 40 位十六进制字符串，不含冒号。不要写入凭据、变更许可或其他配置。保持 route.yml 的发布器镜像摘要与已部署值一致。本阶段无需探针镜像。OSS 模式使用同一独立操作机时，将下面的 `-e @"$P1_HOME/state/route.yml"` 替换为 `-e @oidc-p1.yml`。如果已在 oidc-p1.yml 中填入审核过的指纹，省略 ram-ca.yml 参数。OSS 也可在其他已配置好所需工具和命名 Profile 的控制机仓库 ansible 目录运行，确保 KUBECONFIG 和 oidc_kubeconfig 指向同一集群。

## 执行及验收

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \
  -e @"$P1_HOME/state/route.yml" -e @"$P1_HOME/state/ram-ca.yml" \
  -e oidc_action=prepare_ram -e oidc_change_issuer=false \
  -e "oidc_confirm=${CLUSTER_ID:?set reviewed cluster UUID}"
```

首次运行时 Provider 和 Role 均不存在预期 changed=2。若已有配置完全匹配的 Provider，仅缺角色，预期 changed=1。重复相同命令应为 changed=0。两次均须 failed=0、unreachable=0，且报告 RAM trust verified。Playbook 检查已发布文档、证书、账号和集群，再依次创建并回读 Provider 与角色，核对完整策略、零附加策略、Authentication UID、配置代次、配置值及实际 Issuer。身份准备通过不表示外部 JWT 已经签发，也不表示 STS 端到端验证成功。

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

同名漂移、孤立角色、额外信任主体或权限、未知错误均会阻止继续。已创建的云资源不会自动删除。部分完成时，先检查实际资源和归属再重跑。P1.7 到此停止。切换 Issuer 按 [P1.8 指南](OIDC-ISSUER.md) 安排单独的变更窗口，不能仅为测试而切换。退出时先撤销专用角色信任并移除无其他依赖的 Provider，再释放发布端点。不要删除共享资源。

## 2026-12-29 杭州 OSS 实机验收

Srv-Down 在 e1e03f6 上使用 [P1.10](OIDC-OSS.md) 发布的杭州 OSS 域名、同一集群前缀和独立的 OSS CA 文件，走 cn-hangzhou 的 ims.aliyuncs.com 公网入口。原 Route 的 CA 不能复用。两次执行上面的 prepare_ram，将两个输入分别换为 OSS 配置、审核后的 OSS CA 文件。首次 ok=50、changed=2，第二次 ok=48、changed=0。用相同输入执行 [P1.9 audit](OIDC-EXIT.md) 得到 ok=7、changed=0，三次 failed、unreachable 均为 0。

Provider 的 IssuerUrl 与 OSS Discovery 一致，ClientIds 只有 sts.aliyuncs.com，指纹与 OSS 链末端的交叉签名 GlobalSign Root R46 一致。角色只信任该 Provider，迁移前动作仅 sts:AssumeRoleWithOIDC。StringEquals 同时限制 oidc:iss 为该 OSS URL、oidc:aud 为 sts.aliyuncs.com、oidc:sub 为 system:serviceaccount:ocp-oidc-p1:probe。完整策略匹配，无附加策略。Authentication UID、spec 与代次 2 保持不变，生效值仍为 https://kubernetes.default.svc。未实测换票。

本次创建成功不能单独定位此前 Route 的 HTTP 500。域名、网络路径和证书链都发生了变化。两种托管模式按集群 UUID 共用 RAM 资源名，信任存在期间请使用 OSS 配置做审计和撤信，勿拿 Route 配置重建同名资源。RHDP 到期前先撤信，再处理托管对象。

<a id="migrate-role"></a>
## 旧版 P1 专用角色迁移

在 ansible 目录使用原配置、已复核的 CA 文件和集群 UUID。先核对 [RRSA 审计](OIDC-RRSA-AUDIT.md) 的 matches_except_action。确认没有其他操作者同时编辑角色。操作身份需能对这一角色调用 ram:UpdateRole，禁止给被扮演的角色附加权限。要求原 Provider、专用 Namespace 和两个带标签的 SA 已存在。首次部署仍用 prepare_ram。

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \
  -e @oidc-p1.yml -e @"$P1_HOME/state/ram-ca.yml" \
  -e oidc_action=migrate_role -e oidc_change_issuer=false \
  -e "oidc_confirm=${CLUSTER_ID:?set reviewed cluster UUID}"
```

使用 OSS 时指定 OSS 对应的 CA 文件。Route 按上文替换配置文件。仅完整旧策略允许将 sts:AssumeRoleWithOIDC 改为 sts:AssumeRole。迁移前后检查附加策略为空，更新前二次读取角色，更新后回读完整信任。首次迁移 changed=1，重复执行 changed=0。若漂移或回读失败，停止并重新审计。迁移不创建资源，不切换 Issuer。通过后重新运行 [P1.8 preflight](OIDC-ISSUER.md)。Issuer 回滚不撤销角色变更，退出时按 [P1.9](OIDC-EXIT.md) 单独撤信。
