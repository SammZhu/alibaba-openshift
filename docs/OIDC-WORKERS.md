# P2.7 · CAPA Worker 身份与池维护

> [P2.10 维护与卸载](OIDC-LIFECYCLE.md)　先恢复旧认证，核对残留 Pod，再逐组撤信并验收。在线 99 检查工作负载，P1 退出不得用于共享 Provider。仅离线验证。

仅完成离线模拟。候选镜像尚未发布，未在云上运行本流程。示例配置中的账号、UID、域名和摘要均不能用于现场。操作前先阅读 [Worker 安全要求](PLATFORM-SECURITY.md)、[组件策略](OIDC-P2.md)和 [08 切换与回滚](OIDC-CAPA-08.md)。

## 选择路径

| 阶段 | 默认 legacy | 显式 oidc |
| --- | --- | --- |
| 09 | 保留原有镜像替换和临时资源破坏性测试。仅在获批环境执行 | 只读核验现有控制器及已登记的 caworkers。不会替换镜像、读取拉取密钥、创建临时集群或删除实例。不能据此判定实例丢失处理或 STS 成功 |
| 11 | 已停用，直接失败 | 同样停用 |
| 12 | 保留原节点角色、CRD 更新和安装流程 | 只在已登记的公有云基础设施上增建和维护池。沿用已安装的 provider CRD，跳过旧版本强制覆盖。保留版本、所有权、RBAC 和 Worker 客户端的检查 |

默认 AK/SK 和以 AK/SK 调用 AssumeRole 继续由控制器原 Secret 配置区分。维护入口不解析其内容。旧命令发现 OIDC 标记或投射配置时停止。选择 oidc 后，控制器缺失、尚未就绪、存在 envFrom、镜像摘要或投射环境不匹配均停止。切换标记只检查格式，08 负责校验含原 Secret 版本的完整回滚指纹。维护检查不能代替 RAM 策略审计。

## 上线前准备

1. 全新安装先按原路径完成 08、10 和 12，登记基础设施和池。已有集群先核对登记记录。worker-v2 按 AlibabaCloudCluster UID 限定授权，无法事先授权未知的首次创建 UID。禁止为 09 的随机命名空间放宽策略。
2. 以实际 08 审批文件为基础，在受保护的本地文件中保持相同的账号、集群 ID、Issuer 主机、STS 地域和端点、p2_region、capa_oidc_digest 及完整 p2_components.capa。machine_namespace 必须匹配登记值、worker_namespace 与控制器参数，默认 capa-workers。仅支持默认值或显式 --worker-namespace=名称。若使用 Ignition OSS，cluster_name 必须为 caworkers。
3. 12 模板启动后要求 IMDSv2，需在评审策略时显式设置 p2_components.capa.post_boot_metadata 为 true。核对 instance_types 同时覆盖现有和目标规格。已绑定节点角色时须配置审核过的小写 worker_role 和字符串 worker_role_id。缺省时模板省略 ramRoleName，禁止继承 mirror_node_ram_role 或隐式移除已有角色。若现场不符，先停下评审迁移。
4. 按 08 指南完成策略审计、切换和就绪检查。保留回滚材料。操作员仍需独立的 aliyun_profile，12 用它核验账号、查询库存、检查 ECS 归属，并可能创建 vSwitch 和 SNAT。启用节点角色时 09 和 12 还需该 profile 只读执行 RAM GetRole。控制器的投射身份不会提供给操作员。Worker Kubernetes 客户端、引导 Secret、节点 ECS 角色各有独立用途。禁止把密钥、JWT、临时凭据或原始 CLI 响应写入工单、变量示例或日志。

## 操作入口

在 ansible 目录执行。INPUT 指向实际审批文件，使用 inventory 中已有的安装环境配置。先单独运行 09。

```bash
INPUT=/secure/approved-capa.yml
ansible-playbook -i inventory.yml playbooks/09-capa-smoke.yml -e @"$INPUT" -e capa_worker_identity=oidc
```

以下 12 会写入集群并可能产生费用。确认目标规格、worker_zone_count、replicas_per_zone、容量和维护窗口后单独运行。不要直接复制示例摘要，也不要通过额外变量覆盖内部渲染参数。

```bash
INPUT=/secure/approved-capa.yml
ansible-playbook -i inventory.yml playbooks/12-capa-machinedeployment.yml -e @"$INPUT" -e capa_worker_identity=oidc
```

12 在操作员和实际写入端核对身份，回收前和伸缩前复查。仅按登记 UID 前台删除退出可用区的池，等待 finalizer 正常完成。池 A 的伸缩测试校验 UID 和当前副本数，先加一再回到基线。核对节点 Ready、Machine 与 ECS 对应关系、回收完成和登记更新。目标池继续运行。重复执行仍会触发伸缩测试，不能视为零变更。遇到漂移或部分失败先停止写入，保留现场并核对实际副本和 UID。需要回退时按 08 恢复控制器，再按登记状态处理池。控制器回滚不会撤销已有实例和网络变更。

## 离线复核

仓库根目录使用安装 ansible-core 2.18 的 Python 执行 `python3 -B ansible/tests/p2/test_workers.py`。使用临时目录和模拟 CLI 跑 09、11，以及 12 的身份检查、模板和伸缩回收任务。未覆盖真实 CAPI 调谐、端到端 Phase 12、STS 刷新和云端授权。
