# 第 4 步 S0 离线多 Agent 基线验收

日期：2026-11-18  
构建编号：`20261118T101039Z`  
构建状态：`passed`

## 交付范围

- 默认编排为 `master-control-agent` 加指标、日志、拓扑、变更、SOP 五类专家 Agent。
- 五类专家均使用确定性 Mock 适配器。
- 专家只消费 `DiagnosticEvidenceBundle` 中第 2 步已持久化的 CES/LTS/AOM/CTS 脱敏证据。
- 本地 `agent/knowledge/sops.json` 提供两类故障的 SOP 示例知识与确定性检索。
- 诊断、处置、演练和六类 Agent 均标记 `offline_simulated_non_production`。
- 新增 `GET /api/agents/topology`，返回 Agent 结构、适配器、身份模式和费用边界。
- MaaS 真实调用门禁保留，S0 未接入且未联网。
- 第 3 步模拟审批、dry-run、恢复、回滚和幂等链路保持不变。

## 自动化验证

命令：

```powershell
python scripts\run_tests.py
```

结果：

- `33/33` 测试通过，退出码 `0`。
- 原有第 1 至第 3 步的 29 项测试继续通过。
- 新增 3 项 Agent/SOP 测试和 1 项 Agent 拓扑 HTTP 测试。

## 两类故障

| 场景 | 证据 | 专家轨迹 | SOP | 网络 |
| --- | --- | --- | --- | --- |
| `app-release-regression` | CES/LTS/AOM/CTS | 主控 + 5 专家 | `SOP-APP-PREFETCH-OOM` | `0` |
| `rds-slow-query` | CES/LTS/AOM/CTS | 主控 + 5 专家 | `SOP-RDS-SLOW-QUERY-POOL` | `0` |

两类故障测试均断言：

- `input_boundary=diagnostic_evidence_only`。
- `agent_trace` 恰好包含六个离线节点。
- 各专家只读取对应已持久化证据。
- `network_calls=0`。
- `production_identity=false`。
- `simulation_only=true`。
- `real_actions_executed=0`。
- `cloud_resources_created=false`。
- `estimated_cost_cny=0`。

## 构建验证

| 字段 | 值 |
| --- | --- |
| `build_id` | `20261118T101039Z` |
| `status` | `passed` |
| `tests_exit_code` | `0` |
| `compileall` | `true` |
| `python` | `3.14.6` |
| `source_fingerprint` | `5993b1665b384e00fe132bf15a9a40c37dcc66ee54952dcfc1eeb36d6d8ee1ad` |

构建报告：[`dist/build-report.json`](../dist/build-report.json)

构建报告仍记录未提交工作树和基础提交 `3eb6e4e`，不代表已形成干净 Git 提交。

## 费用与资源

- MaaS 调用：`0`。
- 模型网络调用：`0`。
- 真实 RDS/Redis/CES/LTS/AOM/CTS 连接：`0`。
- 付费云资源创建：`0`。
- 本步骤费用：`¥0`。

## 未包含

- 真实模型推理和真实云证据采集。
- 生产身份、签名审批和真实执行器。
- 任何真实恢复动作。
- CodeArts 平台留痕仍为人工待办，本证据不表示平台执行成功。
