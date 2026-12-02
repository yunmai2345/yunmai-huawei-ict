# Redis 键设计与并发语义

所有键使用 `yunmai:` 配置前缀。真实 Redis 中的 TTL 均由服务端设置，进程崩溃后不会留下永久任务状态。

| 场景 | 键 | 类型 | TTL | 语义 |
| --- | --- | --- | --- | --- |
| 任务状态 | `yunmai:task:{task_id}:status` | Hash | 建议 24h | `status/progress/step/result_ref/error_code/updated_at`；每次更新续期 |
| 告警去重 | `yunmai:alert:dedup:{fingerprint}` | String 计数 | 10m | `fingerprint` 为稳定字段的 SHA-256；`INCR` 首值 1，后续值表示窗口内重复次数 |
| 诊断限流 | `yunmai:rate:diagnosis:{subject}:{window}` | String 计数 | 60s | 固定窗口 30 次；超限返回 429 |
| 审批限流 | `yunmai:rate:approval:{subject}:{window}` | String 计数 | 60s | 固定窗口 10 次 |
| HTTP 统一限流 | `yunmai:rate:http:{subject}:{window}` | String 计数 | 60s | 第 6 步边界桩，默认每主体 600 次；主体尚不是可信认证身份 |
| 幂等键 | `yunmai:idem:{scope}:{key}` | JSON String | 24h | 首次 `SET NX EX`；同摘要为 replay，不同摘要为 conflict |
| 缓存探针 | `yunmai:health:{uuid}` | String | 30s | 写后读取并删除 |
| 模拟诊断运行 | `yunmai:task:{run_id}:status` | JSON 或 Hash | 24h | `running/completed/failed`、`progress`、`step`、`result_ref` |
| 模拟告警去重 | `yunmai:alert:dedup:{sha256}` | String 计数 | 10m | 指纹含场景、注入、来源、类别和稳定信号；重复诊断返回累计次数 |
| 恢复演练状态 | `yunmai:task:{drill_id}:status` | JSON 或 Hash | 24h | `running/dry_run_passed/verified/rolled_back/failed`、进度和结果引用 |
| 恢复演练幂等 | `yunmai:idem:recovery_drill:{idempotency_key}` | JSON String | 24h | 保存请求摘要和 `in_flight`；相同摘要 replay，不同摘要 conflict |

## 原子操作

- 告警去重和限流使用 Lua 将 `INCR` 与 `EXPIRE` 合并为原子操作，避免“计数成功但无 TTL”的永久键。
- 幂等获取使用 Lua 执行“查存在，否则 `SET NX EX`”，避免并发请求同时获得执行权。
- 任务状态使用 Pipeline 原子提交整组 Hash 字段并设置 TTL。
- 模拟诊断失败时缓存状态写为 `failed`，数据库 `diagnostic_runs.status` 同步写为 `failed`；数据库为最终事实。

## 幂等响应

业务层只接受以下三态：

| 状态 | 动作 |
| --- | --- |
| `acquired` | 当前请求获得执行权，应尽快写为 `in_flight` |
| `replay` | 请求摘要相同，返回已有结果或继续等待 |
| `conflict` | 相同业务键对应不同摘要，返回 409，不执行 |

`recovery_drills` 还使用 `idempotency_key` 数据库唯一约束作为第二道幂等保护。Redis 只用于快速控制，最终事实、请求摘要、合成指标、验证矩阵和回滚结果以 RDS 记录为准。

## 容量与可观测性

- 避免把完整日志写入 Redis；只保留任务摘要和 OBS/RDS 引用。
- 对 `dedup` 的重复计数可导出到指标，但不无限追加成员。
- 监控命中率、限流拒绝数、幂等冲突数、任务状态 TTL 和 Redis 内存使用。
- 单机 Redis 是竞赛演示规格；生产关键控制不能依赖单副本，需评估主备/集群和高可用策略。

