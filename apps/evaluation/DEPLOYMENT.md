# AI_EDU-03 项目制学习评价模块部署

交接版本为 **0.7-rc2**。容器会从仓库源码构建 Web 工作台，应用启动时会将评价库迁移至 `0004_personal_feedback`。以下命令均从 AI_EDU 仓库根目录执行，需要 Docker 和 Compose。

## 独立演示

适合先查看学生交付、匿名双评、导师验收、个人成绩和模拟回传。容器使用独立的 PostgreSQL、MinIO 和虚构账号。将两个不同的随机密码配置为环境变量 `EV_DB_PASSWORD` 和 `EV_OBJECT_PASSWORD`，或写入服务器本地的 `apps/evaluation/.env.demo`。数据库密码使用适合直接放入连接串的值，如随机生成的长字母数字串。

独立演示的 MinIO 镜像从固定上游源码版本构建。首次构建需要访问 Go 模块代理、校验服务和镜像仓库。校内模式继续使用部署方提供的 MinIO。 [MinIO 上游版本](https://github.com/minio/minio/releases/tag/RELEASE.2025-10-15T17-29-55Z)

```bash
docker compose --env-file apps/evaluation/.env.demo -f apps/evaluation/compose.yaml config --quiet
docker compose --env-file apps/evaluation/.env.demo -f apps/evaluation/compose.yaml up -d --build
docker compose --env-file apps/evaluation/.env.demo -f apps/evaluation/compose.yaml ps
```

如果通过环境变量提供密码，省略命令中的 `--env-file apps/evaluation/.env.demo`。在服务器上访问 [演示工作台](http://127.0.0.1:8916/evaluation/) 和 [就绪检查](http://127.0.0.1:8916/api/evaluation/ready)。远程查看可使用经授权的 SSH 本地端口转发，将本机 8916 转发至服务器的 `127.0.0.1:8916`。演示账号可切换，请保留回环端口绑定。

具备 Docker Compose 和 OpenSSL 的 Linux 测试机，可运行 `bash apps/evaluation/tests/compose_smoke.sh`，复现完整启动和自签证书校验。[容器与 TLS 实测记录](../../docs/ai-edu-03/output/release/rc2/compose-validation-2026-12-28.md)

### 离线演示镜像

在答辩或无外网部署前，在可联网且与目标主机架构一致的 Docker 主机上，使用交付版本的同一份 Compose 文件提前拉取 PostgreSQL 镜像并构建评价模块、MinIO 镜像。以下命令使用 Compose 文件默认项目名 `aiedu-evaluation-demo`，源端和目标端保持一致。

```bash
docker compose --env-file apps/evaluation/.env.demo -f apps/evaluation/compose.yaml pull postgres
docker compose --env-file apps/evaluation/.env.demo -f apps/evaluation/compose.yaml build evaluation objects
docker image save -o evaluation-demo-images.tar postgres:16-alpine aiedu-evaluation-demo-evaluation aiedu-evaluation-demo-objects
```

将镜像包和同版本仓库交付到离线主机，在目标主机本地配置演示密码。导入镜像后禁止重新构建和联网拉取，确认三个服务启动后检查评价模块是否就绪。

```bash
docker image load -i evaluation-demo-images.tar
docker compose --env-file apps/evaluation/.env.demo -f apps/evaluation/compose.yaml up -d --no-build --pull never
docker compose --env-file apps/evaluation/.env.demo -f apps/evaluation/compose.yaml ps
curl -fsS http://127.0.0.1:8916/api/evaluation/ready
```

## 校内测试部署

使用正式模式前，先完成下列依赖准备。新机器只需独立查看演示流程时，可直接使用上面的完整 Compose，由它启动 PostgreSQL 和 MinIO。本机验证统一登录可使用 [模拟网关](GATEWAY.md)。

### 准备 PostgreSQL

1. 在目标环境提供 PostgreSQL 16 或已验证的兼容版本，设置固定服务地址并允许评价容器访问。若服务同样通过 Docker 运行，将两者加入同一私有网络并使用服务 DNS 名称。若数据库由宿主机或其他服务器提供，使用容器可解析、可连接的地址。
2. 用数据库管理员在 `psql` 中为模块创建独立账号和数据库。通过交互式提示输入随机密码。

```sql
CREATE ROLE evaluation_app LOGIN;
\password evaluation_app
CREATE DATABASE evaluation OWNER evaluation_app;
```

3. 从评价容器所在网络使用模块账号测试连接并确认该账号能在评价库中执行迁移。用 `postgresql+psycopg://evaluation_app:<密码>@<数据库主机>:5432/evaluation` 作为模块连接串。密码含 URI 保留字符时先对密码部分进行百分号编码。按环境要求配置数据库 TLS 及其证书信任。

### 准备 MinIO

1. 准备容器可访问的 MinIO S3 API 地址和可验证的 TLS 证书。证书应覆盖端点主机名。在 `EV_MINIO_ENDPOINT` 中填写 `主机名:端口`。
2. 使用已配置的 MinIO 运维别名预建私有桶，例如 `mc mb campus/evaluation-originals`。将实际桶名写入 `EV_MINIO_BUCKET`。模块在校内启动时检查桶是否存在。
3. 创建仅供模块使用的访问凭据。策略限于该桶，允许检查桶及位置（`s3:ListBucket`、`s3:GetBucketLocation`），并允许对桶内原件读、写、删除及中止分片上传（`s3:GetObject`、`s3:PutObject`、`s3:DeleteObject`、`s3:AbortMultipartUpload`）。用模块凭据对测试对象执行一次上传、下载及删除。
4. 若 MinIO 使用内部 CA，通过额外 Compose 配置将 CA PEM 只读挂载至容器，并将 `EV_MINIO_CA_FILE` 指向容器内的挂载路径。任一依赖运行在其他容器时，将下面的 Compose 服务接入依赖所在的私有网络。

### 配置文件并启动

1. 用 [配置示例](campus.env.example) 创建本地 `apps/evaluation/.env.campus`，填入 MinIO 地址、桶、网关签发方和受众。
2. 在 `apps/evaluation/secrets/` 放置下列文件。每个凭据文件仅写入对应值，密钥文件保留完整 PEM。限制宿主机访问权限，并核对容器用户 UID 10001 可以读取。在 Linux 的文件式 Compose secrets 绑定挂载中，按宿主机文件权限或 ACL 配置读取授权。密钥与凭据保存在部署主机。

| 文件 | 内容 |
| --- | --- |
| `database_url` | PostgreSQL 连接串 |
| `issuer_public.pem` | 学校网关签发方的 RSA 验签公钥 |
| `object_user` | 评价模块专用 MinIO access key |
| `object_password` | 评价模块专用 MinIO secret key |

3. 若需要来源任务、名单与回传预检，在 `.env.campus` 设置 `EV_PLATFORM_SNAPSHOT`，指向已生成的一致 SQLite 快照。配置 `apps/evaluation/secrets/student-map.json`，并在下面每条 Compose 命令中添加 `-f apps/evaluation/compose.roster.yaml`。

```bash
docker compose --env-file apps/evaluation/.env.campus -f apps/evaluation/compose.campus.yaml config --quiet
docker compose --env-file apps/evaluation/.env.campus -f apps/evaluation/compose.campus.yaml up -d --build
docker compose --env-file apps/evaluation/.env.campus -f apps/evaluation/compose.campus.yaml ps
```

校内模式绑定服务器 `127.0.0.1:8918`。模块启动后，在服务器上确认 `curl -fsS http://127.0.0.1:8918/api/evaluation/ready` 返回 `{"ready":true}`。按 [网关约定](GATEWAY.md) 配置转发和请求头注入。校内项目和授权由平台侧准备。先在测试账号中核对管理员「统计与审计 → 核对试用条件」，再逐项记录 [校内验收用例](../../docs/ai-edu-03/output/release/campus-acceptance.csv)。

默认 `EV_PREWARM_REVIEW_POOL=0`。启用后，每个运行评价模块的 worker 在就绪前预建 15 条 PostgreSQL 连接，并执行一次评审任务查询。下表按所有列入预算的 worker 均启用预热计算。

| 部署方式 | 预建连接数 | 算例 |
| --- | ---: | --- |
| 单副本、单 worker | 15 | 1 × 1 × 15 = 15 |
| 单副本、N 个 worker | 15 × N | 4 个 worker 共 60 条 |
| R 个副本，每副本 N 个 worker | 15 × N × R | 3 个副本、每副本 4 个 worker，共 180 条 |
| 滚动更新，新旧副本同时运行 | 15 ×（旧 worker 总数 + 新 worker 总数） | 3 个旧副本与 1 个新副本同时运行，每副本 4 个 worker，共 240 条 |

以发布策略允许的峰值并存数核算滚动更新。部署前从 PostgreSQL 允许的连接数中扣除系统保留连接、其他应用及运维所需余量，再与评价模块的连接预算比较。分别记录服务启动、首轮并发和稳定轮次耗时。

### 校内备份恢复演练

1. 在经协调的演练窗口暂停评价写入。备份同一时间点的评价库和附件桶。库使用 `pg_dump --format=custom --file=evaluation.dump`，通过平台提供的 libpq 连接配置选择源库；附件使用 `mc mirror <源别名>/<源桶> <新建备份目录>`。记录备份时刻、对象清单和校验值。
2. 在隔离环境创建不同库名的空数据库以及独立的恢复桶。使用 `pg_restore --exit-on-error --no-owner --no-privileges --dbname=<恢复库> evaluation.dump` 将数据恢复至空库，连接配置指向恢复指定实例。用有权限的运维账号执行 `mc mirror <备份目录> <恢复端别名>/<恢复桶>` 保留对象键。
3. 用独立部署配置指向恢复库和恢复桶，确认服务就绪。核对版本标识、个人成绩、已有回执和原件内容，记录条数、样本校验值及实际用时。

[PostgreSQL 备份说明](https://www.postgresql.org/docs/16/app-pgdump.html) · [PostgreSQL 恢复说明](https://www.postgresql.org/docs/16/app-pgrestore.html) · [MinIO 客户端命令](https://docs.min.io/aistor/reference/cli/command-quick-reference/)

真实成绩回传由平台侧的 `python -m apps.evaluation.platform_sync` 独立执行。按 [成绩回传联调清单](CAMPUS-TRANSFER.md) 核对迁移、学生映射、项目成员和批次回执。

[本机验证记录](../../docs/ai-edu-03/output/release/rc2/local-verification.txt) · [正式 API](../../docs/ai-edu-03/output/release/rc2/campus.openapi.json) · [演示 API](../../docs/ai-edu-03/output/release/rc2/demo.openapi.json)
