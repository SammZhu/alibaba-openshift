# P1 · 在独立 OpenShift 集群验证 RAM OIDC

本页以默认 OSS 模式为例。使用 [OpenShift Route 和独立操作机](OIDC-ROUTE.md) 时请改用 Route 输入文件，无需 OSS。两种模式都可以只执行 plan。若 Discovery 和 JWKS 已发布，可按 [P1.7 独立 RAM 准备](OIDC-RAM.md) 运行 prepare_ram，不修改 Issuer。

[第五次实测](OIDC-ISSUER.md#window-5) 正反例通过。反例 401 精确分类为 TRUST_PERMISSION_DENIED，随后已完成 [P1.9 退出](OIDC-EXIT.md)，恢复默认 Issuer。

**升级检查**　信任动作已与 [ACK RRSA](OIDC-RRSA-AUDIT.md) 对齐。旧角色先执行[定向迁移](OIDC-RAM.md#migrate-role)，再重新预检。

**退出入口**　使用 [P1.9 撤信与清理指南](OIDC-EXIT.md)。即便集群已离线也应先从独立操作机核对 RAM 信任。

适用于公有云 External Platform 或独占 RHDP 测试集群。仓库安装路径在 07 完成后运行，已有 RHDP 集群无需重跑安装。控制平面健康后，从可直接访问 API 的操作机执行。独立入口为 [identity-oidc.yml](../ansible/playbooks/identity-oidc.yml)，不导入 site、site-post 或 99。与安装身份的 AssumeRole、AEVP 离线换票、Apsara 和业务组件迁移分开。 运行 plan 前核对 [IMS 与 STS 接入点](OIDC-RAM.md#endpoints)。

**switch 和 apply 可能修改整个集群的 ServiceAccount Issuer，触发控制平面滚动更新。** 仅使用可重建的测试集群。首次变更前保存原 Authentication 配置和集群恢复资料，盘点依赖旧 Issuer 的外部系统。已有其他自定义 Issuer 时会停止。不要在共享集群或生产集群试跑。Route 已完成独立集群发布检查。杭州 OSS 路径已验证 STS 正反例。未对 Route 完成相同的换票验收。

## 1. 准备实验资源

- 使用 ansible-core 2.18、oc、curl、OpenSSL 和支持 [ossutil 2.0](https://help.aliyun.com/zh/cli/use-alibaba-cloud-cli-to-manage-oss-data) 的阿里云 CLI（至少 3.0.304）。操作机配置独立命名 Profile，设置默认地域并使用 JSON 输出。确认 ims、ram、sts 和 ossutil 均使用同一账号。操作机需要能读取集群状态、修补 Authentication、创建专用命名空间与 SA、创建和删除 Pod 并读取日志。
- 在专用测试账号中为操作机准备 RAM 权限，按需允许 GetOIDCProvider、CreateOIDCProvider、GetRole、CreateRole、ListPoliciesForRole。将 OSS GetObject、PutObject 限制到下文的两个对象。对象不存在时需能区分 NoSuchKey 和 AccessDenied。以下为预置桶模式。若需新建专用桶请改用 [P1.10](OIDC-OSS.md)。预置模式的配套资源由管理员预置，Playbook 不创建 Bucket、不修改 DNS、ACL、证书、账号权限或现有角色。
- 准备独立的非版本化 OSS Bucket、专属 HTTPS 域名和有效证书。域名直接映射到 Bucket 根目录。只允许匿名 GET 下列两个路径，禁止公共写入、目录列举、重定向和内容改写。避免缓存旧密钥。确认阿里云 STS 能访问该域名。按 [RAM OIDC 文档](https://help.aliyun.com/zh/ram/manage-an-oidc-idp) 独立核对 CA 证书指纹，填写 40 位十六进制 SHA-1。不要填叶证书指纹或 JWT 公钥。
- API Server 需使用 RS256。每个实验集群独占一个前缀，禁止复用已销毁集群的发布路径。能写入 JWKS 的主体可以影响身份信任，禁止向探针授权写入。

以集群 UUID 为 CLUSTER_ID，对外发布以下文档。仅包含 Discovery 和公钥，签名私钥留在集群内。

```text
https://<oidc_host>/ocp-<CLUSTER_ID>/.well-known/openid-configuration
https://<oidc_host>/ocp-<CLUSTER_ID>/openid/v1/jwks
```

## 2. 准备探针镜像和输入

从仓库根目录进入 ansible，后续云端命令都在该目录执行。先设置 KUBECONFIG 指向实验集群。P1 不读取默认 kubeconfig。

```bash
cd ansible
cp -n oidc-p1.example.yml oidc-p1.yml
oc --kubeconfig "$KUBECONFIG" get clusterversion version -o jsonpath='{.spec.clusterID}{"\n"}'
oc --kubeconfig "$KUBECONFIG" get authentication.config.openshift.io cluster -o yaml
oc --kubeconfig "$KUBECONFIG" get clusteroperator kube-apiserver
# 与输入文件中的 STS 地域、域名和 Profile 保持一致
aliyun sts GetCallerIdentity --region cn-wulanchabu --endpoint sts.cn-wulanchabu.aliyuncs.com --secure --profile ocp-identity-admin
```

已有带集群标签的专用命名空间时优先按 [Ansible 内置仓库构建指南](OIDC-IMAGE.md) 生成 probe-image.yml。以下为外部镜像或手动构建参考。

若已有内部预构建镜像，核对 [依赖清单](../ansible/files/oidc/requirements.txt) 后直接使用摘要。否则在与节点架构一致的构建机使用下列镜像准备命令，将 IMAGE 改成有发布权限的实验仓库地址。镜像需要允许 OpenShift 任意非 root UID 运行 Python，命名空间需要能够拉取镜像。

```bash
IMAGE=registry.example.com/lab/oidc-probe:p1
podman build -t "$IMAGE" files/oidc
podman push --digestfile /tmp/oidc-p1.digest "$IMAGE"
cat /tmp/oidc-p1.digest
```

编辑已被 Git 忽略的 `oidc-p1.yml`，替换全部示例值。使用绝对 kubeconfig 路径、字符串账号 ID、实际 UUID、Bucket 地域和 `registry.example.com/lab/oidc-probe@sha256:...`。不要把 AK、SK、JWT 或 kubeconfig 内容写入该文件。镜像提供 SDK 和 cryptography，Ansible 将仓库内的探针作为 Pod 命令传入。

## 3. 分阶段执行

OSS 支持 [独立 publish 与杭州专用桶](OIDC-OSS.md)。若仅授权 prepare_ram，必须先由托管方预置上述两个对象。JWKS 的 JSON 内容须与该集群 `oc --kubeconfig "$KUBECONFIG" get --raw /openid/v1/jwks` 的结果一致。Discovery 按以下模板替换主机名和 UUID，不要直接复制仍使用默认 Issuer 的集群 Discovery。Playbook 对两份公网 JSON 做全量比较，额外字段也会导致失败。预置后按 [独立 RAM 指南](OIDC-RAM.md) 执行 prepare_ram。

```json
{
  "issuer": "https://<oidc_host>/ocp-<CLUSTER_ID>",
  "jwks_uri": "https://<oidc_host>/ocp-<CLUSTER_ID>/openid/v1/jwks",
  "response_types_supported": ["id_token"],
  "subject_types_supported": ["public"],
  "id_token_signing_alg_values_supported": ["RS256"]
}
```

默认 plan 读取集群 UUID、操作机账号、当前 Issuer、Discovery 和 JWKS，展示目标信任。不会写资源，也不会预先验证所有写权限。不要使用 --check、--start-at-task 或跳过前置任务。

```bash
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml -e @oidc-p1.yml
```

核对集群、账号、域名、前缀和信任策略。分阶段路径先按 P1.7 核对已预置的托管文档并准备 RAM，再按 [P1.8 指南](OIDC-ISSUER.md) 运行 preflight、获批后的 switch、verify 和独立回滚。P1.7 未通过时停止。

### 可选的一次性联合入口

只有获批同时发布 OSS、创建 RAM 和修改认证配置时才使用 apply。它不要求已完成 P1.7。先完成 P1.8 窗口和恢复准备，替换 UUID。仅首次从默认 Issuer 切换需要变更许可和新的仓库外快照路径。

```bash
CLUSTER_ID=11111111-1111-1111-1111-111111111111
umask 077
WINDOW=$(mktemp -d "$HOME/oidc-window.XXXXXXXX")
SNAPSHOT="${WINDOW:?}/baseline.json"
printf '%s\n' "$SNAPSHOT"
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml -e @oidc-p1.yml \
  -e oidc_action=apply -e oidc_confirm="$CLUSTER_ID" \
  -e "oidc_snapshot=$SNAPSHOT" -e oidc_change_issuer=true
```

首次 apply 检查控制面和名称归属，保存并回读恢复快照、发布缺失对象、匿名 HTTPS 回读、创建并复查 RAM Provider 与角色、创建专用 SA、变更 Issuer、检查控制面和公钥、运行双探针。部分失败时先核对现场。若切换后验收失败，保留原快照，按[回滚指南](OIDC-ISSUER.md)及时恢复。verify 会再次发起换票，不能替代回滚。不要并发变更密钥或角色。

## 4. 验收和退出

- 应同时看到 `probe VERIFIED` 和 `denied DENIED`，且 Play recap 无失败。两个 Pod 均禁用默认 API Token，只投射受众为 sts.aliyuncs.com 的 3600 秒 Token。仅允许 system:serviceaccount:ocp-oidc-p1:probe 担任 ocp-<CLUSTER_ID>-p1 角色。角色没有业务策略。
- 正例匿名调用 [AssumeRoleWithOIDC](https://help.aliyun.com/zh/ram/developer-reference/api-sts-2015-04-01-assumerolewithoidc)，使用换得的 900 秒临时凭证调用 GetCallerIdentity，校验账号、角色和会话。两个 Pod 均须在换票前通过[本地验签和 Claims 检查](OIDC-ISSUER.md#本地验签和反例分类)。反例使用同一命名空间的 denied SA，只有明确的权限拒绝才通过。超时、镜像失败或未知错误不算通过。通过 ActionTrail 核对换票记录。不要收集原始 JWT、STS 响应或带令牌的请求 URL。
- 真实实验应另做一次错误账号和错误 CA 指纹复验，确认被阻止。签名密钥变化时停止实验，检查新旧公钥、缓存和信任关系，不要直接覆盖线上 JWKS。P1 不承担自动轮换、三小时续期或 ECS/OSS 业务访问验收。
- 探针在 always 阶段尝试清理。实验结束先 audit 和 revoke，按需单独回滚，核实旧会话到期后再执行 cleanup。仅回收专用对象，保留 Namespace、Bucket 和 DNS。安装卸载入口 99 不执行 P1.9。

## 5. 离线回归

另开终端，从仓库根目录运行。SDK 测试需先在隔离的 Python 环境安装依赖。模拟 CLI 不访问实际集群和阿里云。SDK 测试在 HTTP 传输层注入合成响应，核对原始服务码、HTTP 状态、RequestId、凭据脱敏及拒绝判定，详见 [探针诊断](OIDC-ISSUER.md#探针脱敏诊断)。没有外网时请使用已安装下列依赖的测试环境或本地 wheel 缓存。

```bash
env -i PATH="$PATH" HOME="$(mktemp -d)" ANSIBLE_REMOTE_TEMP="$(mktemp -d)" ANSIBLE_PIPELINING=True ansible-playbook -i localhost, ansible/tests/oidc.yml
env -i PATH="$PATH" HOME="$(mktemp -d)" ANSIBLE_REMOTE_TEMP="$(mktemp -d)" ANSIBLE_PIPELINING=True ansible-playbook -i localhost, ansible/tests/oidc.yml -e route_test=true
TEST_VENV=$(mktemp -d)
python3 -m venv "$TEST_VENV"
"$TEST_VENV"/bin/python -m pip install -r ansible/files/oidc/requirements.txt
"$TEST_VENV"/bin/python -B ansible/tests/oidc/test_probe.py
"$TEST_VENV"/bin/python -B ansible/tests/oidc/test_trail.py
"$TEST_VENV"/bin/python -B ansible/tests/oidc/test_guides.py
```
