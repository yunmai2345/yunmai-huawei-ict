# 模拟数据与诊断

## 范围

第 2 步只模拟华为云观测数据，不访问真实云 API。默认 `SQLiteDatabase + InMemoryCache`，目标费用为 ¥0，MaaS 调用次数为 0。

每次注入固定使用一个 `injection_id`。生成器按该编号产生稳定的 `source_id`，因此重复执行可以被清洗和存储层识别。

## 场景

### app-release-regression

变更时刻前为基准窗口，变更后 CPU、内存、超时率与 P95 延迟持续上升；容器重启计数从 0 增加到 3。LTS 出现 `OOM_KILLED`、`BACK_OFF` 和 `APP_CALL_TIMEOUT`，AOM 错误调用链与资源监控处于同一时间窗口。

标准根因：`order-api v2.4.0` 的批量预取任务持续扩大本地对象缓存且未释放，造成资源耗尽、OOM 重启和调用超时。

预期处置：人工审批后回滚到 `v2.3.7`，暂停新版本放量；修复无界缓存并补回归测试。代码只给建议，不执行回滚。

恢复条件：连续两次检查、观察 15 分钟，CPU < 70%、内存 < 75%、超时率 < 1%、P95 < 500 ms，且容器无新增重启。

### rds-slow-query

应用发布后 `rds_slow_query_count`、数据库响应时间和活动连接数同步上升，连接从 120/120 开始等待；LTS 出现 `SLOW_SQL`、`POOL_TIMEOUT`、`HTTP_503`。应用 CPU/内存保持稳定，用于与第 1 类故障区分。

标准根因：`order-api v3.1.2` 新增订单检索 SQL 缺少 `tenant_id` 与 `created_at` 联合索引，慢查询长期占用连接并耗尽连接池。

预期处置：人工审批后回滚 `v3.1.2` 或关闭新检索入口；按变更单评估并创建联合索引，恢复后逐步放量。

恢复条件：连续两次检查、观察 15 分钟，慢查询 < 1 次/分钟、活动连接 < 80%、数据库 P95 < 500 ms、HTTP 错误率 < 1%，且无新的连接池超时日志。

## 四类模拟数据

| `record_type` | 来源 | 核心字段 |
| --- | --- | --- |
| `ces_metric` | CES | `namespace`、`metric_name`、`value`、`unit`、`aggregation`、`labels` |
| `lts_log` | LTS | `level`、`logger`、`message`、`error_code`、`trace_id`、`release` |
| `aom_trace` | AOM | `trace_id`、`span_id`、`parent_span_id`、`operation`、`status`、`duration_ms`、`attributes` |
| `cts_change` | CTS | `change_id`、`change_type`、`resource`、`before_version`、`after_version`、`operator`、`ticket` |

所有记录共用 `source_id`、`source`、`event_time` 和 `checksum_sha256`。`event_time` 统一规范为 UTC ISO-8601，数据库内保存为 UTC 时间值。

生成器会额外加入：

- 2 条重复源记录；
- 1 条缺少指标名且值非数字的 CES 坏记录。

清洗结果通过 `data_quality.raw_count`、`clean_count`、`duplicate_count`、`invalid_count`、`redacted_count`、`dropped_count` 返回。

## 清洗、聚合和关联

1. 校验记录类型和来源特有必填字段，丢弃非法指标或缺失主字段的记录。
2. 以 `(record_type, source_id)` 去重，保留首条有效记录。
3. 删除控制字符，将 `password/token/secret/authorization/api_key` 赋值替换为 `***REDACTED***`。
4. 重新计算规范化事件时间和 SHA-256 校验和。
5. 以 CTS `change_at` 为分界，分别聚合变更前和变更后指标，计算均值、最大值与相对变化。
6. 对指标阈值、LTS 错误码和 AOM 错误 span 按稳定指纹聚合，而不是逐条生成重复告警。
7. 将告警指纹写入内存/Redis 做 10 分钟去重；同一场景和注入的再次诊断会返回 `cache_duplicate=true` 与累计次数。
8. 为 CES、LTS、AOM、CTS 各提取至少一条关联证据，保存摘要、时间、元数据和 SHA-256。

