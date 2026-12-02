# 第 5 步：S0 可视化驾驶舱与安全处置

## 1. 范围与结论

第 5 步只完善离线 S0 演示，不连接真实云资源，不调用 MaaS，不执行真实恢复动作。
默认运行仍为 `SQLite + InMemoryCache`，费用为 `¥0`。

驾驶舱覆盖：

- 两类故障一键注入、诊断、处置、审批、dry-run、模拟恢复或回滚。
- 主控 Agent 和指标、日志、拓扑、变更、SOP 五类专家的运行轨迹。
- CES、LTS、AOM、CTS 四类模拟证据的摘要、时间、元数据和校验和。
- 每个场景的 Top-3 根因候选、支持信号与反证。
- 处置动作、动作级风险、风险缓解、影响范围和模拟回滚快照。
- 申请人不能自审、审批过期、独立验证失败回滚和审计时间线。
- 页面级 `SIMULATED DATA`、`REAL ACTIONS 0`、`MaaS 0 calls` 和 `¥0` 标识。

## 2. Agent 轨迹

`OfflineMasterControlAgent` 使用确定性 Mock 适配器，并按以下顺序执行：

```text
主控分配
  → CES 指标
  → LTS 日志
  → AOM 拓扑
  → CTS 变更
  → 本地 SOP
  → 主控确定性规则汇总
```

进入 Agent 阶段后，每次状态变化写入本地缓存，键为：

```text
yunmai:task:agent-run:{diagnostic_run_id}:status
```

驾驶舱通过以下 API 轮询运行状态：

```text
GET /api/agents/runs/{diagnostic_run_id}
```

响应包含 `progress`、`step`、六个 Agent 节点状态、摘要、网络调用数和非生产身份。
由于第 5 步没有流式模型，页面同时明确说明轨迹来自本地运行状态和已持久化
`agent_trace` 的逐步展示，不宣称真实模型推理。

## 3. 根因与风险

两类模拟场景在场景目录、诊断结果和处置评估中提供三个根因候选：

1. 主假设；
2. 次优技术假设；
3. 需要额外排除的环境或依赖假设。

每个候选包含 `rank`、`confidence`、`supporting_signals` 和
`contradicting_signals`。Top-3 仅用于 S0 演示，不代表生产诊断概率。

处置建议保持 `mode=simulation_only`，并增加：

- `risk_level`：`low / medium / high`；
- 动作风险说明；
- 风险缓解措施；
- 模拟回滚策略和演练前快照。

## 4. 审批过期演示

新增仅限默认离线模式的接口：

```text
POST /api/remediations/{plan_id}/simulate-expiry
```

该接口把待审批记录的本地演示有效期移到过去，再复用原有审批过期逻辑：

- 审批状态写为 `expired`；
- 处置方案写为 `expired`；
- 事件从 `awaiting_approval` 转为 `cancelled`；
- 写入 `approval.expired` 和 `remediation.expired` 审计事件。

它不是生产管理接口。非默认离线模式会直接拒绝调用。

## 5. 页面与移动端

页面增加：

- 顶部持续可见的模拟数据横幅；
- 场景、证据、Agent、事件四列状态带；
- 六节点 Agent 卡片和进度条；
- 四类证据独立面板；
- Top-3 根因排序；
- 动作风险与缓解列表；
- 职责分离关系图和审批过期按钮；
- 独立验证和回滚结果；
- 可展开的根因检查矩阵和证据校验详情。

响应式规则：

- `1120px` 以下 Agent 改为三列、证据改为两列；
- `860px` 以下主要控制区和结果区改为单列；
- `640px` 以下 Agent、证据、表单和指标全部单列；
- 移动端所有可见按钮最小高度不低于 `44px`；
- 支持 `prefers-reduced-motion`。

## 6. 无头浏览器验收

运行前先启动本地服务：

```powershell
$env:YUNMAI_SQLITE_PATH='./data/step05-ui.db'
python backend\main.py --config config.example.yaml --port 18765
```

另开终端运行：

```powershell
python scripts\headless_ui_check.py --base-url http://127.0.0.1:18765
```

脚本使用已安装的 Microsoft Edge 无头模式和 DevTools Protocol，不安装浏览器依赖，
不访问外部网站。它执行：

1. 页面初始化和场景列表检查；
2. 应用故障正常恢复，事件达到 `resolved`；
3. RDS 场景残留异常，事件达到 `rolled_back`；
4. 六个 Agent、四类证据、Top-3 根因、处置风险和审计时间线检查；
5. 桌面与 `390 × 844` 移动视口的横向溢出检查；
6. 浏览器异常和移动端触控尺寸检查；
7. 生成桌面、正常恢复、回滚和移动端截图。

机器结果写入 `evidence/step05-ui-check.json`。

## 7. 安全与费用边界

- `real_actions_executed=0`。
- `cloud_resources_created=false`。
- `maas_calls=0`。
- `estimated_cost_cny=0`。
- 不连接 CES/LTS/AOM/CTS、RDS、Redis 或 MaaS。
- 不重启容器、不修改 RDS 参数、不执行 SQL、不真实回滚版本。
- 审批、执行和验证仍由离线模拟身份完成，不能作为生产授权证据。
