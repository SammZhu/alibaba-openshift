# P2.5 · Phase 08 切换 CAPA 身份和回滚

普通 08 保留安装角色检查。显式设置 installer_role_arn 后，capa_identity 的 preflight 和 apply 要求 oidc_profile 与 aliyun_profile 相同，并验证实际调用者。离线 plan 和独立 rollback 不依赖该云会话。

> [P2.10 维护与卸载](OIDC-LIFECYCLE.md)　先恢复旧认证，核对残留 Pod，再逐组撤信并验收。在线 99 检查工作负载，P1 退出不得用于共享 Provider。仅离线验证。

> [P2.7 Worker 身份指南](OIDC-WORKERS.md)　原 AK/SK 和 AssumeRole 命令保持默认。08 切换 OIDC 后，09、12 须带审批文件及 `-e capa_worker_identity=oidc`。此时 09 只读，11 停用，12 仅维护已登记的基础设施。仅离线验证。


只面向**已完成普通 08 安装且登记了归属的公有云集群**。这是独立分支上的离线验证功能。没有发布候选镜像，也没有变更默认发行摘要。不要把 v0.1.26 或示例摘要当成支持 OIDC 的镜像。

**P2.6 更新**　preflight 和 apply 需要[候选目录和独立审核锁](OIDC-CANDIDATE.md)。旧版离线计划和回滚继续可用。未提供核验材料的示例计划不会验证镜像。

## 可直接运行的离线计划

从仓库根目录进入 ansible。以下命令不访问集群、云端、凭据配置或现场 state.yml。

```bash
cd ansible
ansible-playbook -i inventory.yml playbooks/08-deploy-post-install.yml --tags capa_identity \
  -e @oidc-p2.example.yml -e @oidc-capa-08.example.yml -e capa_identity_action=plan
```

只报告候选和回滚镜像以及是否启用 OSS。查看角色、策略和环境变量用 [P2 计划](OIDC-P2.md)。第二个文件整体替换第一个文件的 p2_components。独立模式只在操作机执行，未动态创建 jumphost 时第二个 play 会提示无匹配主机。核对第一个 play 的结果。

## 授权窗口之前

