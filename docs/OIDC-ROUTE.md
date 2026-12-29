# P1.4 / P1.5 · 用 OpenShift Route 托管 OIDC 文档

适用于独占、允许公开两个只读端点的公有云实验集群。CNV SNO 可用于验证身份链。不要在共享租户、已有其他自定义 Issuer 的集群或生产集群试验。RHDP 到期前必须解除 RAM 信任。Route 依赖本集群的 Ingress，控制面或路由故障会影响新会话。 运行 plan 前核对 [IMS 与 STS 接入点](OIDC-RAM.md#endpoints)。

| 阶段 | 入口 | 实际影响 |
|---|---|---|
| P1.5 准备 | p1-controller.yml | 仅在操作机创建独立目录、venv 和 Git 副本 |
| 只读预检 | identity-oidc.yml，默认 plan | 读取云账号、集群 UUID、Issuer、JWKS、Ingress 域名和 Route 名称 |
| 后续发布 | publish | 创建专用 Namespace、不可变 ConfigMap、Deployment、Service、HTTPS Route，并匿名回读两个文件。仅查询云身份，不改 RAM 或 Issuer |
| [P1.7 云端信任](OIDC-RAM.md) | prepare_ram | 只读检查已发布文档，核对证书，创建和验证 RAM Provider 与无业务权限的角色。无需切换 Issuer |
| 后续身份实验 | apply | 先复查托管，再创建 RAM 身份、按显式授权切换 Issuer 并测试 |
| 后续复验 | verify | 已切换的集群上检查托管及 RAM，创建并清理两个短期探针 |

首次检查运行到 **plan** 即停止。后续各阶段分别授权。安装、site-post、99 和原 OSS 默认路径保持独立。仅设置 openshift_route 时才使用 Route。应用端无需 OSS Bucket 或 OSS 授权。

## 准备独立操作机

从已检出 PR 分支的控制端仓库根目录执行。RHEL 需要 Git、Python 3.12（含 venv 和 ensurepip）、oc、curl、OpenSSL、可用的命名 aliyun Profile，以及访问 GitHub 和 Python 包镜像的网络。示例使用已核对主机指纹的 SSH 别名 srvdown。使用其他设备时更换别名。先核对当前提交属于远端 feat/oidc-infra-poc。

```bash
INVENTORY=$(mktemp)
printf '[p1_controller]\nsrvdown\n' > "$INVENTORY"
ANSIBLE_HOST_KEY_CHECKING=True ansible-playbook -i "$INVENTORY" \
  ansible/ops/p1-controller.yml -e "p1_revision=$(git rev-parse HEAD)"
```

[初始化 Playbook](../ansible/ops/p1-controller.yml) 使用远端用户的 ~/work/alibabacloud/oidc-p1。拒绝接管没有标记的已有根目录，Git 使用指定提交，不强制丢弃本地改动。重复执行同一入口更新副本。不会编辑系统 Python、shell 启动文件、原工作副本或默认 kubeconfig。命名 CLI Profile 仍从操作机已有配置读取，不要复制密钥。

## 在操作机运行只读计划

在新的 SSH 会话中执行，退出会话恢复原路径。已有独立 kubeconfig 和输入文件时直接跳到核对步骤。

```bash
cd ~/work/alibabacloud/oidc-p1
. ./activate
cd "$P1_HOME/alibaba-openshift/ansible"
ansible-playbook --version
aliyun version
```

首次连接时先从可信渠道将目标 API 的公共 CA 链保存到 $P1_HOME/auth/api-ca.pem，核对 API 地址。以下示例交互登录，不在命令行传入密码。为实验设置 API_URL，勿使用其他集群的默认上下文。

```bash
umask 077
oc login --kubeconfig "$KUBECONFIG" --certificate-authority="$P1_HOME/auth/api-ca.pem" \
  --username=admin "${API_URL:?set API_URL first}"
cp -n oidc-route.example.yml "$P1_HOME/state/route.yml"
```

按[示例](../ansible/oidc-route.example.yml)填写 route.yml。确认操作账号、UUID 和 kubeconfig 绝对路径。oidc_host 必须是默认 Ingress 域名下的单级主机名。使用具备读取所有 Route、Ingress、Authentication、ClusterVersion、Discovery、JWKS 权限的集群身份。仅查询账号时使用 GetCallerIdentity。plan 不验证镜像拉取、写权限、证书指纹或公网访问能力。

```bash
oc whoami --show-server
oc get clusterversion version -o jsonpath='{.spec.clusterID}{"\n"}'
oc get ingresses.config.openshift.io cluster -o jsonpath='{.spec.domain}{"\n"}'
oc get --raw /.well-known/openid-configuration
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \
  -e @"$P1_HOME/state/route.yml" -e oidc_action=plan
```

核对 action=plan、hosting=openshift_route、目标主机和 UUID，要求 changed=0、failed=0。重新登录时同样指定独立 kubeconfig。禁止在未激活隔离环境的终端直接运行 oc 变更。

## P1.6 独立发布窗口

仅在获得发布授权后执行。先将下方 CLUSTER_ID 改为与 plan 输出 cluster_id 一致的实际 UUID。本阶段需要创建、查询命名空间与其中的 ConfigMap、Deployment、Service、Route，以及观察 Deployment rollout 的权限。指定 oidc_publisher_image 为经核验且集群可拉取的 Nginx 镜像摘要。要求 nginx 在 PATH 上，支持任意非 root UID、只读根文件系统和 /tmp 临时卷。发布器不挂载 API Token。使用默认 Ingress 证书的 edge Route，不接受明文 HTTP。

```bash
CLUSTER_ID=11111111-1111-1111-1111-111111111111
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \
  -e @"$P1_HOME/state/route.yml" -e oidc_action=publish \
  -e "oidc_confirm=${CLUSTER_ID:?set reviewed cluster UUID}"
```

发布时禁止设置 oidc_change_issuer=true。检查两个地址的公网 HTTPS 200、JSON 内容和证书链，不允许重定向。用外部网络再次检查，其他路径应返回 404。先前空主机地址返回 503 不代表已发布。

```text
https://<oidc_host>/ocp-<ClusterID>/.well-known/openid-configuration
https://<oidc_host>/ocp-<ClusterID>/openid/v1/jwks
```

同名异主资源或配置漂移会阻止执行，不自动覆盖。发现签名密钥变化应先评估新旧 Token 过渡及缓存。禁止直接删除仍被信任的发布端点。publish 通过不代表阿里云已接受该证书或能访问 Route。

## 独立 RAM 准备

发布验收后按 [P1.7 指南](OIDC-RAM.md) 使用 prepare_ram。在本阶段不要运行 apply 或 verify。

## 后续换票和退出

仅在单独批准集群认证变更后，按 [P1 主指南](OIDC-P1.md) 准备探针镜像、CA 指纹和 RAM 权限。沿用本页 route.yml 路径，勿切回 OSS 示例。apply 和 verify 必须传入 oidc_image、oidc_ca_sha1、oidc_publisher_image 和确认 UUID。从默认 Issuer 切换还要求 apply 显式传入 oidc_change_issuer=true。SNO 的 API 可能短暂中断。平台不会自动撤销这些变更。

将探针镜像摘要填入 route.yml 的 oidc_image，保留 P1.7 的 ram-ca.yml。以下命令均在已激活的独立环境、仓库 ansible 目录执行，CLUSTER_ID 须重新核对。首次切换前确认原 Authentication 配置已备份，两个 SA 名称及命名空间归属清晰，已获得控制面变更授权。目标 Issuer 已配置时重跑 apply 应去掉最后一项授权参数。

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \
  -e @"$P1_HOME/state/route.yml" -e @"$P1_HOME/state/ram-ca.yml" \
  -e "oidc_confirm=${CLUSTER_ID:?set reviewed cluster UUID}" \
  -e oidc_action=apply -e oidc_change_issuer=true
```

只有切换成功、已有专用 SA 时才执行以下复验。它会检查当前 CA、RAM 和控制面，并创建及清理探针 Pod。验收要求见 [P1 主指南](OIDC-P1.md)。

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \
  -e @"$P1_HOME/state/route.yml" -e @"$P1_HOME/state/ram-ca.yml" \
  -e "oidc_confirm=${CLUSTER_ID:?set reviewed cluster UUID}" \
  -e oidc_action=verify -e oidc_change_issuer=false
```

RHDP 到期之前核对账号、UUID 和资源归属。先撤销专用 RAM 角色信任、移除不再使用的 Provider，等待旧会话过期。先恢复原 Issuer 并确认健康，或销毁实验集群，再回收无人依赖的发布端点。若仅做 publish 未建立信任，核对无外部依赖后，可按标签 oidc-p1-cluster 和名称 p1-issuer 核对并回收 Route、Service、Deployment、ConfigMap。不要整批删除共用命名空间。

## 隔离回归

从仓库根目录执行，使用模拟 CLI 和合成公钥，不连接云端。

```bash
env -i PATH="$PATH" HOME="$(mktemp -d)" ANSIBLE_REMOTE_TEMP="$(mktemp -d)" ANSIBLE_PIPELINING=True ansible-playbook -i localhost, ansible/tests/oidc.yml -e route_test=true
```
