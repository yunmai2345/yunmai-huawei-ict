# 诊断闭环、受控恢复与可演示控制台

## 1. 范围和结论

第 3 步把第 2 步的模拟诊断运行接入故障事件生命周期，并提供离线 Agent、处置方案、独立审批、dry-run、模拟恢复、回滚和独立验证。

本步骤仍为纯离线模拟：

- 默认存储为 `SQLiteDatabase + InMemoryCache`。
- 不调用 MaaS，`maas_called=false`、模型网络调用为 `0`。
- 不执行容器重启、发布回滚、RDS 参数修改、SQL 终止或云资源操作。
- 不创建或访问真实 RDS、Redis、CES、LTS、AOM、CTS、EIP、NAT、ELB。
- 运行费用为 `¥0`。

## 2. 事件状态机

模拟诊断完成后，通过 `POST /api/remediations` 建立事件并消费已持久化证据。

```text
open
  │ create incident
  ▼
diagnosing
  ├── confidence >= threshold ──► awaiting_approval
  └── confidence < threshold ───► awaiting_manual_review
                                      ├── reviewer confirms ─► awaiting_approval
                                      └── reviewer rejects ──► cancelled

awaiting_approval
  ├── approval rejected / expired ─► cancelled
  └── approval approved + drill ───► recovering
                                        ├── verification passes ─► resolved
                                        └── verification fails ──► rolled_back
```

允许的显式转换：

| 当前状态 | 下一状态 | 触发条件 |
| --- | --- | --- |
| `open` | `diagnosing` | 离线编排开始消费诊断证据 |
| `diagnosing` | `awaiting_approval` | 置信度达标并创建审批 |
| `diagnosing` | `awaiting_manual_review` | 置信度低于 `YUNMAI_AGENT_MIN_CONFIDENCE` |
| `awaiting_manual_review` | `awaiting_approval` | 非申请人复核确认 |
| `awaiting_manual_review` | `cancelled` | 非申请人复核拒绝 |
| `awaiting_approval` | `recovering` | 审批有效且开始模拟执行 |
| `awaiting_approval` | `cancelled` | 审批拒绝或到期 |
| `recovering` | `resolved` | 独立验证全部通过 |
| `recovering` | `rolled_back` | 独立验证失败或演练异常，已恢复模拟快照 |

每次转换写一条 `incident_events`，类型为 `incident.transition`，载荷至少包含：

```json
{
  "from": "awaiting_approval",
  "to": "recovering",
  "reason": "approved_simulation_started",
  "plan_id": "...",
  "drill_id": "...",
  "approval_id": "..."
}
```

审批请求、审批决策、人工复核、处置生成、证据固化、审批过期和恢复结果也分别写审计事件。

## 3. 离线 Agent 编排

实现位置：

- `backend/yunmai/offline_agent.py`
- `backend/yunmai/remediation.py`
- `backend/yunmai/recovery_engine.py`

默认适配器为 `OfflineMasterControlAgent`，模型标识为
`master-five-agent-mock/v1`。主控调用指标、日志、拓扑、变更、SOP 五类
确定性专家；根因核心仍使用 `deterministic-evidence-rules/v1`。

输入被收窄为 `DiagnosticEvidenceBundle`，字段只有：

| 字段 | 含义 |
| --- | --- |
| `run_id` | 第 2 步诊断运行编号 |
| `scenario_id` | 已注入故障场景 |
| `injection_id` | 模拟注入批次 |
| `evidence` | `diagnostic_evidence` 中的 CES/LTS/AOM/CTS 脱敏证据 |

Agent 不读取原始遥测，不读取第 2 步预先写入的标准根因，也不发起模型或
外部网络调用。五类专家只消费四类已持久化证据和本地 SOP 示例知识；主控
根据专家结果与确定性规则生成假设、匹配信号、缺失信号与置信度。

未来模型适配器必须实现：

```python
class DiagnosticAgent(Protocol):
    def analyze(
        self,
        bundle: DiagnosticEvidenceBundle,
        expected_scenario_id: str,
        minimum_confidence: float,
    ) -> AgentAssessment: ...
```

真实模型若要启用，必须另行实现授权和费用门禁；当前代码没有把该接口接到 MaaS。

### 低置信度复核

默认门槛由 `YUNMAI_AGENT_MIN_CONFIDENCE` 控制，默认 `0.75`。低于门槛时：

- 处置方案状态为 `awaiting_manual_review`。
- 不创建审批。
- 事件进入 `awaiting_manual_review`。
- 复核人不能是申请人。
- 确认后才创建审批并进入 `awaiting_approval`。

## 4. 处置方案

