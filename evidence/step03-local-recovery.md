# 第 3 步本地闭环与受控恢复验收

日期：2026-11-18  
构建编号：`20261118T100252Z`  
构建状态：`passed`

## 交付范围

- 第 2 步两类模拟诊断接入故障事件生命周期。
- `open / diagnosing / awaiting_approval / awaiting_manual_review / recovering / resolved / rolled_back / cancelled` 状态转换与审计事件。
- 离线确定性 Agent，只消费四类已脱敏诊断证据；不读取原始遥测，不调用模型网络。
- 两类故障的处置方案、影响范围、回滚方法和恢复验证条件。
- 独立审批、低置信度人工复核、审批冲突和审批过期。
- dry-run、模拟恢复、idempotency、恢复指标合成和独立验证。
- 验证失败自动恢复演练前模拟快照。
- 可演示控制台和命令行闭环脚本。

## 自动化验证

命令：

```powershell
python scripts\run_tests.py
```

结果：

- `29/29` 测试通过，退出码 `0`。
- 覆盖原有第 1/2 步能力、两套故障、四类证据、状态机、独立审批、低置信度复核、审批冲突/过期、dry-run、相同幂等键重试、不同请求冲突、两类正向恢复、RDS 残留异常回滚、模拟状态恢复和 HTTP API。

## 构建验证

命令：

```powershell
python scripts\build.py
```

结果：

| 字段 | 值 |
| --- | --- |
| `build_id` | `20261118T100252Z` |
| `status` | `passed` |
| `tests_exit_code` | `0` |
| `compileall` | `true` |
| `python` | `3.14.6` |
| `source_fingerprint` | `eb7267be618ea55258931e956df7cc88c6c3937d613c211429cce169a9651d80` |

构建报告：[`dist/build-report.json`](../dist/build-report.json)

## 两类正向闭环

命令：

```powershell
$env:YUNMAI_SQLITE_PATH = './data/step03-positive.db'
python scripts\demo_recovery.py `
  --scenario both `
  --verification-profile normal `
  --output evidence\step03-demo-runs.json
```

结果：

| 场景 | 诊断 | 置信度 | Dry-run | 恢复执行 | 事件终态 |
| --- | --- | --- | --- | --- | --- |
| `app-release-regression` | `completed` | `0.98` | `dry_run_passed` | `verified` | `resolved` |
| `rds-slow-query` | `completed` | `0.98` | `dry_run_passed` | `verified` | `resolved` |

两份记录均包含：

- 四类证据：`AOM_TRACE`、`CES_METRIC`、`CTS_CHANGE`、`LTS_LOG`。
- 四次显式转换：`open → diagnosing → awaiting_approval → recovering → resolved`。
- `maas_called=false`。
- `real_actions_executed=0`。
- `cloud_resources_created=false`。
- `estimated_cost_cny=0`。

机器证据：[`step03-demo-runs.json`](step03-demo-runs.json)

## 验证失败与回滚

命令：

```powershell
$env:YUNMAI_SQLITE_PATH = './data/step03-negative.db'
python scripts\demo_recovery.py `
  --scenario rds-slow-query `
  --verification-profile residual_anomaly `
  --output evidence\step03-demo-rollback.json
```

结果：

- Dry-run：`dry_run_failed`。
- 恢复执行：`rolled_back`。
- 独立验证：`verification_passed=false`。
- 事件终态：`recovering → rolled_back`。
- 模拟注入状态恢复为 `rolled_back`，未触碰真实资源。

机器证据：[`step03-demo-rollback.json`](step03-demo-rollback.json)

## 独立进程 HTTP 冒烟

服务：

```powershell
python backend\main.py --config config.example.yaml --port 8092
```

应用故障完整 HTTP 往返结果：

| 字段 | 结果 |
| --- | --- |
| 健康检查 | `healthy` |
| `runtime.offline` | `true` |
| 清洗后证据 | `62` |
| 诊断 | `completed` |
| 置信度 | `0.98` |
| 处置 | `pending_approval` → `approved` |
| Dry-run | `dry_run_passed` |
| 恢复 | `verified` |
| 独立验证 | `true` |
| 事件 | `resolved` |
| 状态转换事件 | `4` |
| 缓存状态 | `verified` |
| 真实动作 | `0` |
| 费用 | `¥0` |

## 控制台验证

无头 Edge 渲染结果：

- 两类场景卡片均加载。
- “一键完成完整演示”、申请人/独立审批人/执行人、Dry-run/执行演练控件均在 DOM 中。
- 页面不再停留在“正在读取故障场景”状态。
- 初始截图：[`step03-console-initial.png`](step03-console-initial.png)
- 最终截图：[`step03-console-final.png`](step03-console-final.png)

本次使用无头浏览器，未控制系统桌面 GUI。

## 费用与资源

- MaaS 调用：`0`。
- 真实 CES/LTS/AOM/CTS API 调用：`0`。
- 真实 RDS/DCS Redis/EIP/NAT/ELB 创建：`0`。
- 容器重启、RDS 参数修改、SQL 终止、生产版本回滚：`0`。
- 本地运行费用：`¥0`。

## 未完成/人工项

- CodeArts 平台留痕仍是第 1 步遗留的人工待办，本文件不表示平台执行成功。
- MySQL 与 Redis 适配器保留并继续使用同一 `Database/Cache` 接口，但本步未连接真实实例，未做真实服务端兼容性验收。
- 生产身份认证、签名审批、真实最小权限执行器、OBS 大证据和不可抵赖审计未实现。

## 第 4 步前置条件

第 4 步若涉及真实模型或云执行，必须先取得明确授权与费用预算，并完成：

1. 真实身份、角色、审批签名和职责分离。
2. 只读证据源与独立观测验证通道。
3. 最小权限临时凭据、资源白名单和真实回滚快照。
4. 生产变更编排、流量保护、演练环境和故障域隔离。
5. 费用门禁、操作审计、证据留存和合规审批。
6. 真实执行开关必须显式配置且 fail-closed，不能由模拟控制台参数绕过。
