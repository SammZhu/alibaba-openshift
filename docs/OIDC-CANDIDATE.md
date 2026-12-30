# P2.6 · CAPA 候选镜像离线核验

## 边界

本流程只构建和核验本地候选，不推送、不改发行锁、不更新镜像仓库或集群。原有默认 08、AK/SK、AssumeRole 和 Apsara 08b 构建路径继续使用原入口。以下要求针对独立的公有云 CAPA OIDC 切换。

## 两仓交接

1. 在 openshift-capi-alicloud 的审核提交执行[来源测试、构建和扫描](https://github.com/SammZhu/openshift-capi-alicloud/blob/57cc35fe10e1982f7b528547320d232883c7e8d4/docs/OIDC-CANDIDATE.md)。构建模式只生成 build.json 和本地镜像，需 scan 模式通过后生成的 candidate.json。不得把示例摘要用于真实部署。
2. 审核员独立核对来源提交、构建环境、CA 文件、Trivy 可执行文件、漏洞库和结果。只交接受保护目录中的 image/ 和 candidate.json。不要转交源码临时目录、原始扫描报告、密钥或扫描缓存。
3. 通过独立可信渠道冻结下列四项，写入交接目录之外的锁文件。candidate.json 的 SHA256 绑定原始文件字节，重新格式化也会导致拒绝。锁文件由审核方提供，不得在部署时从待验目录自动生成。

```yaml
capa_candidate_dir: /secure/candidates/capa-reviewed
capa_candidate_source: "<CAPA 源码完整提交，40 位小写十六进制>"
capa_candidate_sha256: "<candidate.json 的 SHA256，64 位小写十六进制>"
capa_oidc_digest: "sha256:<OCI manifest 的 64 位小写十六进制摘要>"
```

capa_oidc_digest 不是压缩包、index.json、镜像配置或 manager 的摘要。验证器要求指定源仓库、quay.io/samzhu/openshift-capi-alicloud、单个 Linux amd64 清单、固定非特权用户和入口。它逐层复算配置、压缩层、解压层、manager 和 CA 的 SHA256，核对来源标签、扫描策略和时间。扫描时间与数据库更新时间都须在过去 72 小时内。失败时保留拒绝，重新构建、扫描并复核新锁。证据摘要只能验证内容与独立审批一致，不提供发布者签名，也不保证仓库可拉取。

## 离线入口

从仓库根进入 ansible 目录，在 Bash 中把 LOCK 设为审核锁文件的绝对路径。第二条计划命令用合成 P2 参数，只验输入与交接，不访问集群。

```bash
cd ansible
ansible-playbook -i inventory.yml playbooks/verify-capa-candidate.yml -e "@${LOCK:?}"
ansible-playbook -i inventory.yml playbooks/08-deploy-post-install.yml --tags capa_identity \
  -e @oidc-p2.example.yml -e @oidc-capa-08.example.yml -e "@${LOCK:?}" -e capa_identity_action=plan
```

## 08 接入与恢复

[08 操作指南](OIDC-CAPA-08.md)的现场 INPUT 需包含与锁文件一致的四项，其他字段仍用原环境批准值。plan 不带证据字段时保留 P2.5 的离线示例行为，不代表核验成功。只要提供目录、源码或证据摘要中的任一项，就必须提供完整锁。preflight 和 apply 每次都在访问集群之前完成本地校验，无法只凭镜像摘要部署。获批分发后还须独立确认目标仓库保留该 manifest 摘要、节点可拉取以及回滚镜像可用。

rollback 使用原有冻结配置中的候选镜像摘要来匹配部署指纹，不依赖候选目录、证据时效或扫描器。禁止以回滚名义切换其他镜像。

## 离线回归

从仓库根目录在含 ansible-core 2.18 的 Python 环境执行。

```bash
python3 -B ansible/tests/p2/test_candidate.py
python3 -B ansible/tests/p2/test_deploy.py
```

覆盖篡改来源、证据摘要、镜像摘要、三个 OCI 数据块、平台、扫描策略和过期数据库。模拟 08 验证坏证据在写入前被拒，删除证据后仍能恢复原 Secret 引用。本机另以真实 Go 交叉编译、Trivy 离线扫描产物运行上述两个 Ansible 核验入口。未在集群启动镜像。
