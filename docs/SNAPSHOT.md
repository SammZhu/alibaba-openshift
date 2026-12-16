# Mirror snapshot lifecycle

> 先按[销毁手册](TEARDOWN.md)完成归属登记、数据备份和同目标预览。只拆 mirror 前必须先退役集群。以下重建示例针对 Assisted 安装。


阿里云 ECS snapshot 是这套自动化里**省时间最多**的一环：保留得当，
mirror 重建从 ~70 min 压到 ~10 min。但快照逻辑分散在 03/04/05/99 四个
playbook 里，又跟自定义 image、AI cluster、ECS image 互相耦合 ——
本文集中讲清楚生命周期、互斥规则、典型恢复路径。

> **配套阅读**：
> - [`docs/TEARDOWN.md`](TEARDOWN.md) — 销毁矩阵 + 各 flag 组合的下次重建路径
> - [`docs/MIRROR.md`](MIRROR.md) — mirror registry 整体架构、成本、oc-mirror 故障排查
> - `ansible/playbooks/05-verify-mirror.yml` — snapshot 创建实现（含 sanity check）
> - `ansible/playbooks/03-create-mirror-stack.yml` — fast-path 恢复实现
> - `ansible/playbooks/99-teardown.yml` — snapshot / image / state 联动删除

## 现行流程

05 只拍 vdb 数据盘。Quay 数据、容器存储、Postgres 和恢复所需的服务文件随数据盘保存。
03 从标准系统镜像启动 vda，通过 `MirrorDataDiskSnapshotId` 恢复数据盘。
设计背景见 [vdb 持久化](mirror-vdb-persistence.md)。

| 阶段 | 预期行为 |
|---|---|
| 03 | 读取 `mirror_snapshot_data_id` 并核对 OCP 版本。版本缺失、不符或确认快照已不存在时走完整导入路径。 |
| 04 | 检查镜像服务和就绪标记，按需导入。 |
| 05 | 检查 Quay、容器存储和 `/var/lib/quay-storage/mirror-ready`，等待新快照完成，默认挂载临时盘验证内容。成功后写入 ID、源盘、栈、VPC、地域、配置名及版本。 |
| 99 | 默认保留快照。仅在显式选择删除且创建记录和实时查询完全匹配时删除当前数据快照。 |

### 重建与历史记录

- 04 确认无需导入并在同一流程传递 `mirror_imported=false` 时，05 复用原种子。
  单独执行 05 时该变量默认为 true，可能生成新快照。需要跳过创建时使用 `-e mirror_snapshot_enabled=false`。
- 若想完整重建，按原安装入口给 03 传入 `-e mirror_restore_from_snapshot=false`，提前备齐镜像包。
  恢复后核对 IP、证书、镜像内容、安装记录和业务依赖，再决定能否复用 Assisted 配置。
- 重拍前备份状态，留存旧 ID 和恢复证据。05 不会按名称删除历史快照。已保留的历史快照可能继续计费。
  创建过程失败时检查临时盘和本轮快照，保留原备份，避免反复创建。旧系统盘快照和派生镜像单独核查。
- 99 在删除前核对快照 ID 和 `SourceDiskId`。无创建记录、跨栈继承的种子、分页不完整或结果冲突都会阻止自动删除。
  `teardown_preserves_ai=true` 与 `delete_mirror_snapshots=true` 互斥。
  删除被拒绝时检查原账号、创建日志和备份依赖。不要篡改状态或按名字批量删除。

### 只读核对

仅限集群已经退役、mirror 栈仍存在的环境。在安装仓库根目录运行，核对预览中的
`mirror_snapshot_to_delete` 与 05 记录一致。其他目标和执行步骤见[销毁手册](TEARDOWN.md)。

```sh
ansible-playbook -i ansible/inventory.yml ansible/playbooks/platform-teardown-plan.yml -e teardown_target=mirror -e delete_mirror_snapshots=true
```

## 历史故障记录 P3-COST.6 — fast-path 的 invariant：marker 必须入 snapshot

### 现象

snapshot 在状态文件里有，03 fast-path 也成功用它启了 mirror ECS，但
**Phase 04 仍然跑完整的 25 min 准备流程** — 即 fast-path 实际只省了 ECS
启动时间（~10 min），没有省 oc-mirror import（~15 min）+ 30 GB OSS
download（这次因 #35 走 internal endpoint 不要钱了，但浪费 mirror ECS
时间）。

实测 2026-06-04：6-1 拍的 snapshot 不含 `/var/lib/mirror-ready` marker，
6-4 fast-path 起 ECS 后 04 看 `test -f /var/lib/mirror-ready` 失败 → 跑
full prep。snapshot ¥29/月在交白钱（仅省 ECS 启动时间，价值~3 min/次）。

### 根因

snapshot 是否真节省时间，取决于 **marker 是否在 snapshot 里**。Marker
由 04 在 `Stage CA cert + write mirror-ready marker` 任务写入；05 在 04
结束之后才拍 snapshot。理论上 marker 应该在 snapshot 里。

历史 bug：commit b72f4a0 之前，marker 写在 04 末尾（CCM/CAPA pre-pull
之后）。如果 04 在 marker 写入前任何地方报错（如 commit cfe5f6b 之前
quay 502 抓 CAPA 时），05 不会执行（site.yml 顺序），但操作员手工补救
后单独再跑 05 时 marker 仍未写 → snapshot 里没 marker。

### 现行检查

04 和 05 使用数据盘上的 `/var/lib/quay-storage/mirror-ready`。05 拍摄前检查该标记，
缺失时先查明 04 没有完成的原因，重跑 04 并验证镜像内容，再运行 05。
