# 第三方软件与素材声明

## 默认分发包

云脉默认离线分发包的运行时代码仅依赖 Python 标准库；前端为仓库内原创 HTML、
CSS 和 JavaScript，不引用 CDN、远程字体、第三方图标库或追踪脚本。

## 可选真实适配器

以下包未随默认分发包 vendoring，仅在明确授权的真实 MySQL/Redis 环境按
`requirements-real.txt` 安装：

| 组件 | 用途 | 上游 | 许可证 |
| --- | --- | --- | --- |
| PyMySQL | MySQL 协议客户端 | <https://github.com/PyMySQL/PyMySQL> | MIT |
| redis-py | Redis 客户端 | <https://github.com/redis/redis-py> | MIT |

安装时以对应版本 `METADATA` 和上游许可证文件为准。不得把凭据、私有仓库地址或
本地 wheel 缓存打入提交包。

## 验收工具

- Microsoft Edge 仅用于提交前无头浏览器验收，不随项目分发。
- Git、Python、PowerShell、Docker 和平台 CLI 属于构建工具，不随项目分发。

## 内容与数据

- CES、LTS、AOM、CTS 四类业务数据均为本地代码生成的合成数据。
- 华为云 endpoint 和 API 形状仅用于离线接口契约夹具，未标记为真实在线验证。
- 宣传 PPT、截图和界面素材由团队为本项目制作；如后续加入外部素材，必须在此登记
  来源、作者、许可证和修改说明。

## 无担保

第三方组件和平台服务分别受其自身许可证与服务条款约束。MIT 许可证只覆盖云脉
团队原创的本仓库代码和随包文档，不替代第三方许可证。

