# P1 探针运行时镜像与正式预检

适用于已有 ocp-oidc-p1 实验命名空间的 OpenShift 集群。需要与集群 UUID 匹配的 oidc-p1-cluster 标签、标准内置仓库、builder SA、Docker 策略构建权限、创建及读取 Build 和 ImageStream 的权限、读取 ImageStreamTag 的权限，以及构建节点访问 Docker Hub 和 PyPI 的能力。仅有 OSS 且尚无该命名空间时使用 [已有或外部构建镜像](OIDC-P1.md)。此入口不创建命名空间，不开放仓库 Route。

## 从 Srv-Down 的 Bash 执行

使用原 P1.10 私有输入和独立 OSS CA。其他控制机需替换为自己的控制目录及输入路径。先核对账号、集群与目录归属，再把 UUID 改为已核对的值。禁止将外部提供的非可信构建文件提交给 builder。

```bash
cd ~/work/alibabacloud/oidc-p1
. ./activate
cd "$P1_HOME/alibaba-openshift/ansible"
STATE="$P1_HOME/state/p110"
INPUT="$STATE/oss.yml"
CLUSTER_ID=11111111-1111-1111-1111-111111111111
oc whoami --show-server
oc get clusterversion version -o jsonpath='{.spec.clusterID}{"\n"}'
ansible-playbook -i inventory.yml playbooks/identity-oidc-image.yml \
  -e @"${INPUT:?}" -e "oidc_confirm=${CLUSTER_ID:?}" \
  -e "oidc_image_file=${STATE:?}/probe-image.yml"
```

构建输入来自 files/oidc/Containerfile 和 requirements.txt。Playbook 内联依赖清单，不上传整个仓库。镜像提供 Python 与 SDK，探针程序由探针 Pod 命令传入。Build 在集群执行，Srv-Down 负责编排。首次创建 p1-sts-probe ImageStream、按配方哈希命名的 Build 及操作机上的 0600 摘要文件。检查 Build 完成状态、源配方、归属及输出，核对 ImageStreamTag 的摘要。只引用内置仓库的不可变摘要。

相同输入复跑复用已有 Build，预期 changed=0。配方哈希不追踪上游浮动基础镜像或间接依赖变化。已有失败 Build 不会被自动替换，先用 oc -n ocp-oidc-p1 logs build/实际名称 排查。已有不同摘要的文件不会覆盖，新版本使用另一个私有目录下的 probe-image.yml 并审核后引用。P1.9 默认保留这些资源。独占环境可按[镜像清理指南](OIDC-EXIT.md#内置镜像仓库的额外资源)显式指定 oidc_exit_build 和原镜像摘要文件。

## 原版只读预检

```bash
CA_ARGS=(-e @"$STATE/oss-ca.yml" -e @"$STATE/probe-image.yml")
ansible-playbook -i inventory.yml playbooks/identity-oidc.yml \
  -e @"${INPUT:?}" "${CA_ARGS[@]}" -e oidc_action=preflight \
  -e oidc_change_issuer=false -e "oidc_confirm=${CLUSTER_ID:?}"
```

也可将审核后的 oidc_image 值写入对应私有输入文件。后续 switch 和 verify 同样需要镜像引用。只有另行批准后才能进入 [变更窗口](OIDC-ISSUER.md)。

## 2026-12-29 实测

RHDP 4.20.51，单节点 amd64，杭州 OSS。Build p1-sts-probe-21f26157afeb9dd8 完成，首次 ok=11 changed=3，复跑 ok=9 changed=0。两次 failed=0。以下摘要仅属于该实验集群。

```text
image-registry.openshift-image-registry.svc:5000/ocp-oidc-p1/p1-sts-probe@sha256:36083df112020f351ec3dddda2ef848233124292924b91056f3b2222df526efc
```

使用原版 preflight 得到 ok=52 changed=0 failed=0 unreachable=0。Authentication UID、spec、generation 2 保持不变，实际 Issuer 仍为 https://kubernetes.default.svc。未创建 probe 或 denied SA。预检不运行探针。首次切换时正例失败。[第五次窗口](OIDC-ISSUER.md#window-5)已通过 STS 正反例。该 Build 和 ImageStream 在 P1.9 已删除，历史摘要仅用于记录，重建后使用新文件核对实际摘要。