两类场景都生成以下内容：

- 根因假设、置信度、Agent 输入边界和匹配/缺失信号。
- Top-3 根因候选、支持信号和反证；仅用于 S0 演示排序。
- 受影响服务、模拟资源、客户影响和爆炸半径。
- 按顺序执行的动作列表；每项均有 `mode=simulation_only`。
- 每个动作的风险等级、风险说明和对应风险缓解措施。
- 演练前模拟快照回滚方法。
- 可计算的恢复验证条件。
- 申请人、变更单和独立审批记录。

`app-release-regression` 的动作是关闭模拟预取开关、模拟 v2.4.0 到 v2.3.7 的版本回滚、分两批虚拟放量。

`rds-slow-query` 的动作是关闭模拟新检索入口、模拟版本回滚、合成连接池释放数据。不会执行 SQL、DDL 或 RDS 参数修改。

## 5. 审批约束

- `requested_by` 不得等于 `approved_by`。
- 只接受 `approved` 或 `rejected` 决策。
- 同一审批不能重复决策；重复决策返回 `409`。
- 审批在 `expires_at` 后不能执行。
- 到期后审批状态写为 `expired`，处置方案同步为 `expired`，事件进入 `cancelled`。
- 执行人也不能是申请人，避免申请人绕过审批职责分离。
- 只有 `approved` 处置方案且审批仍有效时，dry-run 和恢复执行才被允许。

## 6. Dry-run、模拟执行和独立验证

### Dry-run

`dry_run=true` 时：

- 校验审批和方案状态。
- 合成恢复后指标并执行同一验证器。
- 返回 `dry_run_passed` 或 `dry_run_failed`。
- 不改变模拟注入状态，也不改变事件为 `recovering`。

### 模拟执行

`dry_run=false` 时：

1. 事件进入 `recovering`。
2. 仅将 `simulation_injections.status` 更新为 `recovering`。
3. 合成两个时间点、跨 15 分钟的恢复后指标。
4. 由独立的 `IndependentRecoveryVerifier` 按恢复条件判定。
5. 全部通过：钻进写 `verified`，注入写 `recovered`，事件写 `resolved`。
6. 任一失败：钻进写 `rolled_back`，注入写 `rolled_back`，恢复模拟快照，事件写 `rolled_back`。

执行器与验证器分离。执行器返回的“执行完成”不能直接使条件通过，必须由验证器逐项返回 `passed=true`。

### 验证样本

`verification_profile` 只用于本地故障演练：

| 值 | 结果 |
| --- | --- |
| `normal` | 合成指标满足两类场景的全部恢复门槛 |
| `residual_anomaly` | 保留资源或数据库残留异常，触发验证失败与模拟回滚 |

该字段不是生产控制参数，真实接入时不得允许请求方指定验证结果。

## 7. 幂等与缓存

- 恢复钻进使用全局唯一 `idempotency_key`。
- 相同键、相同请求摘要返回已有演练结果。
- 相同键、不同请求摘要返回 `409`。
- 运行时状态写入 `Cache.set_task_state()`，默认内存，可切换 Redis。
- 并发幂等占位使用 `Cache.acquire_idempotency()`。
- 数据库唯一约束作为最终幂等保护。

缓存键：

- `yunmai:task:{drill_id}:status`
- `yunmai:idem:recovery_drill:{idempotency_key}`

## 8. 数据字段

### `remediation_plans`

| 字段 | 含义 |
| --- | --- |
| `id` | 处置方案编号 |
| `incident_id` | 故障事件 |
| `diagnostic_run_id` | 第 2 步诊断运行，唯一 |
| `injection_id` | 模拟注入批次 |
| `scenario_id` | 故障场景 |
| `diagnosis_id` | 事件诊断记录 |
| `status` | `awaiting_manual_review`、`pending_approval`、`approved`、`executing`、`executed`、`rejected`、`expired`、`rolled_back`、`failed` |
| `proposed_by` | 申请人 |
| `root_cause` / `confidence` | 离线 Agent 结论和置信度 |
| `manual_review_required` | 是否需要人工复核 |
| `assessment_json` | Agent 信号、输入边界、`agent_trace`、`sop_matches` 和模型标识 |
| `affected_scope_json` | 影响范围 |
| `actions_json` | 模拟动作列表 |
| `rollback_json` | 回滚方法 |
| `verification_conditions_json` | 恢复门槛 |
| `approval_id` | 审批编号 |
| `reviewer_id` / `review_note` | 人工复核人与意见 |
| `created_at` / `updated_at` | UTC 时间 |

### `recovery_drills`

