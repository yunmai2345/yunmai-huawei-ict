# S0 离线多 Agent 基线

## 范围

第 4 步 S0 是纯离线增强，不连接真实云资源或模型。默认运行仍为
`SQLite + InMemoryCache`，费用为 `¥0`。

```text
主控 Agent
  ├── 指标 Agent ──► CES_METRIC 已持久化证据
  ├── 日志 Agent ──► LTS_LOG 已持久化证据
  ├── 拓扑 Agent ──► AOM_TRACE 已持久化证据
  ├── 变更 Agent ──► CTS_CHANGE 已持久化证据
  └── SOP Agent ───► 本地示例知识 + 已持久化证据
```

主控只接收 `DiagnosticEvidenceBundle`，五类专家也只能读取该对象中的
`evidence`。它们不访问数据库、原始遥测、真实云 API、MaaS 或互联网。

## 确定性 Mock 适配器

| Agent | 默认适配器 | 输入 | 输出 |
| --- | --- | --- | --- |
| 主控 | `deterministic-master-router/v1` | 五类专家结果与既有证据 | 最终离线评估 |
| 指标 | `deterministic-mock-metrics/v1` | `CES_METRIC` | 指标名称、最大值和信号 |
| 日志 | `deterministic-mock-logs/v1` | `LTS_LOG` | 错误码和日志信号 |
| 拓扑 | `deterministic-mock-topology/v1` | `AOM_TRACE` | 候选失败依赖边 |
| 变更 | `deterministic-mock-change/v1` | `CTS_CHANGE` | 发布、变更单和操作者引用 |
| SOP | `deterministic-local-sop-retrieval/v1` | 本地 SOP JSON 与既有信号 | 按场景和标签排序的 SOP |

最终根因判定继续复用第 3 步确定性证据规则。主控结果包含完整的
`agent_trace`、各专家的输入边界、网络调用次数和命中的 SOP。

## 本地 SOP 知识

示例知识位于 `agent/knowledge/sops.json`，包含：

- `SOP-APP-PREFETCH-OOM`：应用发布后无界预取、资源增长、OOM 与回退。
- `SOP-RDS-SLOW-QUERY-POOL`：RDS 慢 SQL、连接池耗尽和发布回退。

检索先按 `scenario_id` 精确过滤，再按标签命中数确定性排序。知识库明确
标记 `production_use_allowed=false`，其动作仅用于模拟方案和安全检查。

## 离线模拟身份

默认路径不包含生产认证。诊断人、申请人、审批人、复核人、执行人和六个
Agent 均标记：

```text
identity_mode = offline_simulated_non_production
production_identity = false
```

这表示身份只用于 S0 演示和职责分离测试，不代表组织真实身份、签名审批或
生产授权。真实身份、IAM 角色、签名和不可抵赖审计仍属于后续授权范围。

## MaaS 门禁

`MaaSClient` 的真实调用门禁保持不变：

- `YUNMAI_MAAS_ENABLED=true`
- `YUNMAI_MAAS_BUDGET_CONFIRMED=true`
- `YUNMAI_MAAS_AUTHORIZATION_REF` 非空
- `YUNMAI_MAAS_API_KEY` 非空

S0 默认关闭 MaaS，主控和五类专家均不导入真实模型客户端。门禁测试证明
关闭状态下不会启动网络请求。

## API

`GET /api/agents/topology` 返回主控和五类 Agent、确定性 Mock 适配器、
证据边界、身份模式、MaaS 状态和费用信息。现有诊断、处置和恢复 API
保持兼容。

第 5 步增加：

```text
GET /api/agents/runs/{diagnostic_run_id}
```

该接口从本地缓存或已持久化的处置评估中返回六节点状态、进度、摘要和
`network_calls=0`。主控按指标、日志、拓扑、变更、SOP 的顺序写入状态，
供驾驶舱逐步展示。第 5 步不进行真实流式模型推理。

所有 HTTP 响应同时携带以下非生产声明：

```text
X-Yunmai-Execution-Mode: S0-offline
X-Yunmai-Identity-Mode: offline_simulated_non_production
X-Yunmai-Production-Identity: false
```

处置响应中的 `assessment_json` 额外包含：

- `agent_trace`：主控与五类专家的结构化结果。
- `sop_matches`：本地知识检索结果。
- `root_cause_candidates`：Top-3 根因候选、支持信号和反证。
- `risk_assessment`：处置建议的风险等级与缓解措施。
- `identity_mode` / `production_identity`：离线身份声明。
- `network_calls=0`：离线调用计数。

## 验证

新增测试覆盖：

- 主控加五类专家拓扑。
- 两类故障均通过五类专家消费既有 CES/LTS/AOM/CTS 证据。
- 两类故障均检索到对应 SOP。
- 离线身份明确标记为非生产。
- MaaS 关闭时 `urllib.request.urlopen` 不会被调用。
- 原有诊断、审批、模拟恢复、幂等和回滚能力继续通过。

## 不在 S0 范围

- 真实 CES/LTS/AOM/CTS 读取。
- 真实 MaaS 分析。
- 真实容器重启、版本回滚、SQL、RDS 参数或云资源操作。
- 生产 IAM、签名审批、真实执行器或不可抵赖审计。
- 创建 RDS、Redis、EIP、NAT、ELB 或其他付费资源。
