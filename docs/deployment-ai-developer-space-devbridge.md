# AI Developer Space + DevBridge 无 EIP 部署方案

本方案描述 AI Developer Space + DevBridge 的云上部署拓扑。仓库提供云端容器
构建文件，但本流程本身不自动创建资源；AI Developer Space 的菜单和 DevBridge
权限可能随账号空间变化，实际执行以控制台显示为准。

## 目标拓扑

```text
Internet / 评审入口
        │
        ▼
 AI Developer Space 托管入口
        │  DevBridge 内部路由
        ▼
 Yunmai 应用实例（容器/托管运行时）
   │                   │
   │ 私网 3306         │ 私网 6379
   ▼                   ▼
 RDS MySQL          DCS Redis

Yunmai 应用实例 ──平台受控出站──► MaaS API
```

应用实例不绑定 EIP，不创建公网 ELB，不使用跳板机公网 IP。RDS 与 DCS 均关闭公网访问，安全组只允许应用实例所在安全组访问业务端口。

## 部署前置

1. 确认 AI Developer Space 支持当前 Python 容器、健康检查和环境变量注入。
2. 确认 DevBridge 能暴露 HTTP 路由，并把外部入口转给应用内部端口 `8080`。
3. 确认平台自身提供受控出站路径可访问 MaaS。若必须依靠 EIP/NAT 才能访问，暂停并单独提交网络与费用审批。
4. 准备 RDS/DCS 同 VPC 私网地址、应用安全组和最小权限数据库账户。
5. 将 `.env.example` 中的真实值只写入平台 Secret/环境变量；不提交 `.env`、不把密码写入构建参数或日志。

## 构建与启动

离线演示可继续使用 `deploy/ai-developer-space/Dockerfile`。连接真实 RDS/Redis
时使用 `deploy/cloud/Dockerfile`，其中包含 `PyMySQL` 和 `redis` 驱动。详细操作见
[`deploy/cloud/README.md`](../deploy/cloud/README.md)。

- 构建命令：`npm ci --ignore-scripts && npm run build`
- 迁移命令：`python scripts/migrate.py --config config.example.yaml`
- 启动命令：`python backend/main.py --config config.example.yaml`
- 监听地址：`0.0.0.0:8080`
- 健康检查：`GET /api/health`，成功要求数据库与缓存均完成读写探测
- 应用启动：优先只读挂载 secret，禁止把密钥打进镜像层
- 迁移与运行分离：迁移账户可拥有受控 DDL，应用账户只做 schema 校验和 DML；应用不会自动建表

真实云模式应将配置切换为：

```text
YUNMAI_DB_DRIVER=mysql
YUNMAI_CACHE_DRIVER=redis
YUNMAI_DB_HOST=<RDS 私网地址>
YUNMAI_DB_NAME=yunmai
YUNMAI_DB_USER=<最小权限应用账户>
YUNMAI_DB_PASSWORD=<平台 Secret 注入>
YUNMAI_REDIS_URL=rediss://... 或 Redis 私网地址
```

如果平台只允许 HTTP 探针，使用 `/api/health`；在真实驱动接通但云资源尚不可用时，接口会明确返回 503 和失败驱动，不会偷偷回退到 SQLite/内存。

## DevBridge 配置检查

- 路由协议：HTTP
- 上游：应用内部 `8080`
- 健康路径：`/api/health`
- 超时：连接 5s，读取 30s
- 不开放数据库 3306、Redis 6379
- 不把管理页、指标端点或调试端口暴露到公网
- 如支持访问控制，只允许团队与评审人

## 上线验收

1. DevBridge URL 返回前端页面。
2. `/api/health` 返回 `healthy`，且 `database.driver=mysql`、`cache.driver=redis`。
3. RDS 与 DCS 控制台均显示无公网地址，白名单只含应用安全组/私网 CIDR。
4. 应用服务账号没有 EIP，网络路径可从平台文档或控制台审计证明。
5. 记录部署版本、镜像摘要、配置版本、构建报告和健康响应截图。
6. 费用页确认新增资源与门禁预算一致；任何非零费用先停。

## 回退

- DevBridge 切换回上一已验收版本。
- 不删除故障现场；先保存健康响应、应用日志引用和 RDS/DCS 监控证据。
- 删除 RDS/DCS 属于高风险且不可逆操作，必须单独审批并确认备份、保留期与费用。

