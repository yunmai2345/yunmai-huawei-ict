# 云脉竞赛提交检查表

## 必须完成

- [x] GitHub 开源许可证为 MIT。
- [x] 本地默认 S0 离线；云端 Demo 真实连接 RDS MySQL 与 DCS Redis。
- [x] MaaS 调用和真实恢复动作均为 0。
- [x] `87/87` 自动化测试通过。
- [x] 公网 Demo 覆盖正常恢复、失败回滚、桌面和移动端验收。
- [x] `.env.example`、`config.example.yaml` 可复制到全新环境使用。
- [x] SQLite/MySQL 初始化包含 schema 005，应用启动前执行显式迁移。
- [x] Dockerfile 和 `.dockerignore` 可用于隔离构建。
- [x] 模拟数据覆盖 CES/LTS/AOM/CTS。
- [x] 桌面和移动端截图、无头浏览器机器结果齐全。
- [x] 宣传 PPT 已纳入 Demo 材料。
- [x] 演示截图清单与录制脚本已提供。
- [x] README、架构、API、部署、使用、测试、成本、安全、第三方和贡献说明齐全。
- [x] 完成敏感信息与运行态文件审计。
- [x] 生成 ASCII 文件名的 ZIP、SHA-256、文件清单。
- [x] ZIP 解压到全新临时目录，执行迁移、测试与健康冒烟。
- [x] 完成本地 Git 提交和候选标签。

## 必须人工完成

- [ ] 在真实 CodeArts 客户端完成需求、代码、构建、修复和截图留痕；不得填写虚构 ID。
- [ ] 确认 GitHub 组织/个人仓库、可见性和许可证展示。
- [ ] 将 CodeArts 构建编号、部署编号和云资源控制台脱敏截图纳入最终包。
- [ ] 仅在已有明确远端和推送授权时执行 `git push`、`git push --tags`。
- [ ] 使用现有账号人工登录比赛平台，上传最终 ZIP/材料并确认截止时间。
- [ ] 上传前人工预览 PPT、视频、截图，确认不含个人账号、Cookie、桌面路径或未授权数据。
- [ ] 如比赛平台有字段限制，人工填写团队名、项目名、摘要、许可证和 Demo 链接。

## 发布命令

```powershell
python scripts\run_tests.py
python scripts\build.py
python scripts\release_audit.py
python scripts\build_submission.py
python scripts\fresh_environment_check.py dist\yunmai-huawei-ict-submission-v1.0.zip
```

