# 独立 Compose 构建与 MinIO TLS 验证 · 2026-12-28

验证在 GitHub 托管的 Ubuntu 26.04.1 Linux 运行器执行，Docker Engine 29.4.2，Docker Compose v5.1.3。使用临时项目、临时存储卷、随机访问凭据和自签测试证书。运行开始于北京时间 15:19:00，结束于 15:22:01。代码提交为 `34dbca5`。

| 检查 | 实际结果 |
| --- | --- |
| 初次构建启动 | Docker Hub 上旧版 `minio/minio` 镜像拉取失败。改用固定的 MinIO 上游源码版本本地构建镜像。 |
| 独立 Compose | 构建评价模块与 MinIO 镜像，启动 PostgreSQL、MinIO 和评价模块，三个容器达到就绪状态。回环地址的评价就绪接口返回 `{"ready":true}`。 |
| MinIO TLS | 生成主机名为 `objects` 的自签证书。评价容器通过 `EV_MINIO_CA_FILE` 只读挂载证书，启用 TLS 后就绪检查通过。清除该信任配置后，应用的 MinIO 客户端因证书校验失败拒绝连接。 |
| 验证范围 | 独立演示 Compose 及真实 MinIO 的证书校验路径。校内网关、正式项目与正式接收库仍按验收表待现场复测。 |

截取自复跑日志的通过记录。

```text
Docker Compose version v5.1.3
{"ready":true}
PASS: standalone Compose build, startup and ready
{"ready":true}
PASS: MinIO TLS readiness with explicit CA, untrusted certificate rejected
```

在具备 Docker Compose 和 OpenSSL 的 Linux 测试机，从仓库根目录执行 `bash apps/evaluation/tests/compose_smoke.sh`。验证脚本只清理本次创建的测试项目及数据卷。

[初次失败记录](https://github.com/naohuawawa/AI_EDU/actions/runs/52246449483) · [复跑通过记录](https://github.com/naohuawawa/AI_EDU/actions/runs/52246712553)
