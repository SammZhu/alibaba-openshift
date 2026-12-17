# 组合版本、CSI 变更与退役

## 安装和版本核对

部署仓库的 Git 提交和该提交的 [images.yml](../ansible/vars/images.yml) 一起标识组合。
本次沿用 CAPA v0.1.26，将 CSI Operator 从 v0.1.15 升级至 v0.1.16。
CSI 分阶段回收工作负载、驱动注册和归属本实例的类，卸载时再回收共享权限。
[发布流水线](https://github.com/SammZhu/alibaba-cloud-csi-operator/actions/runs/49753697948)
使用下表的源码提交构建镜像。[回填摘要的 CSV](https://github.com/SammZhu/alibaba-cloud-csi-operator/commit/541ff09888d3cdf5b92f051d59e6eb4b70cfca73)
用于核对 Bundle。版本锁始终选择标签对应的源码提交。
CAPA 创建前保存基础设施归属，接管和删除前交叉核对实例 ID、机器 UID、集群 UID、命名空间及已配置的网络。
安装端的身份登记和销毁保护由安装仓库提供。两端均升级后再进行扩缩容和销毁演练。
公有云按正式标签对应的 linux/amd64 摘要取镜像。专有云按相同提交重建，分别使用 `capa_apsara_sha` 和 `csi_apsara_sha`。
CSI 插件 v1.35.3、CCM v2.14.0 和 08a 部署的 CAPI Core v1.12.7 保持不变。
当前组合的[公有云和 Apsara 实机验收](PLATFORM-REGRESSION.md)待补，旧版本记录见[兼容矩阵](COMPATIBILITY-MATRIX.md)。

| Quay 镜像（linux/amd64） | 发布提交 | 镜像摘要 |
|---|---|---|
| [`openshift-capi-alicloud:v0.1.26`](https://quay.io/repository/samzhu/openshift-capi-alicloud?tab=tags) | [`d7c3e779f02b`](https://github.com/SammZhu/openshift-capi-alicloud/commit/d7c3e779f02b1e78f9741e9726fb0f810fbdca95) | `sha256:63e637b83b3261de9ac0b88503f4f814fa56b11c93029cd9eae72de63b98994f` |
| [`alibaba-cloud-csi-operator:v0.1.16`](https://quay.io/repository/samzhu/alibaba-cloud-csi-operator?tab=tags) | [`40e316a66c68`](https://github.com/SammZhu/alibaba-cloud-csi-operator/commit/40e316a66c682b6e60788f6547e575220d5b0535) | `sha256:6d67111b96132f9af55317cfa5942b158ff901727dbc205bd6aa5d8b90776c47` |
| [`alibaba-cloud-csi-operator-bundle:v0.1.16`](https://quay.io/repository/samzhu/alibaba-cloud-csi-operator-bundle?tab=tags) | [`40e316a66c68`](https://github.com/SammZhu/alibaba-cloud-csi-operator/commit/40e316a66c682b6e60788f6547e575220d5b0535) | `sha256:122eca5a29dce19eb4f9988ed68d02e01e1a171d432258fd4088b0e2c7398467` |
| [`alibaba-cloud-csi-operator-catalog:v0.1.16`](https://quay.io/repository/samzhu/alibaba-cloud-csi-operator-catalog?tab=tags) | [`40e316a66c68`](https://github.com/SammZhu/alibaba-cloud-csi-operator/commit/40e316a66c682b6e60788f6547e575220d5b0535) | `sha256:4057574a6222b7de55cce154de73a439de2ab8d20cbbd4eb1b9b53e30309e3eb` |

表中记录 Linux amd64 镜像的摘要。CAPA 标签的 OCI 索引摘要为
`sha256:e3c23e0fe8bb75b6ef1e4591775f53ffea75475d22986d9551083dda3aa87e99`。
在联网操作机执行以下只读核对。将 `digest` 与表格比对，`listDigest` 与索引比对。
镜像站转存或重建后单独记录本地摘要。

```sh
oc image info quay.io/samzhu/openshift-capi-alicloud:v0.1.26 --filter-by-os=linux/amd64 -o json
for suffix in "" -bundle -catalog; do
  oc image info "quay.io/samzhu/alibaba-cloud-csi-operator${suffix}:v0.1.16" --filter-by-os=linux/amd64 -o json | jq -er .digest
done
```

[CAPA 发布附件](https://github.com/SammZhu/openshift-capi-alicloud/releases/tag/v0.1.26)
用于 clusterctl。组合安装使用锁定提交的 Kustomize 配置。
CSI 标签指向构建源码，发布流水线在构建后将 Operator 摘要写回 main 的 CSV。
独立 OLM 安装使用已发布的 Bundle，避免直接安装源码标签内未回填的 CSV。

以下命令从安装工程的 ansible/ 运行。先配置 inventory.yml 和 group_vars/all.yml。
在专用的干净工作目录执行。联网同步会切换同级仓库的检出版本，先保存开发工作。
离线环境在联网端准备好三个仓库后连同 .git 一起传输，仅执行第二条核对命令。
00a 初次克隆也使用相同版本，已有目录默认不会更新。

```sh
ansible-playbook -i inventory.yml playbooks/platform-sync.yml
ansible-playbook -i inventory.yml playbooks/platform-versions.yml
```

记录输出的三个提交，保持安装仓库的受控文件与评审版本一致。
site-post 在 08a 前检查两个同级仓库，独立运行 08 也会检查。
08 拒绝标签覆盖、源码漂移和错误的渲染镜像。专有云升级后须用 08b、08c
重建两张镜像，旧的短 SHA 记录不足以通过检查。08 核对 state.yml 的基础版本、
完整提交和私有镜像摘要。公有云直连使用正式摘要，镜像站默认也需匹配。
`mirror-build.yml` 传入五个发布摘要并在 .buildinfo 校验，04 缺失补拉使用相同来源。

## 镜像来源与升级失效

默认不配置 `platform_mirror_digests`。若转存改变清单，先独立核对源和目标的
linux/amd64 manifest、配置和层，保留复核证据。在 `ansible/group_vars/all.yml`
中只填写转换过的组件（capa、csi、ccm）。以下示例须替换目标地址与目标摘要。

```yaml
platform_mirror_digests:
  capa:
    source_repo: quay.io/samzhu/openshift-capi-alicloud
    source_tag: v0.1.26
    source_digest: sha256:63e637b83b3261de9ac0b88503f4f814fa56b11c93029cd9eae72de63b98994f
    target_repo: 192.0.2.10:8443/samzhu/openshift-capi-alicloud
    target_digest: "sha256:<实际目标清单的64位小写十六进制摘要>"
    platform: linux/amd64
```

目标仓库为 `mirror_private_ip:8443/原仓库路径`，CCM 路径为 `acs/cloud-controller-manager`。
旧单值、缺项、错架构、源版本或摘要变化、目标仓库变化均会阻断使用。重新复核后替换或移除旧记录。
配置记录是操作员复核的输入，无法自动证明两个清单等价。08 和组合验收核对镜像站
CAPA、CSI 实际标签解析结果，06a、07、08e 用核准摘要渲染 CCM。独立 OLM 另核对 Bundle 和 Catalog。

Apsara 的上述记录只选择基础镜像。08b、08c、08d 从干净仓库按完整 SHA 导出受控文件，
以 `仓库@摘要` 构建，按本次推送回执的摘要回读 linux/amd64 清单。
`state.yml` 的 `*_image_built_source` 记录同样六项基础来源，另存源码 SHA、构建标签、
最终摘要和时间。推送后校验失败时先核对镜像站，标签可能已经移动，本机记录仍为旧值。
禁止手填。升级旧记录、切换镜像站、变更源码或基础摘要后重跑相应构建。
启用 CCM 时，首次安装须在 06a 前完成 08d，已有集群按[专有云指南](apsara/DEPLOY.md)
安排 08e 的停机与复核。构建不会替换运行中的组件。
CCM v2.14.0 的公开摘要、驱动和镜像站六个 sidecar 标签、Core 与 OCP 基线也记录在 images.yml。
[双平台兼容性检查与巡检](PLATFORM-OPERATIONS.md)说明离线检查边界。
保留上次的镜像内容和摘要，单靠标签无法回滚被覆盖的镜像。

## 从旧组合升级

1. 备份安装提交、配置、state.yml、镜像和 CR。对照
   [ECS 归属指南](https://github.com/SammZhu/openshift-capi-alicloud/blob/v0.1.26/docs/RESOURCE-IDENTITY.md)
   排查旧控制器创建中断且 `status.instanceID` 和 `spec.providerID` 都缺失的资源。
   有未决创建时先暂停所属 Cluster，核实 ECS、地域、VPC 和 Machine 归属后再恢复。
   禁止仅凭同名实例补写 UID 标签。暂停自动扩缩和外部写入，检查已有删除请求。
   暂停普通调谐无法撤销正在进行的删除。旧 split 安装按[归属登记](TEARDOWN.md)
   核对独立记录的 OpenShift Cluster ID。登记命令在仓库根目录执行。
   无标签的历史实例需逐台核实，即使控制器已获逐台授权，Ansible 也不会自动接管。
2. 核对 `csi_managed`、`csi_disk_enabled`、`csi_nas_enabled` 和 `nas_available` 与现有 CR。
   新版会回收被停用的后端，先迁移仍有依赖的业务。保存原存储类参数和重要数据。
3. 执行上面的版本同步和核对。在使用镜像站的环境中，先确认 OSS、凭据、网络和磁盘空间，
   运行下列镜像准备步骤。旧包缺少组件记录或任一镜像不匹配时会重建，可能重新上传数十 GB。
   04 会补齐已有镜像站缺少的组件，需保证构建机能访问 Quay 或预置镜像。

```sh
ansible-playbook -i inventory.yml playbooks/mirror-build.yml
ansible-playbook -i inventory.yml playbooks/04-prepare-mirror.yml
ansible-playbook -i inventory.yml playbooks/05-verify-mirror.yml
```

4. 公有云已有集群确认 08a 已完成后，按[安装后操作](POST-INSTALL.md)重跑 08。
   专有云按[重建顺序](apsara/DEPLOY.md#4b-upgrade-an-existing-apsara-cluster)先执行 08b、08c。
   核对实际镜像、CRD、控制器就绪状态及 CR 的 conditions 和 finalizer。
   在部署机使用对应 kubeconfig 进行以下只读复核。对照云端确认机器 UID、实例 ID、
   基础设施集群 UID、地域和已配置的 VPC。新建 Worker 应已保存归属，历史 Worker
   需要等待正常调谐。出现 `ECSDeletionBlocked` 时保留 finalizer，按归属指南排查。

```sh
oc --kubeconfig /root/kubeconfig -n capa-system rollout status deployment/capa-controller-manager --timeout=180s
oc --kubeconfig /root/kubeconfig get alibabacloudclusters -A -o custom-columns=NS:.metadata.namespace,NAME:.metadata.name,UID:.metadata.uid,VPC:.spec.vpcID
oc --kubeconfig /root/kubeconfig get alibabacloudmachines -A -o go-template='{{range .items}}{{.metadata.namespace}} {{.metadata.name}} {{.metadata.uid}} {{.status.instanceID}} {{.spec.providerID}} {{with .metadata.annotations}}{{index . "infrastructure.cluster.x-k8s.io/alicloud-cluster-uid"}} {{index . "infrastructure.cluster.x-k8s.io/alicloud-vpc"}}{{end}}{{"\n"}}{{end}}'
```

   上述输出仅供本地核对。回到操作机的 `ansible/` 目录执行后续验收。
5. 在隔离环境按[组合验收指南](PLATFORM-REGRESSION.md)运行
   `ansible-playbook -i inventory.yml playbooks/platform-regression.yml` 做只读检查，
   再按平台进入 live 模式验证 Worker、ECS 归属、CSI 数据和退役保护，保存报告。
   `ansible-playbook -i inventory.yml playbooks/13-csi-smoke.yml` 会创建真实云资源并产生费用，
   核查读写、快照恢复、NAS 结果和清理情况。公有云和专有云分别验收后再推广到对应生产环境。

## 候选与回滚

两个组件的标签流水线在配置
ANSIBLE_REPO_TOKEN 后会向安装工程发起草稿 PR，需要该仓库的内容和 PR 写权限。
未配置时，在干净的评审分支手工运行下面的流程。以 CSI 为例，先设置 TAG 为真实的新版本，
并在同级 CSI 仓库获取该标签。用发布回执独立核对下列查询结果。
CAPA 使用对应仓库和 linux/amd64 子清单摘要，仅需 component=capa、release_tag、release_sha、release_digest 四项。

```sh
: "${TAG:?set TAG to the published stable release}"
git -C ../../alibaba-cloud-csi-operator fetch origin "refs/tags/$TAG:refs/tags/$TAG"
SHA=$(git -C ../../alibaba-cloud-csi-operator rev-parse "refs/tags/$TAG^{commit}") &&
REPO=quay.io/samzhu/alibaba-cloud-csi-operator &&
OP=$(oc image info "$REPO:$TAG" --filter-by-os=linux/amd64 -o json | jq -er .digest) &&
BUNDLE=$(oc image info "$REPO-bundle:$TAG" --filter-by-os=linux/amd64 -o json | jq -er .digest) &&
CATALOG=$(oc image info "$REPO-catalog:$TAG" --filter-by-os=linux/amd64 -o json | jq -er .digest) &&
ansible-playbook -i localhost, playbooks/propose-component.yml -e component=csi \
  -e "release_tag=$TAG" -e "release_sha=$SHA" -e "release_digest=$OP" \
  -e "bundle_digest=$BUNDLE" -e "catalog_digest=$CATALOG"
```

同标签的源码或摘要漂移将被拒绝。新候选会重置两平台验收状态，并同时调整该组件的发布和专有云源码以及独立镜像脚本默认值。核实发布提交包含专有云
所需改动，否则单独调整专有云锁。检查另一组件、标签与提交的对应关系，更新
[兼容矩阵](COMPATIBILITY-MATRIX.md)。并行候选需先同步基线再重测。先在隔离环境
按主指南完成镜像准备和安装，记录 OCP 版本、平台、镜像摘要、worker 扩缩容与
13-csi-smoke.yml 的读写和快照恢复结果。验收结果单独记录，未覆盖的平台应明确标记待验收。回退使用上一个验收过的
安装提交，恢复对应的镜像和同级检出，复核 CRD、CVO 兼容性及存储保护状态后再部署。
回退 CAPA 到 v0.1.25 会失去新版归属核对，存在未决删除或身份冲突时先完成排查。
回退至 CSI v0.1.15 会失去分阶段等待及新状态原因。退役或卸载期间禁止降级。

## CSI 维护

先按[安装后指南](POST-INSTALL.md)验证登记和同名资源归属。检查、配置和卸载都使用
原安装目录和已登记的目标。UID 确认仍是卸载的必要条件。当前锁定的 v0.1.16 尚未包含
开发分支的同名对象拒绝机制。

首次开启生命周期操作前，确认集群已运行包含保护逻辑的 CSI Operator 并完成验收。
暂停独立 GitOps 写入和新建卷、快照，备份 CR 和数据。先检查保护状态和 UID。

```sh
ansible-playbook -i inventory.yml playbooks/csi-lifecycle.yml
```

- 不可变参数变更时在 group_vars/all.yml 设置新的 csi_disk_class_suffix 或
  csi_nas_class_suffix，例如 -v2。已有集群满足 08a 前置条件后重跑 08-deploy-post-install.yml，
  再运行 13-csi-smoke.yml。新旧类并存，逐一迁移和验证业务数据。回退时恢复原参数和后缀。
  旧 PVC 不会随默认类切换。08 不再删除同名类。外部 NAS 类由安装工程创建，需单独管理。
- 停用前按 [CSI 运维指南](https://github.com/SammZhu/alibaba-cloud-csi-operator/blob/v0.1.16/docs/OPERATIONS.md)
  迁移 PV、PVC、内联卷、挂载、快照和快照内容。检查保留策略，勿直接清空数据。
  在 group_vars/all.yml 保持 csi_managed 为 true，显式填写 csi_disk_enabled 和
  csi_nas_enabled 两个布尔值。仅将待停用项设为 false，nas_available 为 false 时 NAS 始终关闭。
  以下操作仅修改开关。等待同一 UID、提交的 generation、保护 finalizer 和
  Available=True、Progressing=False、Degraded=False。同时检查停用后端的工作负载、CSIDriver 和归属该实例的类。
  查看 Available 的 reason。Enabled 表示已启用的后端就绪，Blocked 表示仍有消费者，
  Draining 表示尚在回收，Disabled 表示两个后端都已退出。Uninstalling 期间保留管理器，
  等待 CR 消失。出现阻塞时检查 Degraded 消息，处理引用或恢复开关后重试。

```sh
ansible-playbook -i inventory.yml playbooks/csi-lifecycle.yml -e csi_action=configure
ansible-playbook -i inventory.yml playbooks/csi-lifecycle.yml
```

- 完全卸载时先按上述步骤停用两项，确认 Available=True 且 reason=Disabled。将 csi_managed 持久设为 false，
  使 08 跳过 CSI 部署和 13 的专有云自动验收。设置 CSI_UID 为刚才核对的 CR UID 后运行下列命令。
  它会再次检查两项后端资源、归属本 CR 的存储类和快照类。存在残留时停止并保留管理器。
  通过检查后使用 UID 和 resourceVersion 条件进行后台级联删除，等待 CR 和驱动共享权限消失。超时保留管理器，
  检查状态和事件，禁止手动移除 finalizer。此入口只卸载驱动实例。检查共享 RBAC 回收后，
  按原安装方式单独移除专用管理器，保留共享命名空间、外部类、凭据和数据供审计。
  csi_managed 不关闭组合版本检查和镜像准备。重新安装前恢复管理和所需后端开关。

```sh
: "${CSI_UID:?set CSI_UID to the inspected owner UID}"
ansible-playbook -i inventory.yml playbooks/csi-lifecycle.yml -e csi_action=uninstall -e "csi_confirm_uid=$CSI_UID"
```

## 私有推送恢复

Apsara 的 08b、08c、08d 在推送并按摘要回读 linux/amd64 清单后，暂存
`ansible/ali-push-<组件>.json`（0600），保存状态成功后移除。若写状态失败，先停止并发构建和部署，
核对原镜像站、版本锁、构建记录与推送返回的摘要。保持操作机原有 registry 登录，从 `ansible/` 执行。
COMPONENT 只允许 capa、csi 或 ccm，PUSH_DIGEST 为已独立确认的完整 sha256 摘要。

```sh
ansible-playbook -i inventory.yml playbooks/recover-image.yml \
  -e "recover_component=${COMPONENT:?}" -e "recover_digest=${PUSH_DIGEST:?}"
```

入口按标签重新读回摘要及架构，验证来源、原状态和镜像站身份，仅提交这一组件的本地记录。
它不会推送或部署。记录缺失、标签漂移或来源冲突时先查明原因，必要时按锁定版本重建对应阶段。
若只是清理记录前中断且状态已经正确，核对后归档残留文件即可。不要手填摘要跳过检查。
