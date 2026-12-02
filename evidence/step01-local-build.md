# 第 1 步本地构建与测试证据

- 日期：2026-11-18（Asia/Shanghai）
- 项目目录：`<project-root>`
- 执行方式：本地离线，未连接 RDS/DCS，未调用 MaaS
- 构建入口：`npm.cmd run build`（等价于 `npm run build`）
- 首次构建 ID：`20261118T093735Z`
- 最终构建 ID：`20261118T094617Z`
- 最终构建结果：PASSED
- Git Commit：`50a2cf139c5a87a2281230b544ac014e335c7cb2`
- Python：3.14.6
- 最终源码指纹：`340a71adb31020cfdc4c31f1a51fa448c8f8a3df935c129c928be60c90ea1604`
- 构建报告：`dist/build-report.json`（本地生成，非云资源）

## 测试摘要

```text
Ran 15 tests in 1.966s
OK
```

覆盖项：

- 配置默认离线且不包含真实密钥。
- SQLite 闭环表创建成功。
- 数据库写后读并清理健康探针成功。
- 内存缓存写后读、任务状态、告警去重、限流和幂等键成功。
- HTTP `/api/health` 返回 200，数据库和缓存 `read_write=true`，MaaS `network_call=false`。
- 故障、诊断、证据、审批、恢复完整流程成功。
- 未批准恢复被拒绝；空幂等键被拒绝；幂等重试返回同一恢复记录。
- MaaS 门禁关闭时，`urlopen` 未被调用。
- 审批过期、非本人审批、未批准恢复和空幂等键均有防护。

## 实际健康响应摘要

实际以 `python backend/main.py --config config.example.yaml --port 18080` 启动后，`GET /api/health` 返回 HTTP 200：

```json
{
  "status": "healthy",
  "runtime": {
    "offline": true,
    "database_driver": "sqlite",
    "cache_driver": "memory",
    "maas_enabled": false
  },
  "checks": {
    "database": {"driver": "sqlite", "read_write": true},
    "cache": {"driver": "memory", "read_write": true},
    "maas": {"gated": true, "network_call": false}
  }
}
```

## 环境备注

当前 Windows PowerShell 执行策略阻止 `npm.ps1`，因此使用同等的 `npm.cmd`。CodeArts Linux 构建环境中直接使用 `npm run build`。

## 费用

本步骤只使用本机 CPU、磁盘与已安装运行时；没有创建或变更任何华为云资源，费用为 **¥0**。

