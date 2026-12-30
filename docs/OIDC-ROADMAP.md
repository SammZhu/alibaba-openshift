# OpenShift on Alibaba · OIDC 与 STS 开发项清单

这份清单按工程交付和可验证结果拆分。P1、P2 是已有工作。P3.1 已有隔离方案及离线测试，P3.2 起的范围和编号尚未确认。离线通过只说明代码和模拟契约通过，不能替代云端授权、实际控制器运行和正式发行。

## 共同约束

- [alibaba-openshift](https://github.com/SammZhu/alibaba-openshift) 负责 Ansible 主入口、资源和部署编排，下表简称安装工程。
- [openshift-capi-alicloud](https://github.com/SammZhu/openshift-capi-alicloud) 负责 CAPA 控制器、Worker 和 Ignition。
- [alibaba-cloud-csi-operator](https://github.com/SammZhu/alibaba-cloud-csi-operator) 负责 CSI 组件的配置和运行态协调。控制器、驱动及 CCM 需要逐个核对真实凭据消费点。
- 三个上游工程保留独立运行、旧配置及原默认行为。新模式显式启用，运行失败时禁止静默使用旧密钥。AEVP 保留云端只读发现的 RAM AK/SK 与外部 STS 双认证。CAPA 原有凭据和新增 OIDC 工作负载身份应独立选择、按能力校验、分别审批及回归，不得静默回退。只读发现授权不等于安装授权，尚未接入的模式不开放。参见 [AEVP 设计](https://github.com/SammZhu/openshift-alibaba-aevp/blob/2bc84e2/docs/CLOUD-REGISTRATION.md#L44-L58)及[适配器](https://github.com/SammZhu/openshift-alibaba-aevp/blob/2bc84e2/backend/public_read/adapter.py#L21-L51)。
- AK/SK、基于基础密钥的 AssumeRole、基于 ServiceAccount 的 AssumeRoleWithOIDC 分开验收。创建云资源、切换 Issuer、切换生产镜像和撤信各需单独授权。

## P1 · 独立验证与安全退出

| 工作项 | 安装工程交付 | 验收与状态 |
|---|---|---|
| 身份设计和最小探针 | [独立入口](OIDC-P1.md)、计划、投射令牌、最小 Pod | 已实现。限定单一受众和主体，隔离控制面改动 |
| P1.4–P1.6 Route | [托管 Discovery 与 JWKS](OIDC-ROUTE.md)、独立操作环境、HTTPS 和幂等性 | 已试验。外部访问时延影响注册，保留可选路径 |
| P1.7 RAM | [Provider 和零权限角色](OIDC-RAM.md)、信任约束及漂移检查 | 杭州 OSS 路径曾实测通过。区分 IMS 注册和区域 STS |
| P1.8 探针构建 | [集群内构建和镜像摘要](OIDC-IMAGE.md) | 曾在 RHDP 验证。不能直接复用到期环境的摘要 |
| P1.8 切换和回滚 | [预检、快照、控制平面健康及正反例](OIDC-ISSUER.md#window-5) | 第五次窗口通过。记录脱敏分类，错误码本身不证明具体失败条件 |
| P1.9 退出 | [盘点、撤信、回滚、专用资源清理](OIDC-EXIT.md) | 已退出并恢复默认 Issuer，原实验资源不能假定仍可用 |
| P1.10 OSS | [杭州 OSS 公钥托管](OIDC-OSS.md) | 实测已用于注册。不得与含私密引导内容的 Ignition Bucket 混用 |

## P2 · 组件接入与兼容升级

| 编号 | 工程 | 开发项 | 验收与状态 |
|---|---|---|---|
| P2.1 | 安装工程 | 组件独立 Role、精确 SA 信任、策略生成、审计、创建与撤销 | [离线通过](OIDC-P2.md)。原 CCM 和 CSI 示例仅观察权限 |
| P2.2 | 安装工程 | 可选 worker-v2，限制 VPC、规格、计费、UID、命名空间和 PassRole | 离线通过，旧 worker 输出保留。真实 RunInstances 条件组合待验 |
| P2.3 | CAPA | OIDC、STS 缓存、按需刷新、并发签名、禁止回退 | [已审核源码](https://github.com/SammZhu/openshift-capi-alicloud/blob/57cc35fe10e1982f7b528547320d232883c7e8d4/docs/OIDC.md)离线通过，未发行 |
| P2.4a | CAPA | 大 Ignition 上传、下载签名、主动刷新、删除和日志脱敏 | 离线通过。上传前及签名前核对剩余寿命，旧 AK/SK 路径保留 |
| P2.4b | 安装工程 | [可选 OSS 最小权限和生命周期](OIDC-P2.md) | 离线通过。只允许专用前缀，拒绝覆盖其他规则 |
| P2.5a | 安装工程 | [08 独立入口](OIDC-CAPA-08.md)、离线计划、摘要与确认值 | 本分支实现。默认 08 不进入新路径 |
| P2.5b | 安装工程 | 注册集群、版本、OLM、RBAC、SA、Provider、JWKS、Role、可选 OSS 预检 | 本分支实现。任何缺项均应在写前停止 |
| P2.5c | 安装工程 | 仅替换 manager 的镜像和凭据来源，保留 webhook 与 API 身份 | 本分支实现。重复执行不产生新修订，禁止覆盖陌生模板 |
| P2.5d | 安装工程 | 原模板指纹、Secret 版本绑定、自动恢复和显式回滚 | 本分支实现。失败仍报告失败，回滚不依赖 RAM 可达 |
| P2.6 | CAPA、安装工程 | 候选镜像构建、扫描、来源证明、镜像仓库与摘要映射 | [本地构建、扫描及 08 核验通过](OIDC-CANDIDATE.md)。未发布，仓库可拉取性和启动待验 |
| P2.7 | 安装工程 | 09、11、12 创建扩缩与回收路径，检查残留 AK/SK 依赖 | [离线模拟通过](OIDC-WORKERS.md)。OIDC 下 09 只读、11 停用、12 维护已登记基础设施 |
| P2.8 | CSI 工程、安装工程 | 追踪实际 SDK、Secret、ServiceAccount 和挂载方式，拆分控制器与节点权限 | [P2.8 离线实现](OIDC-CSI.md)。真实卷操作、STS 与准入待 P3.6 |
| P2.9 | cloud-provider-alibaba-cloud、安装工程 | 同一 CCM 角色按控制器组合权限、双 SDK 刷新、分阶段部署与回滚 | [离线验证](OIDC-CCM.md)。实机节点初始化、路由、Service 变更及跨域拒绝待验证 |
| P2.10 | 安装工程 | 维护和卸载入口识别身份状态，分组件停止、撤信、验证和重入 | [离线演练](OIDC-LIFECYCLE.md)。保留共享 Provider，公有云在线 99 先检查工作负载，真实资源回收待验证 |

## P3 · 隔离实机验收与维护演练

| 编号 | 主责 | 验收条件 |
|---|---|---|
| P3.1 | 安装工程 | [隔离方案和 Ansible 预检](OIDC-P3.md)，检查账号、窗口、控制面、恢复快照及镜像。仅离线验证 |
| P3.2 | 安装工程、CAPA | 在授权窗口部署候选镜像，核对实际 Pod、投射卷、SA 和无静态密钥回退，完成一次无副作用的授权读取 |
| P3.3 | CAPA | 专用 Worker 创建、加入、扩缩和删除，验证错误 SA、VPC、规格、标签及传递角色的拒绝 |
| P3.4 | CAPA | 验证内联和 OSS 两种引导、节点内网下载、延迟启动、过期拒绝及孤立对象清理 |
| P3.5 | 各组件 | 跨多个 STS 会话运行，演练投射令牌轮换、并发调谐、STS 短时不可用和恢复 |
| P3.6 | CSI、CCM | 用真实存储和网络工作负载验收各自生命周期及最小权限边界 |
| P3.7 | 安装工程 | 演练 JWKS 更新、CA 轮换、密钥过渡、旧版升级、显式回滚和控制面健康检查 |
| P3.8 | 安装工程 | 退出时盘点、撤信、等待存量会话失效、复查资源及费用，第二次执行无额外变更 |

## P4 · AEVP 对接与交付（建议）

| 编号 | 主责 | 验收条件 |
|---|---|---|
| P4.1 | AEVP | 输入校验、权限边界和审批分离，保留 AK/SK 和外部 STS 选择，另设工作负载身份选项，不收集 JWT、STS 凭据或签名 URL |
| P4.2 | AEVP、安装工程 | 直接调用已验证的 Ansible 入口，区分计划、预检、变更、恢复和退出，不复制控制器逻辑 |
| P4.3 | 三个上游工程 | 独立 CI、旧入口回归、镜像摘要、组合锁和版本兼容矩阵均可追溯 |
| P4.4 | AEVP | 形成脱敏验收报告、异常定位与恢复记录，验证断点恢复和重复执行 |
| P4.5 | 各工程 | 同步 README、操作指南、离线包与升级说明，经明确批准后再发行和推广 |
