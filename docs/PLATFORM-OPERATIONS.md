# 公有云和 Apsara 巡检

## 安装前验证

从安装仓库的 `ansible/` 目录执行。联网时先按[版本指南](PLATFORM-VERSIONS.md)同步
干净的同级仓库。准备好 Git、Ansible、oc、Python 3、PyYAML 和 jsonschema。
离线交付时同时带上同级仓库的 Git 元数据、`custom_manifests/`、`scripts/check_combination.py`
和 `ansible/` 全目录。验证机不要混用生产配置。建议使用全新检出，保留默认 inventory。

```sh
ansible-playbook -i inventory.yml playbooks/platform-compatibility.yml -e cloud_platform=public
ansible-playbook -i inventory.yml playbooks/platform-compatibility.yml -e cloud_platform=apsara
```

两套平台锁定的提交相同时可以共用检出。若将来不同，分别在对应的工作目录同步。
仅有 kubectl 时加 `-e compatibility_cli=kubectl`。CI 通过 Ansible 检出固定源码，
从两个 config/default 渲染控制器并检查镜像、ServiceAccount 与绑定的核心权限。
以测试参数渲染单区 Worker、CSI 和 CCM，检查托管 API 的 spec、Secret 引用和选定镜像。
报告输出版本、提交、公开摘要及验收状态。不会运行 webhook 或查询镜像站。
两平台的 `pending` 需要[实机记录](PLATFORM-REGRESSION.md)才能调整。

## 入口与归属边界

| 操作 | 前置条件与核对范围 |
|---|---|
| 首次 split 安装，含 00 至 07 | 无需预先登记。07 在安装后记录 OpenShift Cluster ID 和栈信息。08b、08c、08d 只依赖源码、构建环境和已准备的镜像站 |
| site-post、08a、08、08e、09 至 15、CVO 恢复、CSI 生命周期 | 先核验登记的 ID、栈、VPC 和端点。集群写入口再核对实际部署机的 kubeconfig。10 上传云镜像时复用部署机前置核验。CI 仅处理本地启动盘的 `skip_upload_until_gate=true` 模式无需登记 |
| 巡检、诊断、资源审计、组合验收 | 使用已登记集群。12 成功后记录池 UID 和实例映射。旧安装或 Worker 正常替换后先按[归属指南](TEARDOWN.md)独立复核、登记或刷新 |
| 预览与 99 | cluster 和 both 核对登记的集群与 Worker。mirror 仅允许集群栈和归属均已清空。单独的预览入口不会进入删除流程 |

使用与执行一致的目标和选项预览。在线执行重新核验，涉及**全群** LoadBalancer 服务、PVC 和直接使用它们的 Pod，
再缩容已登记池并删除目标 ROS 栈。非 Delete 的 PV 或遗留快照内容会阻断。直接回收云资源须有对应记录，
包括导入镜像、12 创建的网络项和显式选择的 05 数据盘快照。孤儿盘、CSI 快照、NAS、共享私有域和未登记网络项
交由人工审计。具体保留模式和离线故障限制见[销毁手册](TEARDOWN.md)。

## 安装后的只读入口

回到对应安装目录的 `ansible/`。使用原 inventory、group_vars、state.yml 和云身份。
先按[归属指南](TEARDOWN.md)核查登记。通过跳板机读取 /root/kubeconfig，
本地直连读取 output_dir/auth/kubeconfig。所有入口都不会写集群或云端。
查询权限不足、API 不可达或目标不符时，先排查错误，不能据此判定资源不存在。

```sh
ansible-playbook -i inventory.yml playbooks/platform-health.yml
ansible-playbook -i inventory.yml playbooks/platform-diagnostics.yml
ansible-playbook -i inventory.yml playbooks/platform-resource-audit.yml
ansible-playbook -i inventory.yml playbooks/platform-teardown-plan.yml -e teardown_target=cluster
```

- 健康检查面向启用了 CSI 的完整安装。检查 CAPI Core、CAPA、CSI Operator 的最新副本
  与 CSI 当前代的 Enabled、保护 finalizer 及 conditions。停用或未安装时该门禁不通过。
- 诊断在能读取对象时即使状态异常也会生成本地 `platform-health-*.json`，权限 0600。
  只写 UTC 时间和布尔值。读取失败时无完整报告。不要上传原始日志、状态文件或 kubeconfig。
- 资源审计核对已登记 Worker、属主链、地域、VPC 和 ECS 身份标签。按阿里云盘 PV 与
  VolumeSnapshotContent 的句柄，在配置的账号和地域逐个查询磁盘与快照。
  需要快照 API 及 DescribeInstances、DescribeDisks 和 DescribeSnapshots 权限。
  未就绪、非标准或重复句柄需要人工复核。结果只证明被引用对象存在，无法证明存储独占归属，
  不覆盖未被引用的资源、NAS 文件系统或全账号孤儿扫描。不可作为删除授权。
- 销毁预览仅包含只读任务，复用 99 的 ROS、VPC、集群及 Worker 检查。
  另可选择 mirror 或 both。输出含真实标识，请留在本地。集合变化需重新核对。
  在线预览列出 PVC、直接引用的 Pod、LoadBalancer 服务、PV 和快照内容，以及目标范围内的已登记云资源。具体限制见[销毁手册](TEARDOWN.md)。

## 离线故障测试

从仓库根目录在已安装 ansible-core 和 PyYAML 的环境运行。模拟客户端对写操作做断言。

```sh
python3 scripts/image_provenance_test.py
python3 scripts/platform_versions_test.py
python3 scripts/ownership_test.py health degraded diagnostics preview audit audit-mismatch foreign
python3 scripts/platform_regression_test.py replace-node partial next-page api-timeout mirror-drift new-cr nas
python3 scripts/platform_versions_test.py
```
