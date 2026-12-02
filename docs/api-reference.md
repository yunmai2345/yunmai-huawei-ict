# API 参考

## 通用约定

- 默认地址：`http://127.0.0.1:8080`
- 请求与响应编码：UTF-8 JSON
- 成功响应均带 `X-Yunmai-Execution-Mode: S0-offline`、
  `X-Yunmai-Data-Fidelity: offline_synthetic`、
  `X-Yunmai-Real-Actions-Enabled: false`、
  `X-Yunmai-Cloud-Resources-Created: false`、
  `X-Yunmai-Estimated-Cost-CNY: 0`。MaaS 调用事实由健康和能力响应体返回。
- S0 的 `X-Yunmai-Actor-Id` 与 `X-Yunmai-Roles` 是**非生产边界桩**，不构成身份认证。
  可用角色：`viewer`、`operator`、`applicant`、`reviewer`、`approver`、`executor`。
- 为兼容早期离线客户端，未提供角色 Header 时，S0 会授予本地演示角色；真实环境
  必须替换为组织 IAM、签名审批和不可抵赖审计。
- 时间字段使用 ISO 8601 UTC。分页字段只描述离线契约，不代表已执行真实云分页。

示例角色头：

```text
X-Yunmai-Actor-Id: demo-operator
X-Yunmai-Roles: operator
```

## 健康与能力

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/health` | 数据库、缓存、schema 和 MaaS 门禁健康检查；失败返回 `503` |
| `GET` | `/api/capabilities` | 兼容入口 |
| `GET` | `/api/v1/capabilities` | 当前执行模式、数据保真度、阻断项和费用事实 |
| `GET` | `/api/identity` | 兼容入口 |
| `GET` | `/api/v1/identity` | 解析非生产 Header 身份，返回 `authenticated=false` |
| `GET` | `/api/evidence/collectors` | 当前证据采集器和 Transport |
| `GET` | `/api/v1/evidence-sources/readiness` | 四类只读来源、白名单和预算就绪状态 |

## 模拟与诊断

| 方法 | 路径 | 关键请求字段 | 说明 |
| --- | --- | --- | --- |
| `GET` | `/api/diagnostics/scenarios` | - | 两类故障、证据类型、Top-3 根因和风险 |
| `POST` | `/api/simulations/reset` | `actor_id` | 清理模拟遥测、诊断和告警，不删除审计事件 |
| `POST` | `/api/simulations/inject` | `scenario_id`、`injection_id`、`reset_first` | 生成 CES/LTS/AOM/CTS 合成数据 |
| `GET` | `/api/simulations/injections` | - | 列出模拟注入 |
| `POST` | `/api/diagnostics/runs` | `scenario_id`、`injection_id`、`actor_id` | 执行离线诊断 |
| `GET` | `/api/diagnostics/runs` | - | 列出最近诊断 |
| `GET` | `/api/diagnostics/runs/{run_id}` | - | 查询状态、证据、缓存与费用事实 |
| `GET` | `/api/agents/topology` | - | 主控和五类离线专家 Agent |
| `GET` | `/api/agents/runs/{run_id}` | - | 六节点 Agent 进度和轨迹 |

场景 ID：

- `app-release-regression`
- `rds-slow-query`

诊断请求示例：

```json
{
  "scenario_id": "rds-slow-query",
  "injection_id": "DEMO-RDS-001",
  "actor_id": "demo-operator"
}
```

## 证据采集

| 方法 | 路径 | 关键请求字段 | 说明 |
| --- | --- | --- | --- |
| `POST` | `/api/v1/evidence-collections` | `scenario_id`、`source_kinds`、`actor_id`、可选 `injection_id` / 时间窗 | 默认读取离线 Mock Transport |
| `GET` | `/api/v1/evidence-collections/{collection_id}` | - | 查询标准化记录、脱敏、校验和与来源结果 |

`source_kinds` 可取 `ces_metric`、`lts_log`、`aom_trace`、`cts_change`。S1 真实只读
模式还需要完整注册真实 Transport、身份、授权引用和资源白名单；当前提交默认不会
自动注册，也不会回退到 Mock。

## 处置、审批与恢复演练

| 方法 | 路径 | 关键请求字段 | 说明 |
| --- | --- | --- | --- |
| `GET` | `/api/remediations` | - | 列出处置方案 |
| `POST` | `/api/remediations` | `run_id`、`actor_id`、`change_ticket` | 从完成的诊断建立事件和处置方案 |
| `GET` | `/api/remediations/{plan_id}` | - | 查询方案、审批、风险和事件时间线 |
| `POST` | `/api/remediations/{plan_id}/review` | `reviewer_id`、`decision`、`note` | 低置信度人工复核 |
| `POST` | `/api/remediations/{plan_id}/simulate-expiry` | `actor_id` | 仅 S0 演示审批过期 |
| `POST` | `/api/approvals/{approval_id}/decision` | `decision`、`approved_by`、`note` | 独立审批或拒绝 |
| `POST` | `/api/recovery-drills` | `plan_id`、`operator_id`、`idempotency_key`、`dry_run`、`verification_profile` | dry-run 或模拟恢复 |
| `GET` | `/api/recovery-drills/{drill_id}` | - | 查询恢复、独立验证与回滚结果 |

审批人和申请人不能相同。`verification_profile` 可取 `normal` 或
`residual_anomaly`；后者用于证明验证失败会自动回滚模拟快照。

## 通用事件接口

这些接口用于兼容早期闭环和基础 CRUD：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` / `POST` | `/api/incidents` | 列出或创建事件 |
| `GET` | `/api/incidents/{id}` | 查询事件 |
| `POST` | `/api/incidents/{id}/diagnoses` | 记录诊断 |
| `POST` | `/api/incidents/{id}/evidence` | 记录脱敏证据摘要 |
| `POST` | `/api/incidents/{id}/approvals` | 申请审批 |
| `POST` | `/api/incidents/{id}/recoveries` | 已禁用，固定返回 `410` |

## 常见状态码

- `200`：查询或状态变更成功。
- `201`：事件、注入、诊断、方案、采集批次或演练创建成功。
- `400`：字段格式错误。
- `403`：非生产角色边界拒绝。
- `404`：资源或路由不存在。
- `409`：状态冲突、重复决策、未批准执行、职责分离冲突或幂等冲突。
- `410`：旧恢复路由被废弃。
- `429`：非生产统一限流触发。
- `503`：数据库、缓存、schema 或真实能力预检未就绪。

