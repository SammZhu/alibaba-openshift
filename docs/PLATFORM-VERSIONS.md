# 组合版本、CSI 变更与退役

## 安装和版本核对

部署仓库的 Git 提交和该提交的 [images.yml](../ansible/vars/images.yml) 一起标识组合。
公有云基线为 CAPA v0.1.24 和 CSI Operator v0.1.13，两个 release_sha 指向对应标签的提交。
专有云以相同标签为基础层，使用单独的 apsara_sha 编译并发布到私有镜像仓库。
CSI 插件 v1.35.3 是独立版本。当前锁保留已发布的基础版本，尚未包含 P1/P2 候选镜像。
不要把源码合入或版本检查通过当成已发布、已通过实机验收或已获得认证。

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
完整提交和私有镜像摘要。公有云源镜像按标签选择，镜像站部署时解析摘要。
保留上次的镜像内容和摘要，单靠标签无法回滚被覆盖的镜像。

## 候选与回滚

先合入安装工程的候选 Playbook，再发布组件版本。两个组件的标签流水线在配置
ANSIBLE_REPO_TOKEN 后会向安装工程发起草稿 PR，需要该仓库的内容和 PR 写权限。
未配置时，在干净的评审分支手工运行下面的流程。以 CSI 为例，先设置 TAG 为真实的新版本，
并在同级 CSI 仓库获取该标签。CAPA 使用对应仓库并将 component 改为 capa。

```sh
: "${TAG:?set TAG to the published stable release}"
git -C ../../alibaba-cloud-csi-operator fetch origin "refs/tags/$TAG:refs/tags/$TAG"
SHA=$(git -C ../../alibaba-cloud-csi-operator rev-parse "refs/tags/$TAG^{commit}") &&
ansible-playbook -i localhost, playbooks/propose-component.yml -e component=csi -e "release_tag=$TAG" -e "release_sha=$SHA"
```

候选会同时调整该组件的发布和专有云源码以及独立镜像脚本默认值。核实发布提交包含专有云
所需改动，否则单独调整专有云锁。检查另一组件、标签与提交的对应关系，更新
[兼容矩阵](COMPATIBILITY-MATRIX.md)。并行候选需先同步基线再重测。先在隔离环境
按主指南完成镜像准备和安装，记录 OCP 版本、平台、镜像摘要、worker 扩缩容与
13-csi-smoke.yml 的读写和快照恢复结果。通过后再合入。回退使用上一个验收过的
安装提交，恢复对应的镜像和同级检出，复核 CRD、CVO 兼容性及存储保护状态后再部署。
旧 Operator 可能无法处理新 finalizer，禁止在退役期间降级。

## CSI 维护

首次开启生命周期操作前，先发布、验收并部署包含保护逻辑的 CSI Operator。
暂停独立 GitOps 写入和新建卷、快照，备份 CR 和数据。先检查保护状态和 UID。

```sh
ansible-playbook -i inventory.yml playbooks/csi-lifecycle.yml
```

- 不可变参数变更时在 group_vars/all.yml 设置新的 csi_disk_class_suffix 或
  csi_nas_class_suffix，例如 -v2。已有集群满足 08a 前置条件后重跑 08-deploy-post-install.yml，
  再运行 13-csi-smoke.yml。新旧类并存，逐一迁移和验证业务数据。回退时恢复原参数和后缀。
  旧 PVC 不会随默认类切换。08 不再删除同名类。外部 NAS 类由安装工程创建，需单独管理。
- 停用前按 [CSI 运维指南](https://github.com/SammZhu/alibaba-cloud-csi-operator/blob/main/docs/OPERATIONS.md)
  迁移 PV、PVC、内联卷、挂载、快照和快照内容。检查保留策略，勿直接清空数据。
  在 group_vars/all.yml 保持 csi_managed 为 true，显式填写 csi_disk_enabled 和
  csi_nas_enabled 两个布尔值。仅将待停用项设为 false，nas_available 为 false 时 NAS 始终关闭。
  以下操作仅修改开关。遇到阻塞检查 Degraded，处理引用或恢复开关后重试。恢复时还需核对工作负载就绪。

```sh
ansible-playbook -i inventory.yml playbooks/csi-lifecycle.yml -e csi_action=configure
ansible-playbook -i inventory.yml playbooks/csi-lifecycle.yml
```

- 完全卸载时先按上述步骤停用两项，确认后端已退出。将 csi_managed 持久设为 false，
  使 08 跳过 CSI 部署和 13 的专有云自动验收。设置 CSI_UID 为刚才核对的 CR UID 后运行下列命令。
  它使用 UID 和 resourceVersion 条件进行后台级联删除，等待 CR 消失。超时保留管理器，
  检查状态和事件，禁止手动移除 finalizer。此入口只卸载驱动实例。检查共享 RBAC 回收后，
  按原安装方式单独移除专用管理器，保留共享命名空间、外部类、凭据和数据供审计。
  csi_managed 不关闭组合版本检查和镜像准备。重新安装前恢复管理和所需后端开关。

```sh
: "${CSI_UID:?set CSI_UID to the inspected owner UID}"
ansible-playbook -i inventory.yml playbooks/csi-lifecycle.yml -e csi_action=uninstall -e "csi_confirm_uid=$CSI_UID"
```