## 持久化字段

| 表 | 用途 | 关键字段 |
| --- | --- | --- |
| `simulation_injections` | 注入批次 | `id`、`scenario_id`、`anchor_at`、`raw_count`、`clean_count`、`metadata_json` |
| `simulation_telemetry` | 清洗后源数据 | `injection_id`、`record_type`、`source_id`、`event_time`、`payload_json`、`checksum_sha256` |
| `diagnostic_runs` | 诊断状态与结果 | `status`、`root_cause`、`confidence`、`window_start/end`、`counts_json`、`result_json` |
| `diagnostic_alerts` | 聚合告警 | `fingerprint`、`category`、`severity`、`occurrence_count`、`cache_duplicate`、`dedup_count` |
| `diagnostic_evidence` | 诊断证据 | `kind`、`source`、`observed_at`、`summary`、`metadata_json`、`checksum_sha256` |

`Database` 协议同时支持 SQLite 和 MySQL。所有写操作通过参数化语句，时间统一保存为 UTC。

## API

### 场景目录

`GET /api/diagnostics/scenarios`

返回场景的标准根因、错误样本、处置、恢复条件和审批要求，并明确 `simulation_only=true`、`cloud_resources_created=false`、`estimated_cost_cny=0`。

### 重置

`POST /api/simulations/reset`

删除模拟注入、遥测、诊断运行、告警和证据。不会删除原有 `incidents`、审批和恢复记录。

### 注入

`POST /api/simulations/inject`

```json
{
  "scenario_id": "app-release-regression",
  "injection_id": "SIM-DEMO-APP-001",
  "reset_first": true
}
```

响应包含 `injection_id`、`anchor_at`、`data_quality` 和重置计数。

### 执行诊断

`POST /api/diagnostics/runs`

```json
{
  "scenario_id": "rds-slow-query",
  "injection_id": "SIM-DEMO-RDS-001",
  "actor_id": "local-operator"
}
```

响应为 `201`，主要字段：

| 字段 | 含义 |
| --- | --- |
| `run_id` / `status` | 诊断编号和数据库状态 |
| `window.start/end/change_at` | 关联时间窗口 |
| `change` | CTS 发布变更 |
| `root_cause` / `confidence` | 标准根因和证据匹配置信度 |
| `root_cause_checks` | 各根因信号是否命中 |
| `metric_correlations` | 变更前后指标均值、最大值和变化率 |
| `alerts` | 聚合告警、出现次数和缓存去重结果 |
| `error_samples` | 本次窗口中的实际 LTS 错误样本 |
| `standard_error_samples` | 场景定义的标准错误样本 |
| `expected_remediation` | 建议处置，不自动执行 |
| `recovery_conditions` | 可计算的恢复门槛 |
| `evidence` | CES/LTS/AOM/CTS 证据 |
| `counts` / `data_quality` | 运行计数与模拟数据质量 |
| `storage` | 当前诊断库和缓存驱动 |

### 查询状态

`GET /api/diagnostics/runs/{run_id}`

数据库结果是最终事实；`cache_state` 提供缓存中的 `status`、`progress`、`step`、`result_ref` 和错误码。缓存过期或 Redis 不可用时，仍可从数据库读取完成的诊断结果。

## 本地验证

```powershell
python scripts\run_tests.py
python scripts\reset-and-inject.ps1 -Scenario rds-slow-query
python scripts\build.py
```

测试覆盖场景生成、四类数据源、坏数据与重复数据清理、密钥脱敏、两类根因、四类证据、策略校验、运行缓存状态、重复告警去重和 HTTP API 回读。

## 安全边界

- 不读取真实凭据，不输出完整敏感日志。
- 不调用 MaaS，不产生模型费用。
- 不创建 RDS、DCS Redis、EIP、NAT、ELB 或其他付费资源。
- 不执行容器重启、RDS 参数修改、SQL 终止、主备切换或版本回滚。
- 所有恢复建议必须经过人类审批并由后续受控执行器执行。