1. 保留 08 的登记状态、安装清单、原镜像和既有 alibaba-creds。原 AK/SK 或基于基础密钥的 AssumeRole 均应通过该 Secret 引入。确认原凭据仍有效且可回退，冻结轮换、镜像更新、GitOps 写入和 Worker 创建。切换不撤销原身份，也不验证密钥有效性。
2. 先完成 [P2 身份准备](OIDC-P2.md)。使用同一份经过审核的 worker-v2 配置，核对信任、控制器 SA、精确基础设施 UID、命名空间、VPC、规格、可选节点角色和 OSS。真实环境不得复用已退出的 P1 资源。
3. 使用含 [CAPA P2.4](https://github.com/SammZhu/openshift-capi-alicloud/commit/58a744d7dc43a29a5f75a1863e127aaf4cf58e9f) 的审核构建。核对来源、镜像摘要及集群拉取能力。capa_oidc_digest 必须不同于发行和原摘要。capa_previous_digest 默认取当前 vars/images.yml 的 capa_release_digest，若实际不同则明确填写。两者均使用 quay.io/samzhu/openshift-capi-alicloud 和 sha256 摘要。镜像可用性及来源需要独立审核，格式校验无法证明镜像内容。
4. 在仓库外冻结输入文件，包含完整 P2 参数、两个镜像摘要以及 capa_candidate_dir、capa_candidate_source、capa_candidate_sha256，不含动作或确认值。安装侧 region、cluster_name、openshift_version 和路由使用原受控配置。操作机需可通过 oidc_kubeconfig 直接访问同一集群，并可访问原登记路由。P2 的云端权限为只读。Kubernetes 身份需具备原安全审计读取权限、读取目标 Deployment 和指定 Secret、观察 rollout 及变更时 patch 该 Deployment 的权限。不要开启命令跟踪或保存原始 API 输出。

## 现场命令参考

仅在获批后，从 ansible 目录在同一个 Bash 会话执行。INPUT 是上述受保护文件的绝对路径。ACCOUNT、CLUSTER_ID、DIGEST 分别为审核过的账号、管理集群 UUID 和候选 sha256 摘要。必须直接运行 08，单独选择 capa_identity 标签，禁止搭配其他标签、跳过任务或通过 site 入口调用。

```bash
CAPA08=(ansible-playbook -i inventory.yml playbooks/08-deploy-post-install.yml --tags capa_identity -e "@${INPUT:?}")
"${CAPA08[@]}" -e capa_identity_action=plan
"${CAPA08[@]}" -e capa_identity_action=preflight
```

preflight 只读查询云端和集群，刷新操作机本地 security-audit.json。校验登记归属、两个路由的集群 UUID、OCP 版本、OLM 和 RBAC、当前 Deployment 健康、Issuer、Discovery、JWKS、CA、Provider、SA、RAM Role、策略和挂接。启用 OSS 还要求已存在准确的生命周期规则。没有创建 RAM、写入 OSS、修改 Issuer、签发工作负载令牌或发起业务请求。

```bash
"${CAPA08[@]}" -e capa_identity_action=apply -e capa_identity_reviewed=true \
  -e "capa_identity_confirm=apply/${ACCOUNT:?}/${CLUSTER_ID:?}/${DIGEST:?}"
```

apply 会重新预检。支持单 manager、原 Secret 引用、原 webhook 证书挂载及指定 SA 的直接部署。拒绝陌生环境变量、其他容器、额外挂载和受其他控制器管理的 Deployment。通过 JSON Patch 同时测试 UID 和 resourceVersion，切换镜像、移除 envFrom 并仅添加计划里的身份字段、独立 STS 主机及只读投射卷。保留常规 API 令牌和 webhook。可选 OSS 取自同一计划，不在这里配置 Bucket 或机器 CR。

Deployment 注解 capa.openshift.io/oidc-transition 保存恢复校验指纹及原 Secret 引用格式标志。指纹绑定原 Pod 模板、Deployment UID、Secret UID 和版本、候选镜像、身份环境及 Issuer。输入文件是恢复所需的一部分，必须保留。注解不保存密钥或模板，不能代替备份或针对有权修改 Deployment 的管理员的访问控制。

**验收**　等候 rollout 后回读模板。再次执行 apply 应保持 Deployment 修订不变。动态 inventory 和本地审计报告可能产生 changed 计数。Pod Ready 只证明启动，控制器在首次签名时才调用 AssumeRoleWithOIDC。另行授权后再验收实际临时凭据获取、跨会话刷新、节点加入、回收和反例拒绝。无人值守期间不要把 08 复跑当成持续健康监控。

## 显式回滚与故障处理

```bash
"${CAPA08[@]}" -e capa_identity_action=rollback -e capa_identity_reviewed=true \
  -e "capa_identity_confirm=rollback/${ACCOUNT:?}/${CLUSTER_ID:?}/${DIGEST:?}"
```

使用同一份冻结输入。回滚不查询阿里云或 OIDC 服务，仍需原集群登记、API 可用、原 Secret 版本与模板指纹匹配。恢复原镜像和原 Secret 引用，移除本次新增的卷、挂载、身份变量及注解。重复执行只核对原绑定和健康。撤信和清理属于另一个独立授权窗口。

切换写入、滚动或回读失败时会尝试重新检查原绑定并恢复，恢复成功仍返回失败。遇到进程中断、集群不可达、Secret 轮换、并发修改或指纹不符，保留现场，恢复访问后重新盘点。禁止直接删除注解或强制覆盖漂移。正常 08 发现已切换的控制器会停止，避免重新注入静态凭据。完整重跑 08 前应先按本节回滚。

## 离线回归

从仓库根目录在含 ansible-core 2.18 的 Python 环境执行。测试复制 08 到临时目录，用模拟命令及合成登记状态，检查实际补丁、失败恢复、输出脱敏和幂等性。

```bash
python3 -B ansible/tests/p2/test_deploy.py
```

相关入口见[开发项清单](OIDC-ROADMAP.md)与[通用安装后指南](POST-INSTALL.md)。

本次本地回归共 11 个场景。覆盖离线计划、缺少独立标签、证据摘要错误、只读预检、缺少策略挂接、滚动失败后自动恢复、正常切换和复跑、Secret 版本漂移拒绝、移除模拟 RAM 挂接与候选证据后的独立回滚及再次回滚。比较模拟 Deployment 完整对象以验证复跑不写入。旧版 Secret 注入和维护轮换回归也已通过。尚未对真实集群执行切换。
