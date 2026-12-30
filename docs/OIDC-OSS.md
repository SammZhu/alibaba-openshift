# P1.10 独立发布至 OSS

仅在独占公有云实验环境使用。从仓库 ansible 目录执行。保留已有 [Route](OIDC-ROUTE.md) 的输入文件和服务。两端可同时公开相同公钥，各自 Discovery 中的 issuer 和 jwks_uri 必须指向各自端点。发布不会让集群开始签发新 Issuer 的 Token，也不创建 RAM 信任。

## 输入与权限

按 [主指南](OIDC-P1.md) 准备 CLI、命名 Profile、独立 kubeconfig 和真实 UUID。复制一次 `cp -n oidc-p1.example.yml oidc-p1.yml`，填入账号字符串、Profile、绝对 kubeconfig 路径和集群 UUID。publish 只读取集群 ID、Authentication、Discovery、JWKS 和调用者身份，不需要镜像或 CA 指纹。两种选择如下。

- 已预置私有 Bucket 与专属 HTTPS 域名时，保留默认 oidc_oss_bootstrap 为 false，配置桶名、地域、域名及两条精确路径的匿名 GET 权限。只需对应对象的 GetObject、PutObject。不会配置 ACL。
- 新建杭州实验桶时，替换文件中对应字段为下列配置。把 UUID 替换为同一个实际值。仅在确认允许公开两份文档且接受存储、访问成本后启用。不要用于共享桶。

```yaml
oidc_hosting_mode: oss
oidc_region: cn-hangzhou
oidc_oss_bootstrap: true
oidc_bucket: ocp-p1-UUID
oidc_host: ocp-p1-UUID.oss-cn-hangzhou.aliyuncs.com
```

专用桶另需 GetBucketInfo、PutBucket、GetBucketVersioning、GetBucketPolicy、ListObjects、PutBucketPublicAccessBlock 和对象 ACL 写权限。账号级阻止公共访问必须由管理员评估，Playbook 不修改它。仅 publish 可创建缺失桶。校验归属、地域、私有 ACL、无版本及无桶策略。新桶默认阻止公共访问时，确认空桶后关闭该桶的阻止公共访问，保留私有 ACL。若创建后中断，人工核实是本次新桶后才可临时填入带引号的 oidc_oss_resume_created，值为 GetBucketInfo 返回的精确 CreationDate。成功后移除此字段。不要对其他桶使用恢复参数。

## 发布与验收

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml -e @oidc-p1.yml -e oidc_action=plan
# 与 plan 核对后替换 UUID
CLUSTER_ID='UUID'
for run in 1 2; do
  ansible-playbook -i inventory.yml playbooks/identity-oidc.yml -e @oidc-p1.yml \
    -e oidc_action=publish -e oidc_confirm="$CLUSTER_ID" || break
done
```

仅创建缺失的 ocp-UUID/openid/v1/jwks 和 ocp-UUID/.well-known/openid-configuration。新建桶模式为两个对象显式设置 public-read、no-cache。禁止覆盖，匿名 HTTPS 读回必须为 200 且 JSON 与预期完全一致。复跑应 changed=0、failed=0。发现漂移、拒绝访问或默认域名不能匿名访问时停止，检查托管方式和密钥轮换，勿放宽整个桶的 ACL。

已有同一集群 Route 时，将下方值换为其实际主机名，不含协议或路径。

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc-compare.yml \
  -e @oidc-p1.yml -e oidc_route_host=oidc-p1.apps.cluster.example.org
```

对照入口要求 OSS 匿名列举返回 403。OpenSSL 校验两端主机名和证书链。curl 不走显式代理，每轮交替访问两端两个路径，共五轮。时间为自请求开始累计秒数，TLS 握手用 time_appconnect 减 time_connect。各端十次请求汇总。

## 2026-12-29 实测

在既有 RHEL 8 Srv-Down 经 Ansible 本地连接测量，未新建 ECS，未确认操作机所属云。首次建桶后遇到默认公共访问阻止，核对空桶及创建时间后续跑，调整该桶限制并写入两个对象，复跑零变更。匿名列举 403，JWKS 与集群一致，OSS 证书链经 GlobalSign GCC R46 OV TLS CA 2025 到 GlobalSign Root R46，Route 经 WR1 到 GTS Root R1。

| 端点 | HTTP 200 | DNS 中位 ms | TLS 中位 ms | 总耗时中位 / 最大 ms |
|---|---:|---:|---:|---:|
| 杭州 OSS | 10/10 | 1.2 | 67.4 | 128.0 / 141.6 |
| RHDP Route | 10/10 | 1.1 | 796.0 | 1008.1 / 2403.9 |

结果只代表该操作机，不能确认 IMS 超时原因。测速阶段未创建 RAM。随后 [OSS 身份准备和复跑](OIDC-RAM.md) 已通过。独立的[第五次窗口](OIDC-ISSUER.md#window-5)完成换票验收，之后已撤信、恢复和清理。不能直接复用 Route 指纹。双端并存时按 [退出指南](OIDC-EXIT.md) 分别盘点，使用实际信任对应的输入撤信。清理对象不会删除桶或恢复桶级阻止公共访问，退出时由管理员核实空桶、恢复阻止公共访问或删除专用空桶。
