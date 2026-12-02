# 证据目录

本目录保存可提交、可复核的轻量证据；原始大文件放入 `evidence/raw/`（默认不提交），大日志/截图应上传受控 OBS 并在 Markdown 中记录 URI 与 SHA-256。

## 竞赛第四步云端部署

- `competition-step04-cloud-deployment-complete.md`：公网 Demo、MySQL/Redis、
  schema 005、正常恢复、失败回滚和移动端验收证据。
- `cloud-deployment-smoke.json`：云端健康与资源连接机器结果。
- `cloud-ui-check.json`：Edge 无头浏览器桌面、移动端与完整交互结果。
- `cloud-deployment-cockpit-*.png`：云端验收截图。
- `codearts/`：CodeArts 实际操作截图、脱敏说明和五阶段对应关系。

## 第 8 步证据

- `step08-provider-boundary.md`：固定 endpoint、凭据租约、映射、分页错误、
  脱敏、响应上限、显式工厂、测试和构建结果。
- `step08-provider-contract.json`：第 8 步离线契约机器结果，明确夹具未做真实
  在线验证、默认工厂为空、真实云请求与费用为 0。

## 第 6 步证据

- `step06-capabilities-and-security.md`：能力预检、证据采集契约、迁移校验、身份/角色与限流桩、测试和构建结果。
- `step06-ui-check.json`：无头 Edge 桌面、移动端、正常恢复和回滚回归。
- `step06-cockpit-initial.png` / `step06-cockpit-resolved.png` / `step06-cockpit-rolled-back.png` / `step06-cockpit-mobile.png`：第 6 步验收截图。

## 第 7 步证据

- `step07-readonly-evidence.md`：S1 只读协议、配置门禁、预算、分页、部分失败、
  测试与构建结果。
- `step07-readonly-contract.json`：离线契约运行机器结果，明确真实云调用为 0。

## 第 5 步证据

- `step05-cockpit-safety.md`：驾驶舱、Agent 轨迹、Top-3 根因、处置风险、审批过期、测试和构建结果。
- `step05-ui-check.json`：Edge 无头浏览器正常恢复、失败回滚、桌面和移动端机器检查。
- `step05-cockpit-initial.png` / `step05-cockpit-resolved.png` / `step05-cockpit-rolled-back.png` / `step05-cockpit-mobile.png`：驾驶舱验收截图。

## 第 4 步证据

- `step04-s0-agent-baseline.md`：主控与五类离线专家、SOP 检索、身份边界、测试与构建结果。

## 第 3 步证据

- `step03-local-recovery.md`：测试、构建、两类正向恢复、失败回滚、HTTP 冒烟和控制台验收。
- `step03-demo-runs.json`：两类故障正向闭环机器记录。
- `step03-demo-rollback.json`：RDS 残留异常触发的独立验证失败与回滚记录。
- `step03-console-initial.png` / `step03-console-final.png`：无头浏览器控制台截图。

## 命名

```text
evidence/codearts/
  YYYYMMDD-step01-requirement.md
  YYYYMMDD-step01-codeartifacts.md
  YYYYMMDD-step01-build.md
  YYYYMMDD-step01-fix.md
  screenshots/
```

不要只存“构建成功”四个字。必须包含任务 ID、构建 ID、时间、代码版本、命令、结果、失败日志摘要和修复前后差异。