| 字段 | 含义 |
| --- | --- |
| `id` | 演练编号 |
| `plan_id` / `incident_id` / `approval_id` | 关联对象 |
| `status` | `running`、`dry_run_passed`、`dry_run_failed`、`verified`、`rolled_back`、`failed` |
| `dry_run` | 是否只验证不改变模拟状态 |
| `operator_id` | 恢复执行人 |
| `idempotency_key` / `request_hash` | 幂等键与请求摘要 |
| `verification_profile` | `normal` 或 `residual_anomaly` |
| `state_before_json` | 演练前模拟快照 |
| `state_after_json` | 成功后的模拟状态或回滚后的状态 |
| `synthetic_metrics_json` | 两时点、15 分钟窗口的合成指标 |
| `verification_json` | 独立验证逐条件结果 |
| `rollback_json` | 是否回滚、原因和恢复快照 |
| `created_at` / `completed_at` | UTC 时间 |

## 9. API

以下路径在原有第 2 步 API 上增量提供。

### `POST /api/remediations`

```json
{
  "run_id": "诊断运行 UUID",
  "actor_id": "incident-applicant",
  "change_ticket": "CHG-SIM-DEMO-003",
  "approval_ttl_minutes": 30
}
```

响应含 `plan` 全部字段、`approval`、`incident`、`diagnostic_evidence`、`drills`、`allowed_transitions` 和费用边界。

### `GET /api/remediations`

查询最近处置方案摘要。

### `GET /api/remediations/{plan_id}`

查询处置、审批、事件时间线、诊断证据和演练结果。

### `POST /api/remediations/{plan_id}/review`

仅用于低置信度方案：

```json
{
  "reviewer_id": "manual-reviewer",
  "decision": "confirmed",
  "change_ticket": "CHG-SIM-DEMO-003",
  "note": "证据复核通过"
}
```

`decision` 支持 `confirmed` 或 `rejected`。

### `POST /api/remediations/{plan_id}/simulate-expiry`

仅限默认离线 S0 模式。该接口把待审批记录的本地有效期移到过去，并复用正常审批
过期路径，将审批和处置方案标记为 `expired`、事件标记为 `cancelled`。
非默认离线模式不得调用该演示接口。

### `POST /api/approvals/{approval_id}/decision`

```json
{
  "decision": "approved",
  "approved_by": "change-approver",
  "note": "仅批准本地模拟恢复演练"
}
```

`approved_by` 必须不同于申请人。

### `POST /api/recovery-drills`

```json
{
  "plan_id": "处置方案 UUID",
  "operator_id": "recovery-operator",
  "idempotency_key": "RUN-DEMO-001",
  "dry_run": false,
  "verification_profile": "normal"
}
```

### `GET /api/recovery-drills/{drill_id}`

返回持久化演练事实、合成指标、验证矩阵、回滚结果和缓存运行状态。

### 已废弃的旧恢复路由

`POST /api/incidents/{incident_id}/recoveries` 接受调用方直接提交验证结果并标记事件完成，会绕过独立恢复验证器。第 6 步已从 HTTP 边界废弃该路由并返回 `410`。仓库中的旧方法仅保留给隔离回归测试，不属于可调用恢复链路。

## 10. 运行方式

```powershell
python scripts\run_tests.py
python backend\main.py --config config.example.yaml
```

访问 `http://127.0.0.1:8080`。控制台可分别选择两类故障，也可一键完成“注入 → 诊断 → 处置 → 审批 → dry-run → 恢复验证”。

命令行闭环：

```powershell
python scripts\demo_recovery.py `
  --scenario both `
  --verification-profile normal `
  --output evidence\step03-demo-runs.json
```

负向验证与回滚：

```powershell
python scripts\demo_recovery.py `
  --scenario rds-slow-query `
  --verification-profile residual_anomaly `
  --output evidence\step03-demo-rollback.json
```

## 11. 安全边界和后续前置条件

当前实现没有生产身份认证、签名审批、组织权限、真实执行器或不可抵赖审计。真实恢复前至少需要：

1. 组织身份与角色鉴权，审批人和执行人不可由请求体任意声明。
2. 审批签名、票据校验和密钥管理；申请人、审批人、执行人三方职责分离。
3. 真实资源的只读证据采集和最小权限临时执行凭据。
4. 生产变更编排、回滚快照、流量保护和故障域控制。
5. 独立可观测系统验证，不能复用执行器的“成功”响应。
6. 大证据 OBS 化、审计导出、留存周期和合规审批。
7. 明确费用预算和云资源白名单，未授权时继续 fail-closed。

本步骤未启用真实执行路径，也不提供绕过模拟边界的开关。
