# 交付说明 · 云脉 v1.0.0

> 团队：**逐光者2456**　｜　更新：2026-12-06　｜　状态：**主体已完成，剩 2 项人工操作**

---

## 一、交付物在哪

| 交付物 | 位置 |
| --- | --- |
| 源码仓库 | https://github.com/yunmai2345/yunmai-huawei-ict |
| 提交包 ZIP | [Release 下载](https://github.com/yunmai2345/yunmai-huawei-ict/releases/download/v1.0.0_final_candidate/yunmai-huawei-ict-submission-v1.0.zip)（16.39 MB） |
| 宣传 PPT | [Release 下载](https://github.com/yunmai2345/yunmai-huawei-ict/releases/download/v1.0.0_final_candidate/yunmai-huawei-ict-v1.0.0-final-candidate-ppt.pptx)（90 KB） |
| 验收证据 | [`evidence/`](./evidence) 目录，含 CodeArts 6 张截图与云端驾驶舱截图 |

## 二、已完成并校验

- 157 个源文件已上传，逐文件 SHA-1 与本地 **100% 一致**
- 提交包 SHA-256 校验通过：`f40838e9be9dc9c96be058ec335a80e19b85b426595d304e7afd0dba777d101f`
- 仓库 public、MIT 许可证、11 个 topics、描述完整
- 敏感信息审计：无真实密码、无 Token、无本机路径
- 包内自带 `SHA256SUMS.txt`、`FILE_MANIFEST.csv`、`RELEASE_INFO.json`

## 三、还剩 2 件事（必须人工）

### 1. 公网 Demo 打不开（P0）

- 地址：`http://121.36.70.93:8080`
- 现象：公网访问超时。**境外独立节点测试同样超时，已排除本地网络因素**
- 判断：华为云安全组入方向未放行 TCP 8080
- 处理：登录华为云控制台 → ECS → 安全组 → 入方向规则 → 添加 `TCP:8080`，源 `0.0.0.0/0`
- 验证：`curl -s -o /dev/null -w "%{http_code}" http://121.36.70.93:8080/api/health` 应返回 200

### 2. CodeArts 编号缺失（P1）

以下字段项目文档已如实留空，**未填写推测值**：

- CodeArts 任务 ID 与任务链接
- 构建编号与构建日志链接
- 部署编号
- 真实账单金额与资源释放时间

处理：登录 CodeArts 补齐后，写入 [`evidence/codearts/README.md`](./evidence/codearts/README.md) 的「仍缺字段」小节。

## 四、本地使用

```bash
unzip yunmai-huawei-ict-submission-v1.0.zip
cd yunmai-huawei-ict-submission-v1.0
python scripts/run_tests.py
```

## 五、两个提醒

1. **Demo 链接暂时不要填进比赛平台表单**，点开会超时；等安全组放行后再填。
2. PPT 请用 90,953 字节的 cloud 版（`yunmai-huawei-ict-promotion-cloud-20261124.pptx`），包内另有旧版，勿混用。
