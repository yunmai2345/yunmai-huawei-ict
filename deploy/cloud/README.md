# 云脉华为云容器部署

该目录提供云端部署版本。默认离线提交包不受影响。

已将第 3 步资源创建完成的场景整理为
[CodeArts 云端部署执行提示词](codearts-deploy-prompt.md)。

## 与离线镜像的区别

`deploy/cloud/Dockerfile` 会额外安装：

- `PyMySQL`
- `redis`

因此它可以连接已在华为云创建的 RDS MySQL 和 DCS Redis。应用仍在 S0
安全模式下运行：故障遥测和恢复动作是合成/模拟的，但业务记录会真实写入 RDS，
任务状态和去重数据会真实写入 Redis。

## 部署输入

部署前必须从 CodeArts 的资源记录中获得以下非敏感信息：

- RDS 私网地址
- RDS 端口，默认 `3306`
- RDS 数据库名，默认 `yunmai`
- Redis 私网地址
- 应用实例所在 VPC 和安全组
- 应用实例或 AI Developer Space 构建入口

数据库密码、Redis 密码和任何 Token 只能通过平台 Secret 注入，不得写入
`env.cloud.example`、Dockerfile、Git 或聊天。

## 构建

在项目根目录执行：

```powershell
docker build -f deploy/cloud/Dockerfile -t yunmai-cloud:1.0.0-rc.1 .
```

如果使用 CodeArts 的镜像构建，构建上下文选择项目根目录，Dockerfile 选择
`deploy/cloud/Dockerfile`。

## 环境变量

参考 `env.cloud.example`。云端平台至少配置：

```text
YUNMAI_DB_DRIVER=mysql
YUNMAI_DB_HOST=<RDS private host>
YUNMAI_DB_PORT=3306
YUNMAI_DB_NAME=yunmai
YUNMAI_DB_USER=<least-privilege user>
YUNMAI_DB_PASSWORD=<Secret>

YUNMAI_CACHE_DRIVER=redis
YUNMAI_REDIS_URL=redis://:<Secret>@<private host>:6379/0

YUNMAI_EXECUTION_MODE=s0_offline
YUNMAI_ALLOW_REAL_READS=false
YUNMAI_ALLOW_REAL_WRITES=false
YUNMAI_MAAS_ENABLED=false
```

首次部署可设置 `YUNMAI_MIGRATE_ON_START=true`。schema 初始化成功后改为
`false`，避免每次启动都使用具备 DDL 权限的账户。

## 数据库初始化

优先由数据库管理员在 RDS 的 DAS 或 SQL 控制台执行 `db/init.sql`。之后应用
启动只做 schema 校验。

若首次部署需要自动迁移，可临时设置：

```text
YUNMAI_MIGRATE_ON_START=true
```

入口脚本会先执行显式迁移，成功后再启动应用。迁移失败时不会启动服务。

## 部署后验收

云端 Demo 地址就绪后，在本地或 CodeArts 构建任务中执行：

```powershell
python scripts/cloud_smoke.py --base-url <Demo URL>
```

成功条件：

- 首页返回 HTTP 200，并包含 `SIMULATED DATA`
- `/api/health` 返回 HTTP 200 和 `healthy`
- `database_driver=mysql`
- `cache_driver=redis`
- `schema_version=005`
- `maas_enabled=false`
- `real_actions_enabled=false`

脚本输出写入 `evidence/cloud-deployment-smoke.json` 时，应同时保存：

- 云端 Demo URL
- 健康响应脱敏截图
- RDS 和 Redis 控制台截图
- 应用部署成功截图
- CodeArts 构建编号和部署编号

## 故障处理

### 健康检查返回 503

检查：

1. RDS/Redis 与应用是否在同一 VPC。
2. 安全组是否只允许应用访问。
3. 数据库和 Redis 密码是否由 Secret 正确注入。
4. schema 是否为 `005`。
5. `PyMySQL` 和 `redis` 是否已安装。

### 启动提示缺少 Python 包

确认部署使用的是 `deploy/cloud/Dockerfile`，而不是原先只用于离线演示的
`deploy/ai-developer-space/Dockerfile`。

### Redis 连接失败

DCS 连接地址和 TLS 模式必须与实例实际配置一致。不要把带密码的完整 URL
写进日志或截图。

## 安全与清理

- 不启用 MaaS。
- 不开放 RDS/Redis 公网。
- 不执行真实容器重启、RDS 参数修改或真实 SQL 恢复。
- 记录资源到期时间并设置费用提醒。
- 演示结束后先保存证据，再由平台管理员停止或删除受控资源。
