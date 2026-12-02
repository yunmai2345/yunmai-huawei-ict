# AI Developer Space 部署包装

该目录只准备构建材料，不执行云部署。

在容器内默认配置仍是 SQLite + 内存缓存，因此镜像启动属于离线演示。若注入 `YUNMAI_DB_DRIVER=mysql` 或 `YUNMAI_CACHE_DRIVER=redis`，服务会尝试真实适配器；缺少私网地址或驱动时健康检查失败并返回 503，不会回退。

真实部署前，请按 `docs/deployment-ai-developer-space-devbridge.md` 和 `evidence/cloud-gate-checklist.md` 完成授权。

需要连接真实 RDS/Redis 时，请改用
[`deploy/cloud/Dockerfile`](../cloud/Dockerfile)。云端镜像会安装
`requirements-real.txt`，并提供可选的启动前 schema 迁移和
`scripts/cloud_smoke.py` 验收。

