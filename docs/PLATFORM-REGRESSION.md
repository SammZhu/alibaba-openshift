# CAPA 与 CSI 组合实机验收

> **首次部署** 请先阅读[OLM 安全基线和 Worker 凭据操作指南](PLATFORM-SECURITY.md)。
> 目前仅放行 OCP 4.20.50 及以上的 4.20 正式补丁。07 后从 `ansible/` 执行
> `ansible-playbook -i inventory.yml playbooks/platform-security-audit.yml`。08 会复查安全基线，避免 CSI 重复部署。
> 若启用 OADP，请在 08 前准备订阅、人工批准计划并验证安装。
> 完成 10 后按指南创建专用服务账号，再执行 12。新池使用 `capa-workers`。登记后从 `ansible/` 执行
> `ansible-playbook -i inventory.yml playbooks/platform-worker-client.yml` 检查期限和权限。
> 默认提前 30 分钟告警，`platform-worker-timer.yml` 需显式启用，剩余 15 分钟内才自动续期。
> 旧池不自动迁移，Phase 11 已停用。两种云均待实机验收。

本轮目标为 CAPA v0.1.26 和 CSI Operator v0.1.16。按[版本锁与升级指南](PLATFORM-VERSIONS.md)
安装或升级完成后，分别在两个隔离集群上使用同一份 [Ansible Playbook](../ansible/playbooks/platform-regression.yml)。

| 平台 | 新组合的实机记录 | 访问路径 |
|---|---|---|
| Alibaba Cloud 公有云 | 待验收 | 操作机调用 aliyun，跳板机执行 oc |
| Apsara 专有云 | 待验收 | 操作机调用 cloudcli，使用跳板机或本地直连 API |

