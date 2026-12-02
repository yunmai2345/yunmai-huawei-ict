# 云脉 Agent 目录

Agent 在默认路径中仅作为 S0 离线诊断角色存在，不连接真实模型、云读接口或云写接口。

## 角色

- `incident-triage`：按信号收集只读证据，提出可验证假设。
- `change-preparer`：把高置信度诊断转换为动作、回滚与验证清单。
- `human-approver`：人类角色；Agent 不得代替批准。
- `controlled-executor`：第 3 步已实现模拟执行器，只接受未过期的人工批准。

## 硬约束

1. Agent 不得读取或输出数据库密码、API Key、Session Token。
2. Agent 不得直接执行 RDS 重启、参数修改、主备切换或删除。
3. 低置信度或证据冲突时，结论必须标记为 `needs_human_review`。
4. 证据必须记录来源、采集时间、脱敏摘要和 SHA-256。
5. 恢复动作必须关联审批、变更单、幂等键与验证数据。

## 第 3 步实现

- 默认适配器：`DeterministicDiagnosticAgent`，实现文件 `backend/yunmai/offline_agent.py`。
- 输入：`DiagnosticEvidenceBundle`，只有诊断运行编号、场景、注入批次和已脱敏四类证据。
- 输出：假设、置信度、匹配信号、缺失信号、是否需要人工复核。
- 默认门槛：`YUNMAI_AGENT_MIN_CONFIDENCE=0.75`。
- 置信度不足时不创建审批，事件进入 `awaiting_manual_review`。
- 模型标识为 `deterministic-evidence-rules/v1`，`network_calls=0`。
- 未来模型适配器只需实现 `DiagnosticAgent.analyze()`，但接入真实模型前必须新增独立授权、预算和网络门禁。

恢复执行器和验证器分离：执行器只更新模拟状态并合成指标，`IndependentRecoveryVerifier` 独立判定所有恢复条件。任何条件失败均恢复演练前模拟快照。

配置文件使用工具白名单。工具实现和真实凭据不在仓库内，后续接入时按最小权限和环境隔离补充。

## 第 4 步 S0 多 Agent 基线

默认编排改为“主控 + 五类专家”：

1. `master-control-agent`：固定顺序调用五类专家，并使用确定性证据规则形成结论。
2. `metrics-agent`：只读取 `CES_METRIC` 已持久化证据。
3. `log-agent`：只读取 `LTS_LOG` 已持久化证据。
4. `topology-agent`：只从 `AOM_TRACE` 已持久化证据推导候选依赖边。
5. `change-agent`：只读取 `CTS_CHANGE` 已持久化证据。
6. `sop-agent`：检索 `agent/knowledge/sops.json` 的本地示例知识。

所有专家默认使用确定性 Mock 适配器，不访问网络。`agent_trace` 会随处置评估一起持久化。

所有身份均为离线模拟身份，响应明确标记
`identity_mode=offline_simulated_non_production` 和
`production_identity=false`，不得视为生产认证或授权。

MaaS 真实调用门禁保持关闭且未接入 Agent。S0 不调用 MaaS，费用为 `¥0`。

## 第 6 步身份与能力边界

- `StubIdentityProvider` 提供 `viewer/operator/applicant/reviewer/approver/executor` 角色拒绝桩。
- 未提供 `X-Yunmai-Actor-Id` / `X-Yunmai-Roles` 时，仅为了兼容现有 S0 控制台而接受请求体 actor，不能视为认证。
- Header 身份同样可伪造；`authenticated=false`、`production_ready=false`，不得用于生产审批或执行。
- `CapabilityManifest` 在启动前确认当前证据、网络、写操作和费用能力；不支持的模式直接阻断。

