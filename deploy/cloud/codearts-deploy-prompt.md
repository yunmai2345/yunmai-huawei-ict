# CodeArts 云端部署执行提示词

将以下内容交给已获得华为云授权的 CodeArts 任务。资源已经创建时使用“库存与部署”
模式，不重新创建 RDS/Redis。

```text
你已经创建了云脉项目的华为云资源。现在执行应用构建、部署和验收。
不要创建重复资源，不要执行 terraform apply，不要启用 MaaS。

第一步：资源盘点
1. 从现有 Terraform State、CodeArts 任务或资源清单中读取已有资源。
2. 确认 RDS MySQL、DCS Redis 和可用应用运行实例或 AI Developer Space。
3. 输出资源名称、ID、地域、VPC、安全组和当前状态。
4. 如果缺少应用运行实例，停止并说明，不要自动创建额外付费资源。

第二步：构建配置
1. 构建上下文：项目根目录。
2. Dockerfile：deploy/cloud/Dockerfile。
3. 镜像标签：yunmai-cloud:1.0.0-rc.1。
4. 保存构建编号、镜像地址、镜像摘要、开始和结束时间。

第三步：Secret 与环境变量
1. 从平台 Secret 或已有安全配置中读取 RDS/Redis 凭据。
2. 不在日志、页面、命令回显、Git 或对话中显示密码。
3. 配置：
   YUNMAI_DB_DRIVER=mysql
   YUNMAI_DB_HOST=<来自已有 RDS>
   YUNMAI_DB_PORT=3306
   YUNMAI_DB_NAME=yunmai
   YUNMAI_DB_USER=<最小权限账号>
   YUNMAI_DB_PASSWORD=<Secret>
   YUNMAI_CACHE_DRIVER=redis
   YUNMAI_REDIS_URL=<Secret>
   YUNMAI_EXECUTION_MODE=s0_offline
   YUNMAI_ALLOW_REAL_READS=false
   YUNMAI_ALLOW_REAL_WRITES=false
   YUNMAI_MAAS_ENABLED=false
   YUNMAI_MIGRATE_ON_START=true

第四步：数据库初始化
1. 优先在 RDS 的 DAS/SQL 控制台执行 db/init.sql。
2. 如果使用 YUNMAI_MIGRATE_ON_START=true，确认迁移成功后再启动应用。
3. schema 必须为 005。
4. 迁移成功后，将 YUNMAI_MIGRATE_ON_START 改为 false。

第五步：部署
1. 将应用实例接入与 RDS/Redis 相同的 VPC。
2. 不开放 RDS 3306 或 Redis 端口到公网。
3. 只开放 Demo 所需的 HTTP 入口。
4. 部署完成后返回 Demo URL。

第六步：验收
1. 访问 /api/health，必须返回 HTTP 200、healthy。
2. 必须显示 database_driver=mysql、cache_driver=redis、schema_version=005。
3. maas_enabled=false、real_actions_enabled=false。
4. 访问 Demo 首页，确认包含 SIMULATED DATA。
5. 执行：
   python scripts/cloud_smoke.py --base-url <Demo URL>
6. 保存 evidence/cloud-deployment-smoke.json。

第七步：问题修复
如果健康检查失败：
1. 保留脱敏错误。
2. 检查 VPC、安全组、Secret、数据库 schema 和依赖安装。
3. 完成最小修复后重新部署。
4. 不得隐藏失败或伪造成功。

最终输出：
- 实际使用的已有资源和新增部署实例
- 构建编号
- 镜像地址和摘要
- Commit ID
- 部署编号
- Demo URL
- 脱敏健康结果
- 第一次失败和修复重跑记录，如果没有失败则明确写“未发生”
- CodeArts 五阶段截图位置
- 资源到期及停止时间

禁止：
- 重复创建 RDS/Redis
- 创建 EIP/NAT/ELB/MaaS 等非必要资源
- 输出真实密码或 Token
- 把 SQLite/内存缓存的结果冒充 RDS/Redis 验收
```
