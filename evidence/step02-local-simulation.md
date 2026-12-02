# 第 2 步本地模拟与诊断验收

日期：2026-11-18

## 交付范围

- 两套可重复故障：`app-release-regression`、`rds-slow-query`。
- 四类模拟数据：CES 指标、LTS 日志、AOM 调用链、CTS 变更。
- 数据清洗、密钥脱敏、坏样本/重复样本剔除、告警聚合、缓存去重、变更窗口关联与四类证据提取。
- 诊断运行 API、运行状态 API、模拟重置 API、注入 API。
- SQLite/MySQL 诊断持久化适配器，内存/Redis 运行状态与告警去重适配器。
- 一键重置并重新注入脚本及 README/数据契约文档。

## 自动化验证

- 命令：`python scripts\run_tests.py`
- 结果：`22/22` 通过，退出码 `0`。
- 覆盖：原有 15 项、两套新场景、四类数据源、清洗脱敏、根因规则、缓存去重、HTTP 注入/诊断/状态回读。

## 构建验证

- 命令：`python scripts\build.py`
- 结果：`passed`
- build_id：`20261118T095336Z`
- Python：`3.14.6`
- compileall：`true`
- tests_exit_code：`0`
- source_fingerprint：`c54faea4c2499cb651506a1c45572214237ed0fc5ce050351b4b82b859fe4217`

## 独立进程 HTTP 冒烟

默认驱动：SQLite + memory，MaaS 关闭。

- 健康检查：`healthy`
- RDS 场景：原始记录 `71`，清洗后 `68`，重复 `2`，非法 `1`；诊断状态 `completed`；置信度 `0.98`；聚合告警 `11`；证据 `4`。
- 应用场景：原始记录 `65`，清洗后 `62`，重复 `2`，非法 `1`；诊断状态 `completed`；置信度 `0.98`；根因检查 `5/5` 命中；聚合告警 `14`；证据 `4`。
- 状态 API 回读：缓存状态 `completed`，进度 `100`。
- 证据类型：`CES_METRIC`、`LTS_LOG`、`AOM_TRACE`、`CTS_CHANGE`。

## 费用与资源

- 未调用 MaaS，`maas_called=false`。
- 未创建真实 RDS、DCS Redis、EIP、NAT、ELB 或其他付费云资源。
- 未调用真实 CES/LTS/AOM/CTS API。
- 本次本地运行费用：`¥0`。
- 华为云账户余额未查询、未变更；未经明确授权仍不得创建付费资源。

## 未覆盖/人工项

- MySQL 与 Redis 适配器完成代码级接入和契约实现，但本步未连接真实实例，因此未做真实服务端兼容性验收。
- CodeArts Agent 客户端 UI 留痕仍为前序人工待办；本文件不代表平台执行成功。
