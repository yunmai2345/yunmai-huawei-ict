# 第 5 步 S0 可视化驾驶舱与安全处置验收

日期：2026-11-18  
构建编号：`20261118T102049Z`  
构建状态：`passed`

## 交付范围

- 两类故障支持一键注入、诊断、处置、独立审批、dry-run、模拟恢复和失败回滚。
- 主控加五类专家共六个 Agent 节点，运行状态写入本地缓存并提供轨迹查询。
- CES、LTS、AOM、CTS 四类模拟证据分别展示摘要、时间、关键元数据和 SHA-256。
- 两类故障均提供 Top-3 根因候选、支持信号、反证和根因检查矩阵。
- 处置动作增加风险等级、风险说明和缓解措施，并继续标记 `simulation_only`。
- 页面显著展示 `SIMULATED DATA`、`REAL ACTIONS 0`、`MaaS 0 calls` 和 `¥0`。
- 前端完成后端错误展示、申请人自审拒绝、审批过期演示和审计时间线。
- 移动端改为单列布局，可见按钮最小高度为 `46px`，并支持减少动效偏好。

## 自动化验证

命令：

```powershell
python scripts\run_tests.py
python scripts\build.py
```

结果：

- `37/37` 测试通过，退出码 `0`。
- 原第 1 至第 4 步的 `33/33` 测试全部保留并通过。
- 新增 Top-3 根因、处置风险、Agent 轨迹、离线审批过期和模拟数据 HTTP 响应头测试。
- `compileall=true`。
- 源码指纹：`2b3f0ade57f7a5e21c2a43a64b4e0f54f7baac8bdb6036aa1717942d39822e4a`。

## 无头浏览器验收

脚本：

```powershell
python scripts\headless_ui_check.py --base-url http://127.0.0.1:18765
```

结果：`passed`。

| 检查项 | 结果 |
| --- | --- |
| 初始故障场景 | `2` |
| 六节点 Agent | `6` 个，最终全部 completed |
| 四类证据面板 | `4/4` ready |
| Top-3 根因 | `3` 个候选 |
| 处置风险 | `3` 项 |
| 应用故障正常路径 | `resolved` / `verified` / `executed` |
| RDS 残留异常路径 | `rolled_back` / `rolled_back` |
| 审计时间线 | `14` 条事件 |
| 桌面横向溢出 | `false` |
| 移动端横向溢出 | `false` |
| 移动视口 | `390 × 844` |
| 移动端场景、Agent、证据列数 | 均为 `1` 列 |
| 浏览器异常 | `0` |

机器证据：[step05-ui-check.json](step05-ui-check.json)

## 截图与 SHA-256

| 文件 | SHA-256 |
| --- | --- |
| `step05-cockpit-initial.png` | `0DE0ACC948B0562A5C99220FC5583F2E12FE3FC79A3399A4237A75904425AFCC` |
| `step05-cockpit-resolved.png` | `A3F8551A76D81D05B505C94ACF362E2F18F06458031449E64D31C5CC29E195C6` |
| `step05-cockpit-rolled-back.png` | `C98ECA4E0DB721571A2F6E764A46E446907C0594EC3F47BC3E888EEB8B5BBB67` |
| `step05-cockpit-mobile.png` | `36026D4F68857676C333B82BDCAA3A880C1AD53626F62D110F87499B582F6C98` |

## 安全与费用

- MaaS 调用：`0`。
- 真实 CES/LTS/AOM/CTS 访问：`0`。
- 真实 RDS/Redis 连接：`0`。
- 容器重启、SQL、RDS 参数或真实版本回滚：`0`。
- 付费云资源创建：`0`。
- 真实动作执行：`0`。
- 本步骤费用：`¥0`。

## 仍不在范围

- 生产身份认证、签名审批、真实执行器和不可抵赖审计。
- 真实云证据采集、真实 RDS/Redis 兼容性验收。
- 真实 MaaS 调用和模型效果评估。
- CodeArts 平台留痕仍为人工待办，本证据不表示平台任务或构建已执行。
