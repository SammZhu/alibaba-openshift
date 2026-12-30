# 原生安装、维护与凭据选择

[可选 P1 身份实验](OIDC-P1.md)仅用于独占的公有云测试集群。仓库安装完成 07 或已有健康 RHDP 集群后，从 ansible 目录单独运行 `playbooks/identity-oidc.yml`。默认 `plan` 只读。旧版角色迁移前先看 [RRSA 只读对照](OIDC-RRSA-AUDIT.md)，确认仅 Action 不同后按 RAM 指南执行 `migrate_role`。核对 [IMS 与 STS 接入点](OIDC-RAM.md#endpoints)。[杭州 OSS 独立发布与对照](OIDC-OSS.md) 和 [Route 指南](OIDC-ROUTE.md)的 `publish` 写入托管资源，[独立 RAM 准备](OIDC-RAM.md)的 `prepare_ram` 可创建 Provider 和 Role。见 [内置仓库探针构建](OIDC-IMAGE.md) 和 [P1.8 预检、切换与回滚](OIDC-ISSUER.md)。`preflight` 只读。首次切换用 `switch` 或联合入口 `apply`，均须明确授权和恢复快照。回滚使用独立 Playbook。`verify` 会创建和删除临时 Pod。

**[P2 组件身份](OIDC-P2.md)**　在 ansible 目录运行 `ansible-playbook -i inventory.yml playbooks/identity-oidc-components.yml -e @oidc-p2.example.yml` 仅离线生成计划。CAPA 保留原 worker 配置。新候选 worker-v2 需显式指定机器命名空间和按量规格，尚待云端验证。可选 Ignition OSS 需另审私有 Bucket 和自动过期范围。默认 CCM 和 CSI 示例仅提供观察权限。默认 08 沿用原认证方式。已安装的 CAPA 可单独[切换 OIDC 或回滚](OIDC-CAPA-08.md)，前向切换须先[核验候选镜像](OIDC-CANDIDATE.md)，参见[开发项清单](OIDC-ROADMAP.md)。共享 Provider 退场前必须先独立核对并撤销 P2 权限。

> [P3.1 隔离实机验收方案及预检](OIDC-P3.md)　默认仅离线规划。初始环境和镜像分开核验，尚未实机验收。

> [P2.10 维护与卸载](OIDC-LIFECYCLE.md)　先恢复旧认证，核对残留 Pod，再逐组撤信并验收。在线 99 检查工作负载，P1 退出不得用于共享 Provider。仅离线验证。

> [P2.9 CCM 身份迁移](OIDC-CCM.md)　公有云已安装集群可离线规划节点、路由及负载均衡权限。默认仅节点查询，候选镜像未发布。切换包含停机窗口，原安装认证保持不变。

> [P2.8 CSI 身份迁移](OIDC-CSI.md)　Disk 与 NAS 的控制器和节点分别绑定角色。默认认证不变。候选 Operator 和新 CRD 尚未发布，仅离线验证。切换后须先回滚再运行原 08 或变更后端。

> [P2.7 Worker 身份指南](OIDC-WORKERS.md)　原 AK/SK 和 AssumeRole 命令保持默认。08 切换 OIDC 后，09、12 须带审批文件及 `-e capa_worker_identity=oidc`。此时 09 只读，11 停用，12 仅维护已登记的基础设施。仅离线验证。


**RHDP 退出**　到期前按 [P1.9 退出指南](OIDC-EXIT.md) 使用 `playbooks/identity-oidc-exit.yml`。默认 audit 只读。先撤信，切换过 Issuer 时独立回滚，确认会话到期后再清理。双托管分别盘点和清理，内置构建需额外指定 `oidc_exit_build` 和原摘要文件。删除冲突时停止并重新盘点。99 不执行此步骤。杭州 OSS 的 RHDP 正反例和退出复跑已通过，未验证生产安装或业务授权。

按 [QUICKSTART](../QUICKSTART.md) 在操作机准备工具、inventory、group_vars/all.yml 和安装输入。从仓库根目录进入 ansible。下面四个命令分别用于预检、安装、安装后配置和已登记集群的安全审计。请按阶段选择，安装会变更资源。

```bash
cd ansible
ansible-playbook -i inventory.yml playbooks/00-preflight.yml
ansible-playbook -i inventory.yml playbooks/site.yml
ansible-playbook -i inventory.yml playbooks/site-post.yml
ansible-playbook -i inventory.yml playbooks/platform-security-audit.yml
```

无需 Portal、OpenBao、作业套接字或平台 EE。保留仓库内的 tasks 和 filter_plugins。离线 platform-pilot.yml 是审查工具，需要单独的计划输入。

- 公有云操作机使用支持 `aliyun oss ls --profile NAME` 的阿里云 CLI。先在本机配置命名 Profile，再将 aliyun_profile 设为同名。使用测试桶核对读权限。旧版 CLI 若拒绝该选项，请先升级，不要切换默认账号绕过。不要在仓库内保存凭据。
- 操作机的原生 aliyun oss 命令显式选择 Profile。自定义客户端自行负责身份选择。Apsara 沿用其环境和客户端。远端镜像机沿用实例角色。CCM 等需要直接读取密钥的组件仍有各自前提，不能由 OSS 测试推断其支持所有临时身份。
- AEVP 可选调用沿用原 Playbook。受限读取只用于乌兰察布 00 预检，需作业绑定和显式启用或现有 EE 私有套接字。02、10 拒绝受限读授权。不要向其他阶段传递受限读身份。不要在已经绑定的作业中切回本地身份。详见[离线凭据测试](STS-OFFLINE.md)。

## 公有云 RAM Role + STS

适用于原生 split 安装。操作机使用阿里云 CLI 的 [RamRoleArn 模式](https://help.aliyun.com/zh/cli/ram-role-credentials)获取临时凭证。源用户仍有长期 AK，管理员应仅允许它对指定 ARN 执行 `sts:AssumeRole`，并在目标角色的信任策略中允许该用户。将 [基础设施权限](../README.md#required-ram-managed-policies)按需授予角色。预先准备角色，本流程不会创建授权或修改信任关系。

在操作机交互配置，按提示输入源用户密钥、STS 地域、安装角色 ARN、会话名和默认地域。第二条命令用于 08 和 08e，输入独立组件用户的密钥。CLI 配置会切换当前 Profile，请留意其他工具的默认身份。保护好 `~/.aliyun/config.json`，仅允许本人读写。

```bash
aliyun configure --mode RamRoleArn --profile ocp-installer
aliyun configure --mode AK --profile ocp-components
aliyun sts GetCallerIdentity --profile ocp-installer
```

在 `ansible/group_vars/all.yml` 中替换以下字段，ARN 请从角色详情复制。

```yaml
aliyun_profile: ocp-installer
installer_role_arn: "acs:ram::1234567890123456:role/ocp-installer"
component_ak_profile: ocp-components
```

按本页开头命令执行 00，再按 QUICKSTART 执行 site 和 site-post。00 应显示角色校验通过并完成 OSS 读取。用错账号或角色应在访问业务资源前失败。各阶段通过命名 Profile 调用 CLI，由 CLI 处理换票。上线前在测试账号核查操作审计中的实际角色、跨过会话期限的大文件传输、ROS 创建与回收。离线测试无法证明这些行为。

留空 `installer_role_arn` 保留原有模式，不执行角色检查。CAPA、CSI、CCM 仍共用静态 AK，不能用安装角色的临时凭证填充长期 Secret。请为组件按需授权并独立轮换。OADP 仍使用专用配置。Apsara、AEVP 受限作业、自定义客户端和旧脚本不在此模式范围内。

## 隔离回归

仓库根目录使用 ansible-core 2.18、Git、jq 和 curl。测试只导出 Git 索引文件，开发时先暂存待测改动。

```bash
env -i ANSIBLE_REMOTE_TEMP="$(mktemp -d)" PATH="$PATH" HOME="$(mktemp -d)" ansible-playbook -i localhost, ansible/tests/native.yml
```

门禁逐个列出默认任务，实际运行模拟 Agent 预检、Worker 峰值检查和凭据选择正反例。不会执行完整云安装、资源删除或真实集群维护。业务入口的具体输入见 [Ansible 指南](../ansible/README.md)。

STS 安装时还会核对组件 Profile 与源 Profile 的 AccessKey ID。使用不同名称重复配置同一 AK 会被拒绝。请独立核对两者所属的 RAM 用户，两个不同 AK 也可能属于同一用户。