后续 ACM 多集群试点另见[混合云试点验收矩阵](#混合云试点验收矩阵)。以下步骤仍针对单云安装。

## OLM 专项验收

在隔离集群检查只读报告和权限。选用 OADP 时，按[安全指南](PLATFORM-SECURITY.md)准备订阅，
确认待审批阶段无凭据写入。人工审核通过后验证计划、CSV、DPA 就绪，再做备份和恢复。
分别记录公有云和 Apsara 的可用目录、通道与审批结果，不附原始计划或凭据。
未部署 OADP 时注明跳过，仍需检查 CSI 管理路径唯一。

## Worker 凭据专项验收

两种云分别按[凭据指南](PLATFORM-SECURITY.md)验证初装和检查，记录脱敏状态和 UTC。
在隔离池观察一次 healthy → warning → due → 续期后 healthy，核对同一 Secret UID、
变化的 resourceVersion、引导 Secret 不变、旧文件未回写，并确认控制器在旧令牌过期后仍能
关联节点、驱逐并扩缩容。检查重启、登出及超时告警，验证停用后不再签发。
越权、冲突、已过期拒绝和手工恢复先跑离线测试，不在共享集群中添加危险权限。
记录两条云端路径的实际 TTL、单次耗时和巡检间隔，禁止提交令牌或 Secret 原文。

## 运行条件

按[镜像来源指南](PLATFORM-VERSIONS.md#镜像来源与升级失效)复核转换记录。验收入口会核对
CAPA 和 CSI 的来源及部署摘要。Apsara 若缺少基础来源记录，先重跑 08b、08c 和 08。
CCM 的 08d 构建与 08e 上线需单独验收。

实测前先按[归属指南](TEARDOWN.md)核对登记。除了手工确认的 Cluster ID，还要匹配
安装记录中的 ID、平台、地域、集群名、两个栈、VPC 和端点。检查模式不授予写权限。

- 每个平台使用自己的安装目录、`inventory.yml`、`group_vars/all.yml`、`state.yml` 和同级源码仓库。
  保留 Phase 08 部署机的 `/root/kubeconfig` 和 `/root/.dockerconfigjson`，确保镜像站可达。
  专有云还需 08b、08c 的完整源码提交、基础标签和本地摘要。不要把公有云配置复制到专有云。
- 运行环境需要已完成 08a、08、10、12，至少一个健康的 Phase 12 池、可用的快照 API 和磁盘后端。
  优先使用登记的命名空间，新部署缺省为 `capa-workers/caworkers-a`，可在 all.yml 设置 `regression_worker_namespace` 和
  `regression_worker_source`。源池必须属于 `caworkers`，测试只复用其 Machine 模板配置。
- 云端账号需要同一地域和 VPC 的 DescribeInstances 权限。部署机账号需要读取集群资源、
  操作临时 MachineDeployment、命名空间、卷、快照、Pod 和 exec，执行服务端 dry-run 及修补 CSI CR。
  仅在受控测试集群运行，不得存在其他阿里云磁盘 PV。暂停其他发布、自动扩缩、GitOps 和新建存储的操作。
- 实机模式会创建临时 Worker ECS、两块 20 GiB 云盘及快照，产生费用。
  还会短时修改集群级 CSI 磁盘开关，可能触发告警。一次只运行一轮。
  该入口独立于 site-post 和 site-apsara，不会随日常安装自动执行。

## 1. 只读核对

在安装工程根目录进入 `ansible/`。后续各段命令均在该目录执行。离线环境提前按版本指南准备干净的同级仓库。

```sh
cd ansible
ansible-playbook -i inventory.yml playbooks/platform-versions.yml
ansible-playbook -i inventory.yml playbooks/platform-regression.yml
```

默认 `inspect` 读取目标 OpenShift clusterID 和 OCP 版本、实际 Deployment 和镜像站摘要、
CSI 保护与就绪状态、磁盘类、快照类、源池、现有 PV 和目标 VPC。它只在操作机保存报告。
本入口不支持 `--check`。如果镜像或源码不一致，先按[安装后指南](POST-INSTALL.md)修复。
CSI 同级检出应是发布标签的源码提交，不能用发布后只回填 CSV 的 main 替换。

## 2. 隔离环境实测

从上一步输出核对目标集群 ID。准备一个节点可拉取的工具镜像，使用完整的
`仓库/路径@sha256:摘要`，需支持 OpenShift 随机非 root UID，并包含 sh、cat、sync 和 sleep。
将两个值读入当前终端，分别在对应环境执行下面的命令。无需向命令行传 AK、SK 或 kubeconfig 内容。

```bash
read -r -p 'OpenShift clusterID: ' TARGET_ID
read -r -p 'Test image with sha256 digest: ' TEST_IMAGE
```

公有云运行

```sh
ansible-playbook -i inventory.yml playbooks/platform-regression.yml \
  -e regression_mode=live -e regression_isolated=true -e regression_confirm_platform=public \
  -e "regression_confirm_cluster=${TARGET_ID:?}" -e "regression_test_image=${TEST_IMAGE:?}"
```

Apsara 使用自己的操作机、目标 ID 和内部可拉取的镜像，运行

```sh
ansible-playbook -i inventory.yml playbooks/platform-regression.yml \
  -e regression_mode=live -e regression_isolated=true -e regression_confirm_platform=apsara \
  -e "regression_confirm_cluster=${TARGET_ID:?}" -e "regression_test_image=${TEST_IMAGE:?}"
```

## 3. 验收判据

v0.1.26 另需人工复核[控制器归属记录](PLATFORM-VERSIONS.md#从旧组合升级)。
对照 AlibabaCloudCluster UID 检查 AlibabaCloudMachine 的
`infrastructure.cluster.x-k8s.io/alicloud-cluster-uid` 注解，配置 VPC 时还要核对
`infrastructure.cluster.x-k8s.io/alicloud-vpc`。记录当前控制器摘要及复核结果。
自动化报告只覆盖下表中的测试，不能代替这项人工检查。

| 环节 | 必须观察到的结果 |
|---|---|
| Worker | 临时池按 UID 限制执行 0 → 1 → 0。新 Machine 绑定 Ready Worker，原池 UID、期望及就绪副本数保持一致。按 Machine UID 比较 Node UID、AlibabaCloudMachine UID 与 ECS ID，任一替换均停止验收。 |
| ECS 归属 | 核对 MachineSet、Machine 和 AlibabaCloudMachine 的属主关系，Node 与 Machine 的 providerID 一致。按实例 ID 和 UID 标签各查到一个相同 ECS，所在 VPC、命名空间、基础设施集群 UID 和基础设施机器 UID 均一致。 |
| 防止伪造 | 服务端 dry-run 提交保留标签，必须收到身份标签专用拒绝原因。普通权限错误不算通过。缩容后两种 ECS 查询均返回零个实例，Kubernetes 对象也已退出。 |
| CSI 数据 | 原卷写入本轮标识并同步，快照 readyToUse 后修改原卷。恢复卷读到修改前的标识，两个 PV 使用不同的 volumeHandle。 |
| 驱动停用 | 磁盘开关关闭后，本代 Available=False 且 reason=Blocked，Degraded=True 的消息必须精确指向测试 PV。CSIDriver、控制器、节点插件及保护 finalizer 仍在，恢复卷仍可读。 |
| 卸载保护 | 在真实 CR 上调用与卸载流程共享的前置检查并验证其拒绝。NAS 开启时必须命中 NAS 未停用断言。NAS 关闭时必须因本代不可用而拒绝，前一步另行核对阻塞 PV。预期可见一次被 rescue 捕获的断言失败。不会向驱动 CR 发出 DELETE。真实删除后的 finalizer 行为由 CSI 工程的 TestProtection 和 TestDelayedRetirement 使用模拟客户端覆盖。 |
| 恢复与清理 | 同一 UID 的开关恢复，observedGeneration 追平，Available=True 且 reason=Enabled，Progressing=False、Degraded=False。临时池、命名空间、PV 和快照内容退出。 |

原有 `13-csi-smoke.yml` 单独覆盖裸块卷和可选 NAS，按[安装后指南](POST-INSTALL.md)在本轮清理后另行执行。
本轮不做同名跨命名空间冲突注入、不直接删除 ECS，也不强制解除任何 finalizer。

## 4. 证据与中断恢复

- Worker 验证失败时保留测试池，可能继续计费。失败处理不再无条件删除池。
  用报告中的 `worker_pool_uid`、`worker_machine_uid` 和 `worker_ecs` 对照现场。
  尚未取得的标识为空。核对原池与本轮池的 UID、属主链和 ECS 两路查询后再处置。
  发现冲突先恢复可信记录，不要按名称删除、重写标签或强制去掉 finalizer。
  清理临时池后才能进行 [Phase 12 登记与销毁预览](TEARDOWN.md)。

- 记录开头打印的 `ali-reg-…`。操作机会在 `ansible/` 写入同名 JSON，权限为 0600，已忽略提交。
  仅当命令成功退出、`mode=live`、`passed=true` 且存在 worker 和 storage 两项证据时才记录实机通过。
  保存日期、平台、安装提交、OCP 版本、源码提交、镜像摘要、资源标识、费用清理复核和报告位置。
  标记状态前核对云端磁盘与快照回收。不要公开包含内部标识的原始报告。
- 超时、权限不足和清理失败均视为未通过。连接中断时 Ansible 可能无法执行 always 或写出报告。
  先停止重试，核对目标集群和运行标识。以下诊断命令在有目标 kubeconfig 的部署机运行。
  若源池使用其他命名空间请修改 WORKER_NS。

```bash
read -r -p 'Run ID: ' RUN_ID
WORKER_NS=default
oc --kubeconfig /root/kubeconfig -n "$WORKER_NS" get machinedeployments.cluster.x-k8s.io "${RUN_ID:?}" -o yaml
oc --kubeconfig /root/kubeconfig -n "$WORKER_NS" get machines.cluster.x-k8s.io -l "cluster.x-k8s.io/deployment-name=$RUN_ID"
oc --kubeconfig /root/kubeconfig get alibabacloudcsidriver cluster -o yaml
oc --kubeconfig /root/kubeconfig -n "$RUN_ID" get pvc,pod,volumesnapshot
```

- 若开关未恢复，保留消费者。确认 CSI UID、本轮注解 `regression.alibabacloud.com/run`、
  当前 generation 及其他管理员是否改动。按[CSI 维护](PLATFORM-VERSIONS.md#csi-维护)
  恢复磁盘开关并保持原 NAS 配置，确认就绪后再清理本轮注解和测试命名空间。
  清理只限经 UID 核实的本轮资源。核对 CAPI、ECS、PV 和快照状态后再开始新一轮。

发生云查询超时、不完整分页或身份不一致时，保留临时池和报告，核实后再清理。
原池替换时临时池可能已缩为零。CSI CR 同名重建时禁止恢复补丁和清理最后一个消费者。
需要先核对新旧 UID 与资源归属。见[只读巡检和模拟故障用例](PLATFORM-OPERATIONS.md)。

## 离线验证

从仓库根目录、安装 ansible-core 和 PyYAML 的环境执行。测试使用独立临时仓库、模拟 oc 和云端只读查询，
不连接集群。CI 分组运行相同场景，不能据此登记实机通过。

```sh
python3 scripts/platform_regression_test.py
python3 scripts/csi_lifecycle_test.py
python3 scripts/p1_maintenance_test.py
```

## 5. 按检查点恢复

在扩容和关闭 Disk 前，操作机保存 `ansible/ali-recovery-<原运行 ID>.json`（0600）。
先按第 4 节检查现场。保留原安装目录、源池参数、镜像和源码，停止并发写入。
从 `ansible/` 运行，PLATFORM 为 public 或 apsara，TARGET_ID 为已独立核对的集群 ID，
RUN_ID 为原始 ali-reg- 开头的完整标识。

```sh
ansible-playbook -i inventory.yml playbooks/platform-regression.yml \
  -e regression_mode=recover -e regression_isolated=true \
  -e "regression_confirm_platform=${PLATFORM:?}" -e "regression_confirm_cluster=${TARGET_ID:?}" \
  -e "regression_recover_run=${RUN_ID:?}"
```

worker 阶段只收回仍为一副本且身份可证的本轮临时池，重新核对源池、属主链、节点和 ECS。
disk 阶段只恢复原驱动的本轮开关，写入前验证 UID、代次、注解及关闭状态。已开启时只核对就绪。
保留命名空间和消费者供人工核查。缺少检查点、池已缩零、资源替换或状态冲突时回到第 4 节。
恢复另存报告，不能登记通过。完成清理并确认无遗留费用后再单独重跑完整验收。

## 6. 本地验收记录

公有云和 Apsara 各自使用独立安装目录。只有完成完整 live 且人工核对回收后，才用该轮 RUN_ID 登记。
下列第二条命令可独立运行，重新核对当前状态。

```sh
ansible-playbook -i inventory.yml playbooks/platform-acceptance.yml \
  -e "acceptance_run=${RUN_ID:?}" -e acceptance_cleanup_verified=true
ansible-playbook -i inventory.yml playbooks/platform-acceptance.yml
```

本机保留 `acceptance-<平台>.run` 指针和 `acceptance-<平台>.json` 脱敏快照，权限 0600。
快照包含安装提交、OCP、时间、两个组件的源码与摘要、原报告 SHA-256、组合指纹和四项结果
（Worker、ECS、磁盘快照、CSI 生命周期）。保留原始私有报告供复核。来源检出不符时先修正检出。
无记录、原报告改变、版本锁、安装提交、登记身份、转存或专有构建记录变化会令复核返回 pending。
静态快照仅代表当时结果。复核不访问集群，也不验证证据签名。保护操作机与原始文件，模拟数据不得登记。
仓库中的两个平台状态仍需独立评审，不能用本机结果自动改写。

## 混合云试点验收矩阵

先执行 [P0 离线回归](ACM-OFFLINE.md)。加密状态、误选目标、并发中断和过期报告的模拟测试不计入下表。

**计划中的 P1 验收。** 先完成两侧单云验收，再在获授权的测试集群执行[架构提案](ACM-MANAGED-SERVICE.md)中的联合试点。现有 `platform-regression.yml` 和 `platform-acceptance.yml` 均不执行或登记下列项目。请在独立的脱敏报告中复制此表，每次试点记录日期、操作者、两侧组合版本、Hub 和 GitOps 版本、证据有效期与报告位置。

| 管理拓扑 | [集群管理](#混合云专项验收) | [应用交付](#混合云应用验收) | 证据编号 | 结论 |
|---|---|---|---|---|
| 受控互通，单 Hub | 待验收 | 待验收 | — | 待验收 |
| 物理或逻辑隔离，双 Hub | 待验收 | 待验收 | — | 待验收 |

每行执行通用项和对应拓扑的专项。两项均通过且证据有效，才能判定该行通过。任何一项失败则该行失败，缺测或证据过期时保留待验收。两行均通过才可声明覆盖两种拓扑。测试记录不得包含原始凭据、客户密钥或导入清单。

## 混合云专项验收

按[混合云架构](ACM-MANAGED-SERVICE.md#混合云架构)登记两个独立集群。先完成只读巡检，再使用明确获批的专用 Worker 池测试单侧变更。

| 场景 | 通过条件 |
|---|---|
| 注册与巡检 | 重复导入不产生第二条管理关系。AAP 只读巡检核对两侧身份，ACM 报告预设配置偏差，跨客户访问被拒绝 |
| 联合管理 | 同一客户两侧集群分别绑定正确身份。共同策略在两侧生效，专有云例外仅影响本域。仅针对一侧的 Worker 变更在另一侧无资源变化 |
| 目标隔离 | 模拟同名集群、错误云端点和错配凭据，在写入前拒绝。两侧的状态、作业日志和验收证据无凭据泄露 |
| 受控互通中断与恢复 | 仅中断跨云管理链路，验证两侧应用探测及本地卷读写正常。失联侧状态标为未知，中心停止向其写入。重连后核对现场变更，无重复扩缩容或过期作业重放 |
| 隔离双 Hub | 在无跨云连通条件下完成本地巡检、告警和策略包校验，记录两侧版本差异，核验无未授权数据出域 |
| 单侧解除管理 | 解除一侧管理再导入，核对两侧 ECS、磁盘、快照 ID 和卷数据，另一侧管理关系保持不变 |

分别记录互通和隔离模式的拓扑、脱敏集群标识、策略版本、演练时间、作业结果及证据位置。未演练的模式保留待验收状态。

## 混合云应用验收

按[ACM 应用管理与 GitOps 方案](ACM-MANAGED-SERVICE.md#混合云应用交付)使用专用测试命名空间和无状态样例，避开 CSI 停用、卸载等要求暂停 GitOps 的测试窗口。

| 场景 | 通过条件 |
|---|---|
| 仅公有云、仅 Apsara | 分别用独立测试发布验证两种选择。实际部署集群 ID 集合与审批清单完全一致，未选集群和其他客户命名空间零变更 |
| 双侧部署同一版本 | 两侧应用均为 `Synced` 和 `Healthy`，运行镜像与发布清单一致。从两域分别请求各自 Route，均返回 HTTP 200 和预期版本号 |
| 分批升级与回退 | 仅将一侧从 v1 升至 v2，另一侧持续返回 v1。模拟首批探测失败，停止推广，通过 Git 恢复首批至 v1，复验两侧。成功路径再验证两侧均升级到 v2 |
| 失联与恢复 | 在互通模式中断管理链路，两侧本地请求继续成功。失联侧无意外卸载，恢复后核对批准版本和实际版本 |
| 应用保留 | 两种拓扑均验证标签变化和解除管理后，已有应用仍可访问，未发生非预期删除 |
| 隔离交付 | 两个 Hub 在无跨域连接时，用同一发布清单独立完成本地部署和探测。摘要不符时停止发布，保留原版本 |

每次记录拓扑、发布编号、Git 提交、环境配置版本、期望与实际集群 ID、镜像摘要、同步和健康状态、探测结果及时间戳。分别报告目标成功数与目标总数、非目标变更数、从批准到探测成功的耗时和从回退指令到恢复的耗时。目标必须全部通过，非目标变更必须为零。缺少一侧证据或报告过期时不得判定双侧通过。
