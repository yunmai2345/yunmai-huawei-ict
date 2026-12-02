# 竞赛第四步云端部署验收证据

- 日期：2026-11-24（Asia/Shanghai）
- 团队：逐光者2456
- 项目：云脉——基于华为云的数据中心异常诊断智能体
- 分支：`codex/cloud-deployment`
- 公网 Demo：`http://121.36.70.93:8080`
- 阶段状态：云端部署与完整交互验收通过

## 已补齐

- `deploy/cloud/Dockerfile`：安装 PyMySQL 与 Redis 客户端后构建应用镜像。
- `deploy/cloud/env.cloud.example`：RDS/Redis 环境变量模板，所有凭据留空。
- `scripts/cloud_entrypoint.py`：可选的启动前 schema 迁移，失败时阻止应用启动。
- `scripts/cloud_smoke.py`：检查页面、健康接口、MySQL、Redis、schema 005、
  MaaS 关闭和真实动作关闭。
- `deploy/cloud/README.md`：云端构建、Secret、迁移、部署、故障处理和清理说明。
- `.gitignore`：排除 `.terraform`、Terraform State 和 tfvars 密钥文件。

## 云端验收结果

- `/api/health`：HTTP 200、`healthy`
- RDS：`database_driver=mysql`，读写成功
- Redis：`cache_driver=redis`，读写成功
- schema：`005`
- MaaS：关闭，`network_call=false`
- 真实恢复动作：关闭
- 注入记录、诊断记录、处置记录查询：HTTP 200
- 正常恢复：`EXECUTED / VERIFIED / RESOLVED`
- 残留异常：`ROLLED BACK / ROLLED BACK`
- 桌面视口：1440×1200，无横向溢出
- 移动视口：390×844，单列布局，触控目标 46px
- 浏览器异常：0
- 云端运行标识：`S0 华为云演示驾驶舱` / `S0 CLOUD DEMO`
- 页面明确区分：业务记录连接真实 RDS/Redis，故障与恢复动作仍为模拟

机器证据：

- `evidence/cloud-deployment-smoke.json`
- `evidence/cloud-ui-check.json`

截图：

- `evidence/cloud-deployment-cockpit-initial.png`
- `evidence/cloud-deployment-cockpit-resolved.png`
- `evidence/cloud-deployment-cockpit-rolled-back.png`
- `evidence/cloud-deployment-cockpit-mobile.png`

## 本地验证

- 全量自动化测试：`87/87` 通过。
- Python 编译：通过。
- 发布敏感信息审计：通过。
- Markdown 本地链接检查：通过。
- 云端入口在不连接真实 RDS/Redis 的离线控制环境成功监听并通过
  `/api/health` 200。
- `cloud_smoke.py` 在该离线控制环境按设计返回失败，因为
  `database_driver=sqlite`、`cache_driver=memory`，没有把离线结果冒充云验收。

## 已修复的云端问题

首次云端验收发现 MySQL 返回的 `datetime` 和 `Decimal` 无法被旧版
`api.py` 序列化，导致注入后诊断记录查询直接断开。修复提交
`313adaa23323670401ca6a9141c777d5db1952b7` 增加 JSON 序列化和
MySQL 返回类型回归测试；重新部署后全部云端检查通过。

## 仍需归档

- CodeArts 云端构建编号和部署编号。
- RDS、Redis、ECS、VPC、安全组和 EIP 的脱敏控制台截图。
- 当前真实费用和资源到期时间。
- 最终修复后的 CodeArts 部署 UI 截图；历史截图已归档在 `evidence/codearts/`。
