# 测试与验收

## 自动化基线

```powershell
python scripts\run_tests.py
python scripts\build.py
```

当前基线为 `87/87` 单元与 HTTP 集成测试通过。构建报告写入
`dist/build-report.json`，包含构建 ID、Python 版本、Git 提交、Git 工作树、
编译结果、测试退出码和源码指纹。

测试覆盖：

- 配置默认 S0、离线、零费用、无真实密钥。
- SQLite schema、显式迁移、运行时 schema 校验和旧 004→005 增量升级。
- 两类模拟故障、四类证据清洗与脱敏、告警去重、缓存回读和状态机。
- 主控与五类离线 Agent、确定性 SOP 检索和非生产身份。
- 职责分离、审批过期、未批准执行、幂等冲突和独立验证失败回滚。
- HTTP 健康、能力、身份、限流、证据采集、诊断和恢复 API。
- S1 只读预算、分页、部分失败、固定 endpoint、凭据租约、错误归一化和响应上限。
- 默认真实客户端工厂为空，导入或启动不会自动联网。

## 无头浏览器验收

先启动控制台，再执行：

```powershell
python scripts\headless_ui_check.py `
  --base-url http://127.0.0.1:8080 `
  --output evidence\release-ui-check.json `
  --evidence-prefix release
```

验收必须检查：

- 2 张场景卡、6 个 Agent 节点、4 类证据卡、3 个根因候选和至少 3 项风险。
- 正常闭环达到 `EXECUTED / VERIFIED / RESOLVED`。
- 残留异常达到 `ROLLED BACK`。
- 桌面与 `390 × 844` 移动端无横向溢出，按钮触控高度不少于 `44px`。
- 浏览器无运行时异常、日志错误或网络加载失败。
- 页面和响应头均明确 `SIMULATED DATA`、真实动作 0、MaaS 0、费用 ¥0。

仓库中的 `evidence/step05-ui-check.json` 与 `evidence/step06-ui-check.json`
均为已执行证据；最终 ZIP 另含发布时重新生成的构建与审计报告。

## 全新环境验收

```powershell
python scripts\fresh_environment_check.py dist\yunmai-huawei-ict-submission-v1.0.zip
```

脚本会解压到系统临时目录，执行显式迁移、完整自动化测试和健康接口检查，并生成
`dist/fresh-environment-verification.json`。验收结束后只删除该临时目录。

## 提交判据

- 自动化测试和构建均为 PASS。
- 发布审计无真实凭据、Cookie、账号 ID、本机敏感路径、运行数据库或缓存。
- ZIP 从干净解压目录可迁移、启动并通过健康检查。
- 提交包含 MIT 许可证、第三方声明、原创贡献说明、PPT、截图、机器证据和录制脚本。
- CodeArts UI 留痕与 GitHub/比赛平台操作单独列为人工事项，不伪造状态。

