# 公有云 CLI 与 OSS 短期凭据验证

从仓库根执行。依赖 Podman、本地 localhost/aevp-field-ee:dev（含 aliyun 3.3.15、Ansible 和 cryptography）及 Ansible 控制端。不要使用真实库存或密钥。
```sh
python3 -B tests/lease_contract.py
ansible-playbook -i localhost, ansible/lease-test.yml
podman logs aevp-upstream-soak2
podman wait aevp-upstream-soak2
```
仅运行快速验证可追加 `-e lease_long=false` 并跳过 logs 和 wait。默认 Playbook 先运行快速验证，再启动后台任务。启动成功不表示验收通过。任务运行中可用 `podman exec aevp-upstream-soak2 cat /tmp/lease-progress` 查看经过秒数和累计签发数。完成后核对退出码 0、Ansible failed=0 和输出至少 10800 秒。下一次运行前仅移除确认已结束且已保留结果的同名实验容器。

预检和导入阶段均有 offline-lease 标签，容器只运行专用验证任务。每约 15 秒调用实际 CLI 的 ECS DescribeRegions 和 OSS ls，检查两种协议携带的合成身份与令牌。TLS 服务只绑定回环，容器无外部网络。定时签发由本地模拟，90 秒寿命，剩余 20 秒前后触发换证。间隔超过 45 秒即判失败。未验证云端 STS、上传或完整集群安装。禁止把模拟服务当作真实凭据源。

读适配器约定作业专用 Unix 套接字 /run/aevp-job/sts.sock。请求按行发送 operation 与 binding，回复必须匹配并提供 AccessKeyId、AccessKeySecret、SecurityToken、expires_epoch。只支持乌兰察布白名单读取，单次命令最长 15 秒，按次取用，不重放写操作。实际代理需独立校验执行身份、授权、区域及资源范围。当前没有部署真实签发服务。受限预检要求有效 AEVP_LEASE_BINDING，并显式启用 aevp_read_lease 或由现有 EE 提供私有套接字。单独残留绑定会拒绝执行，导入及 Worker 镜像写阶段拒绝；默认上游独立模式保留原配置。临时环境变量仍可被同一特权域观察。

<a id="oss-resume"></a>
## OpenBao 与 OSS 断点续传联合演练

从 Portal 仓库根目录运行。需要含 cryptography 的 Ansible 控制环境、Podman、本地 quay.io/openbao/openbao:2.7.4 和 localhost/aevp-field-ee:dev（含 aliyun 3.3.15）。默认上游目录为 Portal 同级的 upstream-sts，其他位置追加参数 `-e lease_dir=/绝对路径/ansible/files/lease`。仅使用已审查的测试代码。

```sh
ansible-playbook -i localhost, tests/bao/transfer.yml
```

一次性 OpenBao 与代理共享断网回环，独立 EE 只读挂载任务套接字目录。无需提供任何密钥。测试代理按任务和操作核对合成 KV 授权，通过受限 AppRole 每次重新读取。模拟 OSS 仅校验临时身份与令牌，不验证云端签名。第 3 片中断后换票续传。检查输出仅一次 init、分片 1 至 6 顺序完成、SHA256 与撤销检查均 PASS、failed=0。测试包括拒绝不同任务、删除操作和源文件变化。撤销测试覆盖后续取票，未使已发票据即时失效。演练不启用正式上传，不覆盖真实 STS、生产审批或跨容器持久恢复。

### 安装审批、传输取消与 EE 重建

从 Portal 根目录运行，沿用上节镜像和目录配置。还需要本地 docker.io/library/postgres 镜像和安装了 Portal 后端依赖的 Ansible Python 环境。

```sh
ansible-playbook -i localhost, tests/bao/lifecycle.yml
```

1. 临时 PostgreSQL 装载精简表及正式 custody.eligible 视图。以合成计划调用 install_gate.handle，检查待批拒绝、自审拒绝及独立复核。清单生成、执行记录和确认记录使用测试数据。测试适配器逐条执行 SQL，不验证生产事务并发、HTTP 身份或 FreeOTP。
2. 代理通过控制进程逐次查询任务资格。使用 34 秒模拟票据和真实时钟。第 3 片阻塞时 CLI 在到期前约 10 秒停止并自动换票。第 4 片传输中等待首票过期，检查第二张票仍有效。续传使用独立进程。
3. 调用 execution.cancel，检查 Cancelling、停止 CLI、拒绝继续取票。撤销由客户端主动执行，不能使外部已发票据立即作废。
4. 删除旧 EE，隔离库重置审批状态并更换执行标识，重新复核后新 EE 挂载同一临时工作卷。合成 OSS 从卷恢复前三片，CLI 应只补 4 至 6 片且整包 SHA-256 相符。禁止照搬测试库重置过程到现场。

核对三项 PASS 和 failed=0。此入口仅验证隔离链路，不用于生产部署或云端上传。
