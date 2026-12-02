# CodeArts 平台留痕

## 已归档截图

以下截图来自团队提供的 CodeArts 客户端实际操作记录，已重新保存并对私网地址、
会话标识、资源 ID、剩余核时和本机路径做遮挡。

| 文件 | 可核实内容 | SHA-256 |
| --- | --- | --- |
| `screenshots/codearts-01-cloud-plan-and-access.jpg` | CodeArts 生成云端部署方案，记录公网入口约束和云资源操作过程 | `81e057dcad73a0df1923fe7c2eb89d5a23774c63e6d6e06be11efcc168b5f77c` |
| `screenshots/codearts-02-ecs-and-internal-access.jpg` | ECS 控制台路径、部署访问路径和实际运行限制 | `b5108235505784476118f260347060f71c845d8b1b9e2214d7310cb732f109c9` |
| `screenshots/codearts-03-rds-redis-health.jpg` | 健康接口显示 MySQL 与 Redis 主机检查结果 | `d19651f64eb5c90cb9788cf309f25b87f28e801dbe0ca264fc1757314654339e` |
| `screenshots/codearts-04-service-build-and-fix.jpg` | 服务启动、构建/测试和实际修复过程 | `2d95050b1df9e068605521aca8b884cef3d02841dcd00c06c65b14e982d1a9b9` |
| `screenshots/codearts-05-smoke-evidence-created.jpg` | CodeArts 创建 smoke evidence 和 ECS 资源记录 | `451ff80addeb25a715ff9ab399823d62490d5aaa347c4d679de2ebfce205c9a1` |
| `screenshots/codearts-06-initial-blockers.jpg` | 首次云端验收发现的数据库初始化、私网访问、公网入口和截图阻断 | `4360829478a96cb299d0b5ce03d7699dcc05e8bd471d954c4b0fd7ccd1429371` |

## 五阶段对应关系

| 比赛环节 | 已有证据 | 完整度 |
| --- | --- | --- |
| 需求理解 | 部署方案和约束截图 | 已归档，缺少任务 ID |
| 代码生成 | 项目代码、JSON 序列化修复提交和测试 | 已归档，CodeArts diff 截图待补 |
| 项目构建 | 构建/测试文字、最终 87/87 本地构建 | 已归档，CodeArts 构建编号待补 |
| 问题修复 | MySQL `datetime/Decimal` 序列化问题、修复和重跑成功 | 部分归档，精确日志待补 |
| 部署上线 | 实际 ECS/RDS/Redis、公网 URL、健康和回滚 | 云端结果已验收，CodeArts 部署编号待补 |

## 仍缺字段

- CodeArts 任务 ID 和任务链接。
- CodeArts 构建编号和构建日志链接。
- CodeArts 部署编号。
- 最终修复后的 CodeArts UI 截图。
- RDS、Redis、ECS、EIP 和安全组的脱敏控制台截图。
- 当前真实账单金额和资源释放时间。

这些字段没有从截图中可靠取得，因此保持待补，不填写推测值。
